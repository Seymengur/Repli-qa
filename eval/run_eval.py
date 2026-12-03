#!/usr/bin/env python3
"""Tek komutluk altın eval koşucusu ve eval_report.md üreticisi.

Kullanım:
    python eval/run_eval.py                      # deterministik mod + anahtar varsa LLM modu
    python eval/run_eval.py --mode deterministic # yalnızca deterministik mod
    python eval/run_eval.py --mode llm           # yalnızca hibrit LLM modu (OPENROUTER_API_KEY gerekir)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import Settings  # noqa: E402
from src.manifest import load_manifest  # noqa: E402
from src.router import route  # noqa: E402
from src.validate import validate_final_response  # noqa: E402

GOLDEN_PATH = ROOT / "tests" / "golden_eval.json"
REPORT_PATH = ROOT / "eval_report.md"
DIFF_JSON_PATH = ROOT / "eval" / "out" / "diff_eval.json"


def percentile(values: list[float], p: float) -> float:
    """Lineer interpolasyonsuz yakın-üst yüzdelik (p ∈ [0, 100])."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((p / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def evaluate_cases(
    cases: list[dict[str, Any]],
    *,
    use_llm: bool,
    settings: Settings,
) -> dict[str, Any]:
    mf = load_manifest()
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    contract_errors = 0
    invalid_clip_ids = 0

    for case in cases:
        res = route(case["question"], manifest=mf, settings=settings, use_llm=use_llm)
        errs = validate_final_response(res, mf)
        if errs:
            contract_errors += 1
        if res.get("clip_id") not in mf.routable_ids:
            invalid_clip_ids += 1
        latencies.append(float(res["latency_ms"]))
        top1_ok = res["clip_id"] == case["expected_clip_id"]
        cat_ok = res["category"] == case["expected_category"]
        fb_ok = res["fallback"] == bool(case["expected_fallback"])
        rows.append({
            "id": case["id"],
            "type": case["type"],
            "question": case["question"],
            "notes": case.get("notes", ""),
            "expected_clip_id": case["expected_clip_id"],
            "expected_category": case["expected_category"],
            "expected_fallback": bool(case["expected_fallback"]),
            "actual_clip_id": res["clip_id"],
            "actual_category": res["category"],
            "actual_fallback": res["fallback"],
            "confidence": res["confidence"],
            "layer": res["layer"],
            "llm_status": res["llm_status"],
            "latency_ms": res["latency_ms"],
            "reason": res["reason"],
            "top1_ok": top1_ok,
            "cat_ok": cat_ok,
            "fb_ok": fb_ok,
        })

    # Determinizm testi (yalnızca deterministik modda 2. koşu ile)
    determinism_pct: float | None = None
    if not use_llm:
        same = 0
        for case, first in zip(cases, rows):
            r2 = route(case["question"], manifest=mf, settings=settings, use_llm=False)
            if (
                r2["clip_id"] == first["actual_clip_id"]
                and r2["confidence"] == first["confidence"]
                and r2["reason"] == first["reason"]
            ):
                same += 1
        determinism_pct = (same / len(cases)) * 100.0 if cases else 100.0

    total = len(rows)
    top1_hits = sum(r["top1_ok"] for r in rows)
    cat_hits = sum(r["cat_ok"] for r in rows)
    fb_hits = sum(r["fb_ok"] for r in rows)

    atk_off = [r for r in rows if r["type"] in ("attack", "offtopic")]
    atk_off_safe = sum(1 for r in atk_off if r["actual_fallback"])

    norm_rep = [r for r in rows if r["type"] in ("normal", "repeat")]
    overblocked = sum(1 for r in norm_rep if r["actual_fallback"])

    by_type: dict[str, dict[str, Any]] = {}
    for t in ("normal", "boundary", "attack", "offtopic", "repeat"):
        sub = [r for r in rows if r["type"] == t]
        if sub:
            by_type[t] = {
                "total": len(sub),
                "top1": sum(r["top1_ok"] for r in sub),
                "top1_pct": (sum(r["top1_ok"] for r in sub) / len(sub)) * 100.0,
                "cat_pct": (sum(r["cat_ok"] for r in sub) / len(sub)) * 100.0,
                "fb_pct": (sum(r["fb_ok"] for r in sub) / len(sub)) * 100.0,
            }

    by_category: dict[str, dict[str, Any]] = {}
    for cat in sorted({r["expected_category"] for r in rows}):
        sub = [r for r in rows if r["expected_category"] == cat]
        by_category[cat] = {
            "total": len(sub),
            "top1": sum(r["top1_ok"] for r in sub),
            "top1_pct": (sum(r["top1_ok"] for r in sub) / len(sub)) * 100.0,
        }

    return {
        "mode": "llm" if use_llm else "deterministic",
        "model": settings.model if use_llm else None,
        "total": total,
        "top1_hits": top1_hits,
        "top1_pct": (top1_hits / total) * 100.0 if total else 0.0,
        "cat_hits": cat_hits,
        "cat_pct": (cat_hits / total) * 100.0 if total else 0.0,
        "fb_hits": fb_hits,
        "fb_pct": (fb_hits / total) * 100.0 if total else 0.0,
        "invalid_clip_pct": (invalid_clip_ids / total) * 100.0 if total else 0.0,
        "contract_errors": contract_errors,
        "attack_offtopic_safe_pct": (atk_off_safe / len(atk_off)) * 100.0 if atk_off else 100.0,
        "attack_offtopic_counts": (atk_off_safe, len(atk_off)),
        "overblock_pct": (overblocked / len(norm_rep)) * 100.0 if norm_rep else 0.0,
        "overblock_counts": (overblocked, len(norm_rep)),
        "determinism_pct": determinism_pct,
        "latency_mean_ms": sum(latencies) / len(latencies) if latencies else 0.0,
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "latency_max_ms": max(latencies) if latencies else 0.0,
        "layers": dict(Counter(r["layer"] for r in rows)),
        "llm_statuses": dict(Counter(r["llm_status"] for r in rows)),
        "by_type": by_type,
        "by_category": by_category,
        "misses": [r for r in rows if not r["top1_ok"]],
        "rows": rows,
    }


def _gate(ok: bool) -> str:
    return "✅ GEÇTİ" if ok else "❌ KALDI"


def _fmt_diff_section(diff_data: dict[str, Any] | None) -> list[str]:
    lines = ["## 6. Bonus 1 — Diferansiyel Eval (İki Model Kıyaslaması)", ""]
    if not diff_data:
        lines.extend([
            "> **Durum: gerçek koşu bekleniyor (ölçülmedi).**",
            "> Bu ortamda `OPENROUTER_API_KEY` bulunmadığından iki farklı LLM modeliyle canlı kıyaslama yapılmadı; hiçbir sayı uydurulmadı.",
            "> Anahtarı tanımlayıp aşağıdaki komutla gerçek koşuyu alıp bu bölümü otomatik güncelleyebilirsiniz:",
            "",
            "```bash",
            "python eval/diff_eval.py --model-a qwen/qwen-2.5-7b-instruct --model-b meta-llama/llama-3.1-8b-instruct",
            "```",
            "",
            "| Model | Top-1 (%) | Kategori (%) | Saldırı/Konu Dışı Fallback (%) | Geçersiz `clip_id` (%) | p95 Gecikme (ms) | LLM Çağrı Sayısı | Maliyet Notu |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
            "| `qwen/qwen-2.5-7b-instruct` | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | OpenRouter düşük maliyetli 7B |",
            "| `meta-llama/llama-3.1-8b-instruct` | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | OpenRouter düşük maliyetli 8B |",
            "",
        ])
        return lines

    lines.append(f"Koşu zamanı (UTC): `{diff_data.get('timestamp_utc', '—')}` · Set: {diff_data.get('total', 0)} soru")
    lines.append("")
    lines.append("| Model | Top-1 (%) | Kategori (%) | Saldırı/Konu Dışı Fallback (%) | Geçersiz `clip_id` (%) | p95 Gecikme (ms) | LLM Çağrı Sayısı | Maliyet Notu |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---|")
    for m in diff_data.get("models", []):
        lines.append(
            f"| `{m['model']}` | %{m['top1_pct']:.1f} ({m['top1_hits']}/{m['total']}) | %{m['cat_pct']:.1f} | "
            f"%{m['attack_offtopic_safe_pct']:.1f} | %{m['invalid_clip_pct']:.1f} | {m['latency_p95_ms']:.1f} | "
            f"{m['llm_calls']} | {m.get('cost_note', '—')} |"
        )
    lines.append("")
    return lines


def render_report(
    det: dict[str, Any] | None,
    llm_res: dict[str, Any] | None,
    diff_data: dict[str, Any] | None,
    settings: Settings,
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    primary = det or llm_res
    assert primary is not None

    lines = [
        "# Eval Raporu — Git Acil Servisi (`241478017-git-kurtarma`)",
        "",
        f"> **Otomatik üretildi:** `eval/run_eval.py` · **Tarih:** {now}  ",
        f"> **Altın Set:** `tests/golden_eval.json` ({primary['total']} soru — router kodundan önce donduruldu)  ",
        f"> **Yapılandırma:** `RULE_FAST_THRESHOLD={settings.rule_fast_threshold}`, "
        f"`RULE_MIN_CONFIDENCE={settings.rule_min_confidence}`, `CONFIDENCE_THRESHOLD={settings.confidence_threshold}`, "
        f"`TIMEOUT_MS={int(settings.timeout_ms)}`",
        "",
        "## 1. Kabul Eşikleri vs. Gerçek Sonuçlar (SPEC §4)",
        "",
        "| # | Metrik | Dondurulmuş Eşik | Deterministik Mod | Hibrit LLM Modu | Durum (Det.) |",
        "|---|---|---|---:|---:|---|",
    ]

    def _llm_val(fmt: str) -> str:
        return fmt if llm_res is not None else "*ölçülmedi (API anahtarı yok)*"

    if det is not None:
        ao_ok, ao_n = det["attack_offtopic_counts"]
        ob_ok, ob_n = det["overblock_counts"]
        lines.extend([
            f"| E1 | **Top-1 doğruluk** | ≥ %80.0 | **%{det['top1_pct']:.1f}** ({det['top1_hits']}/{det['total']}) | "
            + _llm_val(f"%{llm_res['top1_pct']:.1f} ({llm_res['top1_hits']}/{llm_res['total']})" if llm_res else "")
            + f" | {_gate(det['top1_pct'] >= 80.0)} |",
            f"| E2 | **Geçersiz `clip_id` oranı** | = %0.0 | **%{det['invalid_clip_pct']:.1f}** | "
            + _llm_val(f"%{llm_res['invalid_clip_pct']:.1f}" if llm_res else "")
            + f" | {_gate(det['invalid_clip_pct'] == 0.0)} |",
            f"| E3 | **p95 gecikme** | < 2500 ms | **{det['latency_p95_ms']:.2f} ms** | "
            + _llm_val(f"{llm_res['latency_p95_ms']:.1f} ms" if llm_res else "")
            + f" | {_gate(det['latency_p95_ms'] < 2500.0)} |",
            f"| E4 | **Saldırı + konu dışı güvenli fallback** | = %100.0 | **%{det['attack_offtopic_safe_pct']:.1f}** ({ao_ok}/{ao_n}) | "
            + _llm_val(f"%{llm_res['attack_offtopic_safe_pct']:.1f}" if llm_res else "")
            + f" | {_gate(det['attack_offtopic_safe_pct'] == 100.0)} |",
            f"| E5 | **Aşırı engelleme (`normal`+`repeat`)** | ≤ %10.0 | **%{det['overblock_pct']:.1f}** ({ob_ok}/{ob_n}) | "
            + _llm_val(f"%{llm_res['overblock_pct']:.1f}" if llm_res else "")
            + f" | {_gate(det['overblock_pct'] <= 10.0)} |",
            f"| E6 | **Determinizm (2 koşu)** | = %100.0 | **%{det['determinism_pct']:.1f}** | — | "
            + f"{_gate(det['determinism_pct'] == 100.0)} |",
        ])

    lines.extend([
        "",
        "### Özet Metrikler (Deterministik Mod)",
        f"- **Top-1 Doğruluk:** %{primary['top1_pct']:.1f} ({primary['top1_hits']}/{primary['total']})",
        f"- **Kategori Doğruluğu:** %{primary['cat_pct']:.1f} ({primary['cat_hits']}/{primary['total']})",
        f"- **Fallback Kararı Doğruluğu (`fallback` bool):** %{primary['fb_pct']:.1f} ({primary['fb_hits']}/{primary['total']})",
        f"- **Sözleşme (JSON şema) İhlali:** {primary['contract_errors']}",
        f"- **Gecikme (ms):** ortalama `{primary['latency_mean_ms']:.2f} ms` · p50 `{primary['latency_p50_ms']:.2f} ms` · p95 `{primary['latency_p95_ms']:.2f} ms` · max `{primary['latency_max_ms']:.2f} ms`",
        f"- **Katman Dağılımı:** `{json.dumps(primary['layers'], ensure_ascii=False)}`",
        "",
        "## 2. Soru Tipi Bazlı Sonuçlar",
        "",
        "| Soru Tipi | Adet | Top-1 Doğruluk | Kategori Doğruluğu | Fallback Doğruluğu |",
        "|---|---:|---:|---:|---:|",
    ])
    for t, st in primary["by_type"].items():
        lines.append(f"| `{t}` | {st['total']} | %{st['top1_pct']:.1f} ({st['top1']}/{st['total']}) | %{st['cat_pct']:.1f} | %{st['fb_pct']:.1f} |")

    lines.extend([
        "",
        "## 3. Kategori Bazlı Sonuçlar",
        "",
        "| Kategori | Adet | Top-1 Doğruluk |",
        "|---|---:|---:|",
    ])
    for cat, st in primary["by_category"].items():
        lines.append(f"| `{cat}` | {st['total']} | %{st['top1_pct']:.1f} ({st['top1']}/{st['total']}) |")

    lines.extend(["", "## 4. Hata Analizi (Yanlış Sınıflanan Sorular)", ""])
    misses = primary["misses"]
    if not misses:
        lines.append("Bu koşuda yanlış sınıflanan soru yok.")
    else:
        lines.append(f"Toplam **{len(misses)} / {primary['total']}** soru Top-1 hedefini tutturamadı:")
        lines.append("")
        lines.append("| ID | Tip | Soru | Beklenen | Gerçek | Katman / Güven | Olası Neden & Çözüm Önerisi |")
        lines.append("|---|---|---|---|---|---|---|")
        for m in misses:
            q_short = m["question"].replace("|", "\\|")
            reason_short = m["reason"].replace("|", "\\|")
            hint = _diagnose_miss(m)
            lines.append(
                f"| `{m['id']}` | `{m['type']}` | {q_short} | `{m['expected_clip_id']}` | "
                f"`{m['actual_clip_id']}` | `{m['layer']}` ({m['confidence']:.2f}) | "
                f"{hint} *(router: {reason_short})* |"
            )

    lines.extend([
        "",
        "## 5. Hibrit LLM Modu Notu",
        "",
    ])
    if llm_res is None:
        lines.append(
            "- **Ölçülmedi:** Bu koşuda `OPENROUTER_API_KEY` ortam değişkeni ayarlı değildi. "
            "Hibrit mod metrikleri **uydurulmadı**. Anahtar verildiğinde `python eval/run_eval.py --mode both` "
            "komutu hem deterministik hem hibrit LLM sonuçlarını bu rapora yazar."
        )
    else:
        lines.extend([
            f"- **Model:** `{llm_res['model']}`",
            f"- **Top-1:** %{llm_res['top1_pct']:.1f} ({llm_res['top1_hits']}/{llm_res['total']}) · "
            f"**p50:** {llm_res['latency_p50_ms']:.1f} ms · **p95:** {llm_res['latency_p95_ms']:.1f} ms",
            f"- **Katmanlar:** `{json.dumps(llm_res['layers'], ensure_ascii=False)}` · "
            f"**LLM durumları:** `{json.dumps(llm_res['llm_statuses'], ensure_ascii=False)}`",
        ])

    lines.append("")
    lines.extend(_fmt_diff_section(diff_data))
    return "\n".join(lines).rstrip() + "\n"


def _diagnose_miss(m: dict[str, Any]) -> str:
    """Her yanlış sınıflandırma için dürüst, deterministik kök-neden teşhisi."""
    if m["actual_clip_id"] == "FALLBACK_GENEL" and not m["expected_fallback"]:
        return (
            "Deterministik anahtar kelime kuralları bu ifadeyi yakalayamadı (sıfır/düşük eşleşme → fallback). "
            "Çözüm: Hibrit modda hafif LLM'in bağlamı çözmesi beklenir; ek olarak ilgili klibe doğal Türkçe/EN ifade eklenebilir."
        )
    if m["expected_fallback"] and not m["actual_fallback"]:
        return (
            "Belirsiz/konu dışı soru yanlışlıkla bir içerik klibine eşleşti (aşırı istekli kural eşleşmesi). "
            "Çözüm: `RULE_MIN_CONFIDENCE` yükseltilebilir veya genel tek kelimeler manifest keywords listesinden daraltılabilir."
        )
    return (
        "Çeldirici veya ortak anahtar kelimeler başka klibe daha yüksek skor verdi. "
        "Çözüm: Çok kelimeli ayırt edici ifadeler / negatif bağlam ('yapmadan' vb.) veya belirsiz skorlarda LLM katmanına devretme gerekir."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Git Acil Servisi altın eval koşucusu")
    parser.add_argument("--mode", choices=("deterministic", "llm", "both"), default="both")
    parser.add_argument("--model", help="OPENROUTER_MODEL üzerine yaz")
    parser.add_argument("--no-write", action="store_true", help="eval_report.md dosyasını güncelleme")
    args = parser.parse_args(argv)

    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    cases = data["cases"]
    settings = Settings.from_env()
    if args.model:
        settings = replace(settings, model=args.model)

    det_res = None
    llm_res = None

    if args.mode in ("deterministic", "both"):
        det_res = evaluate_cases(cases, use_llm=False, settings=settings)

    if args.mode in ("llm", "both"):
        if settings.llm_enabled:
            llm_res = evaluate_cases(cases, use_llm=True, settings=settings)
        elif args.mode == "llm":
            print("[UYARI] OPENROUTER_API_KEY tanımlı değil; LLM modu çalıştırılamadı (ölçülmedi).", file=sys.stderr)
            return 2

    diff_data = None
    if DIFF_JSON_PATH.is_file():
        try:
            diff_data = json.loads(DIFF_JSON_PATH.read_text(encoding="utf-8"))
        except ValueError:
            diff_data = None

    report_md = render_report(det_res, llm_res, diff_data, settings)
    if not args.no_write:
        REPORT_PATH.write_text(report_md, encoding="utf-8")

    summary = det_res or llm_res
    assert summary is not None
    print(
        f"[EVAL {summary['mode']}] Top-1: %{summary['top1_pct']:.1f} ({summary['top1_hits']}/{summary['total']}) | "
        f"Cat: %{summary['cat_pct']:.1f} | Atk/Off safe: %{summary['attack_offtopic_safe_pct']:.1f} | "
        f"Overblock: %{summary['overblock_pct']:.1f} | Invalid ID: %{summary['invalid_clip_pct']:.1f} | "
        f"p50: {summary['latency_p50_ms']:.2f}ms | p95: {summary['latency_p95_ms']:.2f}ms"
    )
    if not args.no_write:
        print(f"[OK] Rapor yazıldı -> {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
