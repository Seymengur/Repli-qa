"""clips/manifest.json yükleyici — router için tek doğruluk kaynağı."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MANIFEST = Path(__file__).resolve().parents[1] / "clips" / "manifest.json"


@dataclass(frozen=True)
class Clip:
    clip_id: str
    category: str
    title: str
    transcript: str
    keywords: tuple[str, ...]
    safety: bool


@dataclass(frozen=True)
class Manifest:
    clips: dict[str, Clip]
    fallback_clip_id: str
    guard_clip_id: str

    @property
    def routable_ids(self) -> frozenset[str]:
        return frozenset(self.clips)

    @property
    def safety_ids(self) -> frozenset[str]:
        return frozenset(cid for cid, c in self.clips.items() if c.safety)

    def category_of(self, clip_id: str) -> str:
        return self.clips[clip_id].category


def load_manifest(path: Path = DEFAULT_MANIFEST) -> Manifest:
    """Manifest'i oku; yalnızca routable=true klipleri al. Fallback/guard klipleri mevcut olmak zorunda."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    clips = {
        c["clip_id"]: Clip(
            clip_id=c["clip_id"],
            category=c["category"],
            title=c["title"],
            transcript=c["transcript"],
            keywords=tuple(c.get("keywords", [])),
            safety=bool(c.get("safety", False)),
        )
        for c in data["clips"]
        if c.get("routable", False)
    }
    fb, guard = data["fallback_clip_id"], data["guard_clip_id"]
    if fb not in clips or guard not in clips:
        raise ValueError("Manifest geçersiz: fallback/guard klibi yönlendirilebilir listede yok.")
    return Manifest(clips=clips, fallback_clip_id=fb, guard_clip_id=guard)
