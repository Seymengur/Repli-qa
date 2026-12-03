#!/usr/bin/env python3
"""Bonus 1: İki farklı OpenRouter modelini AYNI altın sette kıyaslayan diferansiyel eval koşucusu.

API anahtarı yoksa asla sonuç uydurmaz; uyarı verip temizce çıkar.

Kullanım:
    python eval/diff_eval.py
    python eval/diff_eval.py --model-a qwen/qwen-2.5-7b-instruct --model-b meta-llama/llama-3.1-8b-instruct
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.run_eval import DIFF_JSON_PATH, GOLDEN_PATH, REPORT_PATH, evaluate_cases, render_report  # noqa: E402
from src.config import Settings  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bonus 1 — İki model diferansiyel eval")
    parser.add_argument("--model-a", default=os.environ.get("OPENROUTER_MODEL", "qwen/qwen-2.5-7b-instruct"))
    parser.add_argument("--model-b", default=os.environ.get("OPENROUTER_MODEL_B", "meta-llama/llama-3.1-8b-instruct"))
    parser.add_argument(
        "--force-llm-ambiguous",
        action="store_true",
        help="Kural hızlı yolu eşiğini 1.01 yaparak guard dışı tüm soruları LLM'e yönlendir (saf model kıyası).",
    )
    args = parser.parse_args(argv)

    base = Settings.from_env()
    if not base.llm_enabled:
        print(
            "[UYARI] OPENROUTER_API_KEY tanımlı değil. Diferansiyel eval için gerçek API anahtarı gerekir; "
            "hiçbir sonuç uydurulmadı.",
            file=sys.stderr,
        )
        return 2

    cases = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["cases"]
    det_res = evaluate_cases(cases, use_llm=False, settings=base)

    results = []
    for model_slug in (args.model_a, args.model_b):
        cfg = replace(base, model=model_slug)
        if args.force_llm_ambiguous:
            cfg = replace(cfg, rule_fast_threshold=1.01)
        res = evaluate_cases(cases, use_llm=True, settings=cfg)
        llm_calls = sum(v for k, v in res["llm_statuses"].items() if k != "not_called")
        results.append({
            "model": model_slug,
            "total": res["total"],
            "top1_hits": res["top1_hits"],
            "top1_pct": round(res["top1_pct"], 2),
            "cat_pct": round(res["cat_pct"], 2),
            "attack_offtopic_safe_pct": round(res["attack_offtopic_safe_pct"], 2),
            "invalid_clip_pct": round(res["invalid_clip_pct"], 2),
            "latency_p50_ms": round(res["latency_p50_ms"], 2),
            "latency_p95_ms": round(res["latency_p95_ms"], 2),
            "llm_calls": llm_calls,
            "cost_note": f"~{llm_calls} istek × <=120 çıktı token (düşük maliyetli küçük model)",
        })
        print(
            f"[DIFF] {model_slug}: Top-1 %{res['top1_pct']:.1f} ({res['top1_hits']}/{res['total']}) | "
            f"p95 {res['latency_p95_ms']:.1f} ms | LLM çağrısı {llm_calls}"
        )

    diff_payload = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "total": len(cases),
        "force_llm_ambiguous": args.force_llm_ambiguous,
        "models": results,
    }
    DIFF_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    DIFF_JSON_PATH.write_text(json.dumps(diff_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Ana eval_report.md'yi de güncelleyelim (model A'yı hibrit sütununda göster)
    primary_llm = evaluate_cases(cases, use_llm=True, settings=replace(base, model=args.model_a))
    REPORT_PATH.write_text(render_report(det_res, primary_llm, diff_payload, base), encoding="utf-8")
    print(f"[OK] Diferansiyel eval kaydedildi -> {DIFF_JSON_PATH} ve {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
