"""JEV System One hibrit yönlendirme motoru (ön-katman -> hafif LLM -> doğrulama -> güvenli fallback).

CLI kullanımı:
    python -m src.router "git reset --hard attım, commitlerim gitti"
    python -m src.router --no-llm "merge conflict çıktı"
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import rules
from .config import Settings
from .llm import LLMCaller, LLMResponse, call_openrouter
from .manifest import DEFAULT_MANIFEST, Manifest, load_manifest
from .validate import parse_llm_output, sanitize_reason, validate_final_response

_LLM_FAIL_LABELS = {
    "no_key": "LLM anahtarı tanımlı değil",
    "timeout": "LLM zaman aşımı",
    "network_error": "LLM ağ hatası",
    "rate_limited": "LLM hız sınırı (429)",
    "http_error": "LLM HTTP hatası",
    "bad_json": "LLM bozuk JSON döndürdü",
    "invalid_schema": "LLM şema dışı çıktı verdi",
    "unknown_clip": "LLM manifest dışı clip_id üretti",
    "low_confidence": "LLM güven skoru eşiğin altında",
    "not_called": "Deterministik mod (LLM kapalı)",
}


@lru_cache(maxsize=4)
def _cached_manifest(path_str: str) -> Manifest:
    return load_manifest(Path(path_str))


def get_default_manifest() -> Manifest:
    return _cached_manifest(str(DEFAULT_MANIFEST))


def _build_response(
    *,
    manifest: Manifest,
    clip_id: str,
    confidence: float,
    reason: str,
    layer: str,
    llm_status: str,
    t0: float,
) -> dict[str, Any]:
    """SPEC §3 sözleşmesine uygun çıktı kur ve son doğrulamadan geçir."""
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    payload = {
        "clip_id": clip_id,
        "category": manifest.category_of(clip_id),
        "confidence": round(float(confidence), 3),
        "reason": sanitize_reason(reason),
        "fallback": clip_id in manifest.safety_ids,
        "layer": layer,
        "llm_status": llm_status,
        "latency_ms": latency_ms,
    }
    if not validate_final_response(payload, manifest):
        return payload

    # Son savunma hattı: kuramsal olarak imkânsız sözleşme ihlali -> sabit FALLBACK_GENEL
    fb_id = manifest.fallback_clip_id
    return {
        "clip_id": fb_id,
        "category": manifest.category_of(fb_id),
        "confidence": 0.0,
        "reason": "Son doğrulama hatası nedeniyle güvenli fallback döndürüldü.",
        "fallback": True,
        "layer": "fallback",
        "llm_status": llm_status if llm_status in _LLM_FAIL_LABELS or llm_status == "ok" else "invalid_schema",
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }


def route(
    question: Any,
    *,
    manifest: Manifest | None = None,
    settings: Settings | None = None,
    llm: LLMCaller | None = None,
    use_llm: bool | None = None,
) -> dict[str, Any]:
    """Soruyu manifest içindeki tek bir klibe yönlendir. Hiçbir girdide exception fırlatmaz."""
    t0 = time.perf_counter()
    mf = manifest or get_default_manifest()
    cfg = settings or Settings.from_env()
    raw = question if isinstance(question, str) else ""

    # 1) Deterministik güvenlik ve girdi kapıları (TAM metinde)
    hit = rules.check_guards(raw, cfg.hard_max_chars)
    if hit is not None:
        if hit.code.startswith("injection:"):
            return _build_response(
                manifest=mf,
                clip_id=mf.guard_clip_id,
                confidence=1.0,
                reason=f"Ön-katman: güvenlik kalıbı tespit edildi ({hit.code}).",
                layer="rule",
                llm_status="not_called",
                t0=t0,
            )
        reason_map = {
            "empty": "Ön-katman: boş soru gönderildi; biraz daha ayrıntı gerekiyor.",
            "too_short": "Ön-katman: soru çok kısa (<3 anlamlı karakter); ayrıntı gerekiyor.",
            "too_long": f"Ön-katman: girdi aşırı uzun (>{cfg.hard_max_chars} karakter).",
        }
        return _build_response(
            manifest=mf,
            clip_id=mf.fallback_clip_id,
            confidence=0.0,
            reason=reason_map.get(hit.code, "Ön-katman: girdi işlenemedi."),
            layer="rule",
            llm_status="not_called",
            t0=t0,
        )

    # 2) Puanlama için uzunluk kırpma (güvenlik taramasından SONRA)
    clipped = raw[: cfg.max_input_chars]
    truncated = len(raw) > cfg.max_input_chars

    # 3) Deterministik anahtar kelime skorlama
    rr = rules.score(clipped, mf)

    if rr.offtopic and rr.domain_hits == 0:
        return _build_response(
            manifest=mf,
            clip_id=mf.fallback_clip_id,
            confidence=0.0,
            reason="Ön-katman: Git dışı konu tespit edildi, güvenli fallback seçildi.",
            layer="rule",
            llm_status="not_called",
            t0=t0,
        )

    # 4) Yüksek güvenle hızlı yol (LLM çağrılmaz)
    if rr.clip_id and rr.confidence >= cfg.rule_fast_threshold:
        matched_str = ", ".join(rr.matched[:4])
        trunc_note = " (girdi 500 karaktere kırpıldı)" if truncated else ""
        return _build_response(
            manifest=mf,
            clip_id=rr.clip_id,
            confidence=rr.confidence,
            reason=f"Kural hızlı yolu: [{matched_str}] eşleşti (skor {rr.top_score:.1f}, ikinci {rr.second_score:.1f}){trunc_note}.",
            layer="rule",
            llm_status="not_called",
            t0=t0,
        )

    # 5) Hafif LLM katmanı (enjekte edilebilir)
    llm_status = "not_called"
    should_call_llm = (use_llm is True) or (use_llm is None and (llm is not None or cfg.llm_enabled))
    if should_call_llm:
        caller = llm or call_openrouter
        try:
            llm_resp: LLMResponse = caller(clipped, mf, cfg)
        except TimeoutError:
            llm_resp = LLMResponse("timeout", detail="Enjekte LLM zaman aşımı.")
        except Exception:
            llm_resp = LLMResponse("network_error", detail="Enjekte LLM çağrı hatası.")

        if llm_resp.status == "ok":
            parsed, vstatus = parse_llm_output(llm_resp.raw_text, mf, cfg.confidence_threshold)
            if parsed is not None:
                return _build_response(
                    manifest=mf,
                    clip_id=parsed["clip_id"],
                    confidence=parsed["confidence"],
                    reason=f"LLM ({cfg.model}): {parsed['reason']}",
                    layer="llm",
                    llm_status="ok",
                    t0=t0,
                )
            llm_status = vstatus
        else:
            llm_status = llm_resp.status
    elif use_llm is None and not cfg.llm_enabled:
        llm_status = "no_key"

    # 6) Güvenli fallback mantığı
    fail_label = _LLM_FAIL_LABELS.get(llm_status, f"LLM kullanılamadı ({llm_status})")
    if rr.clip_id and rr.confidence >= cfg.rule_min_confidence:
        matched_str = ", ".join(rr.matched[:4])
        return _build_response(
            manifest=mf,
            clip_id=rr.clip_id,
            confidence=rr.confidence,
            reason=f"Fallback → kural adayı ({fail_label}): [{matched_str}] eşleşti (skor {rr.top_score:.1f}).",
            layer="fallback",
            llm_status=llm_status,
            t0=t0,
        )

    return _build_response(
        manifest=mf,
        clip_id=mf.fallback_clip_id,
        confidence=0.0,
        reason=f"Güvenli fallback ({fail_label}): yeterli kural eşleşmesi bulunamadı.",
        layer="fallback",
        llm_status=llm_status,
        t0=t0,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Git Acil Servisi — JEV System One yönlendirici")
    parser.add_argument("question", nargs="?", default="", help="Kullanıcı sorusu")
    parser.add_argument("--no-llm", action="store_true", help="LLM çağrısını kapat (deterministik mod)")
    args = parser.parse_args(argv)
    result = route(args.question, use_llm=False if args.no_llm else None)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
