"""Ortam değişkenlerinden yapılandırma (anahtar yalnızca buradan okunur, asla loglanmaz)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_float(name: str, default: float, lo: float, hi: float) -> float:
    """Bozuk/aralık dışı değerde varsayılana düş; asla exception fırlatma."""
    raw = os.environ.get(name)
    try:
        val = float(raw) if raw not in (None, "") else default
    except ValueError:
        return default
    return val if lo <= val <= hi else default


_PLACEHOLDER_KEYS = {"", "your_key_here", "your_api_key"}
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


def _clean_env_key(name: str) -> str | None:
    raw = (os.environ.get(name) or "").strip()
    if raw in _PLACEHOLDER_KEYS:
        return None
    return raw


@dataclass(frozen=True)
class Settings:
    api_key: str | None = field(default=None, repr=False)  # repr=False: anahtar log/print'e sızmasın
    provider: str = "openrouter"
    model: str = "qwen/qwen-2.5-7b-instruct"
    timeout_ms: float = 5000.0
    confidence_threshold: float = 0.55
    rule_fast_threshold: float = 0.60
    rule_min_confidence: float = 0.30
    max_input_chars: int = 500
    hard_max_chars: int = 10000

    @property
    def llm_enabled(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls) -> "Settings":
        gemini_key = _clean_env_key("GEMINI_API_KEY") or _clean_env_key("GOOGLE_API_KEY")
        openrouter_key = _clean_env_key("OPENROUTER_API_KEY")

        if gemini_key:
            provider = "gemini"
            key: str | None = gemini_key
            model = (os.environ.get("GEMINI_MODEL") or os.environ.get("OPENROUTER_MODEL") or DEFAULT_GEMINI_MODEL).strip()
        elif openrouter_key:
            provider = "openrouter"
            key = openrouter_key
            model = (os.environ.get("OPENROUTER_MODEL") or cls.model).strip()
        else:
            provider = "none"
            key = None
            model = (os.environ.get("GEMINI_MODEL") or os.environ.get("OPENROUTER_MODEL") or cls.model).strip()

        return cls(
            api_key=key,
            provider=provider,
            model=model,
            timeout_ms=_env_float("TIMEOUT_MS", 5000.0, 100.0, 30000.0),
            confidence_threshold=_env_float("CONFIDENCE_THRESHOLD", 0.55, 0.0, 1.0),
            rule_fast_threshold=_env_float("RULE_FAST_THRESHOLD", 0.60, 0.0, 1.0),
            rule_min_confidence=_env_float("RULE_MIN_CONFIDENCE", 0.30, 0.0, 1.0),
            max_input_chars=int(_env_float("MAX_INPUT_CHARS", 500, 50, 5000)),
        )
