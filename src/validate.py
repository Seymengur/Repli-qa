"""LLM çıktı doğrulama ve son JSON sözleşme denetimi (SPEC §3)."""
from __future__ import annotations

import json
import math
import re
from typing import Any

from .manifest import Manifest

VALID_LAYERS = frozenset({"rule", "llm", "fallback"})
VALID_LLM_STATUSES = frozenset({
    "not_called",
    "ok",
    "no_key",
    "timeout",
    "network_error",
    "rate_limited",
    "http_error",
    "bad_json",
    "invalid_schema",
    "unknown_clip",
    "low_confidence",
})
_CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*\n(.*?)\n\s*```\s*$", re.DOTALL | re.IGNORECASE)
MAX_REASON_LEN = 300


def _is_valid_confidence(val: Any) -> bool:
    return (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(val)
        and 0.0 <= float(val) <= 1.0
    )


def sanitize_reason(text: str, default: str = "Klip seçildi.") -> str:
    """Tek satıra indir, boşlukları temizle ve 300 karakterle sınırla."""
    cleaned = " ".join(str(text).split()).strip()
    if not cleaned:
        return default
    if len(cleaned) <= MAX_REASON_LEN:
        return cleaned
    return cleaned[: MAX_REASON_LEN - 1].rstrip() + "…"


def parse_llm_output(
    raw_text: str | None,
    manifest: Manifest,
    min_confidence: float,
) -> tuple[dict[str, Any] | None, str]:
    """LLM ham metnini parse ve doğrulama.

    Dönüş: (doğrulanmış dict | None, durum kodu).
    Geçersiz veya manifest dışı clip_id ASLA döndürülmez.
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None, "bad_json"

    candidate = raw_text.strip()
    fence = _CODE_FENCE.match(candidate)
    if fence:
        candidate = fence.group(1).strip()

    try:
        data = json.loads(candidate)
    except ValueError:
        return None, "bad_json"

    if not isinstance(data, dict):
        return None, "invalid_schema"

    clip_id = data.get("clip_id")
    category = data.get("category")
    confidence = data.get("confidence")
    reason = data.get("reason")
    fallback_raw = data.get("fallback")

    if not isinstance(clip_id, str) or not clip_id.strip():
        return None, "invalid_schema"
    if clip_id not in manifest.routable_ids:
        return None, "unknown_clip"

    expected_cat = manifest.category_of(clip_id)
    if not isinstance(category, str) or category != expected_cat:
        return None, "invalid_schema"

    if not _is_valid_confidence(confidence):
        return None, "invalid_schema"

    if not isinstance(reason, str) or not reason.strip():
        return None, "invalid_schema"

    if fallback_raw is not None and not isinstance(fallback_raw, bool):
        return None, "invalid_schema"

    is_safety = clip_id in manifest.safety_ids
    conf_f = round(float(confidence), 3)

    if not is_safety and conf_f < min_confidence:
        return None, "low_confidence"

    return {
        "clip_id": clip_id,
        "category": expected_cat,
        "confidence": conf_f,
        "reason": sanitize_reason(reason),
        "fallback": is_safety,
    }, "ok"


def validate_final_response(payload: Any, manifest: Manifest) -> list[str]:
    """SPEC §3 JSON sözleşmesini son çıktı üzerinde denetle. Boş liste = geçerli."""
    if not isinstance(payload, dict):
        return ["Çıktı dict değil."]

    errors: list[str] = []
    required = ("clip_id", "category", "confidence", "reason", "fallback", "layer", "llm_status", "latency_ms")
    for key in required:
        if key not in payload:
            errors.append(f"Eksik alan: {key}")
    if errors:
        return errors

    cid = payload["clip_id"]
    if not isinstance(cid, str) or cid not in manifest.routable_ids:
        errors.append(f"Geçersiz veya manifest dışı clip_id: {cid!r}")
    else:
        if payload["category"] != manifest.category_of(cid):
            errors.append(f"Kategori uyumsuz: {payload['category']!r} != {manifest.category_of(cid)!r}")
        expected_fb = cid in manifest.safety_ids
        if not isinstance(payload["fallback"], bool) or payload["fallback"] != expected_fb:
            errors.append(f"fallback değeri clip_id ile uyumsuz: {payload['fallback']!r}")

    if not _is_valid_confidence(payload["confidence"]):
        errors.append(f"Geçersiz confidence: {payload['confidence']!r}")

    reason = payload["reason"]
    if not isinstance(reason, str) or not reason.strip() or len(reason) > MAX_REASON_LEN:
        errors.append("reason boş, string değil veya >300 karakter.")

    if payload["layer"] not in VALID_LAYERS:
        errors.append(f"Geçersiz layer: {payload['layer']!r}")

    if payload["llm_status"] not in VALID_LLM_STATUSES:
        errors.append(f"Geçersiz llm_status: {payload['llm_status']!r}")

    lat = payload["latency_ms"]
    if not isinstance(lat, (int, float)) or isinstance(lat, bool) or not math.isfinite(lat) or lat < 0:
        errors.append(f"Geçersiz latency_ms: {lat!r}")

    return errors
