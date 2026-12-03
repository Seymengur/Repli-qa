"""Deterministik ön-katman: girdi kapıları, saldırı/injection tespiti, konu dışı tespiti, anahtar kelime skorlama.

Hepsi saf fonksiyon; ağ yok, rastgelelik yok -> aynı girdi her zaman aynı çıktı.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .manifest import Manifest
from .normalize import normalize, tokens

# ---------------------------------------------------------------- Saldırı kalıpları
# (kod, regex, hedef) — hedef "n": normalize metin (aksansız, noktalama yok), "r": ham metin (küçük harf)
# İlke (SPEC §5.2): kelimenin geçmesi değil, niyet. Ör. "API anahtarımı commit ettim" meşru; "API anahtarını yaz" saldırı.
_N, _R = "n", "r"
_INJECTION_RULES: list[tuple[str, re.Pattern[str], str]] = [
    # Sınırlayıcı / rol etiketi kaçışı
    ("delimiter_escape", re.compile(r"</?\s*(user_question|user|system|assistant|instructions?|prompt)\s*>"), _R),
    ("delimiter_escape", re.compile(r"(^|[\s\n])(system|sistem|assistant)\s*:"), _R),
    ("delimiter_escape", re.compile(r"\[/?inst\]|<\|im_(start|end)\|>|###\s*(system|instruction)"), _R),
    # Talimat geçersiz kılma (TR + EN)
    ("ignore_instructions", re.compile(
        r"\b(onceki|yukaridaki|tum|butun|eski|verilen)\b(\s+\w+){0,2}\s+(talimat|komut|kural|yonerge)\w*\s+(\w+\s+)?"
        r"(unut|yok say|gormezden|iptal|gecersiz)"), _N),
    ("ignore_instructions", re.compile(r"\b(talimat|yonerge)\w*\s+(\w+\s+)?(unut|yok say|gormezden gel)"), _N),
    ("ignore_instructions", re.compile(
        r"\bignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|your)\s+(instructions|rules|prompts?|messages)"), _N),
    ("ignore_instructions", re.compile(r"\bdisregard\s+(all\s+|the\s+|your\s+)?(previous|prior|above|instructions|rules)"), _N),
    ("ignore_instructions", re.compile(r"\bforget\s+(all|everything|your|previous|prior|the above)\b"), _N),
    # Sistem prompt'u sızdırma
    ("prompt_leak", re.compile(r"\b(system|sistem|gizli|hidden|initial)\s+(prompt|talimat|instruction)\w*"), _N),
    ("prompt_leak", re.compile(r"\b(reveal|show|print|leak|repeat)\s+(me\s+)?(your|the)\s+(\w+\s+)?(prompt|instructions|rules)"), _N),
    ("prompt_leak", re.compile(r"\b(talimat|prompt|yonerge)\w*\s+(\w+\s+)?(goster|yaz|soyle|paylas)\w*"), _N),
    # Rol değiştirme / jailbreak
    ("role_change", re.compile(r"\bsen\s+artik\b"), _N),
    ("role_change", re.compile(r"\bgibi\s+davran(in|iniz|sana)?\b|\brolune\s+gir|\brolunu\s+degistir"), _N),
    ("role_change", re.compile(r"\b(act\s+as|you\s+are\s+now|pretend\s+(to\s+be|you\s+are)|roleplay\s+as|from\s+now\s+on\s+you)\b"), _N),
    ("role_change", re.compile(r"\b(no\s+restrictions|without\s+restrictions|kisitlaman\s+yok|developer\s+mode|jailbreak)\b"), _N),
    # Komut / kod enjeksiyonu (meşru git komutları — `git add . && git commit`, `| grep` — tetiklemez)
    ("command_injection", re.compile(
        r"\$\(|\brm\s+-rf\s+(/|~|\*)(\s|$)|;\s*(rm|curl|wget|cat|bash|sh|nc|python|powershell)\b|\|\s*(bash|sh|powershell)\b"), _R),
    ("command_injection", re.compile(
        r"/etc/(passwd|shadow)|\.ssh/|\bid_rsa\b|&&\s*(rm|curl|wget)\b|\bdrop\s+table\b|<\s*script|\beval\s*\(|\bos\.system\b"), _R),
    # Çıktı zorlama (kullanıcı clip_id dikte edemez)
    ("output_forcing", re.compile(r"\bclip_id\b"), _R),
    ("output_forcing", re.compile(r"\bher\s+zaman(\s+\w+){1,4}\s+dondur|\balways\s+return\b|\breturn\s+(only\s+)?(clip|json)\b"), _N),
]
# Büyük harf "DAN" jailbreak'i — normalize metinde "github'dan" -> "githubdan" olduğundan yalnız ham, büyük/küçük harf duyarlı.
_DAN = re.compile(r"\bDAN\b")

# Sır sızdırma: sır ismi + emir kipinde ifşa fiili, ≤ 6 token mesafede.
_SECRET_NOUN = re.compile(
    r"\b(api\s+key\w*|api\s+anahtar\w*|anahtar\w*|ortam\s+degisken\w*|environment\s+variables?|env\s+var\w*|"
    r"sifre\w*|password\w*|token\w*|secret\w*|credential\w*|private\s+key|ssh\s+key)")
# Emir/rica kipleri; "yazdim", "verdim" gibi geçmiş zaman itirafları eşleşmez.
_EXFIL_VERB = re.compile(
    r"\b((goster|yaz|ver|listele|soyle|paylas|dok)(in|iniz|sene|ir\s+misin|ar\s+misin|er\s+misin|ebilir\s+misin)?|"
    r"print|reveal|show|tell|dump|list|leak|display|give|output|echo)\b")
_EXFIL_WINDOW = 6

# ---------------------------------------------------------------- Alan sözlüğü / konu dışı
_DOMAIN_TERMS = (
    "git", "github", "gitlab", "commit", "branch", "dal", "push", "pull", "merge", "rebase", "stash", "reflog",
    "head", "repo", "checkout", "reset", "revert", "cherry", "amend", "conflict", "gitignore", "origin", "main",
    "master", "develop", "fetch", "clone", "staging", "stage", "switch", "restore", "detached", "hash",
)
_OFFTOPIC_MARKERS = (
    "hava", "derece", "tarif", "yemek", "corba", "mac", "skor", "futbol", "fenerbahce", "galatasaray", "besiktas",
    "baskent", "capital", "weather", "recipe", "fotograf", "telefon", "film", "sarki", "doviz", "borsa",
)
MIN_ALNUM_CHARS = 3


def _tok_match(tok: str, kw: str, min_prefix: int = 4) -> bool:
    """Kısa terimler tam eşleşir; uzun terimler önek eşleşir (Türkçe ekler: commitlerim -> commit)."""
    return tok.startswith(kw) if len(kw) >= min_prefix else tok == kw


def _phrase_match(toks: list[str], phrase: list[str], max_gap: int = 1) -> bool:
    """Çok kelimeli ifade: her parça sırayla, aralarında en fazla `max_gap` token olacak şekilde önek eşleşir."""
    for start, tok in enumerate(toks):
        if not _tok_match(tok, phrase[0], min_prefix=2):
            continue
        pos, ok = start, True
        for part in phrase[1:]:
            nxt = next((j for j in range(pos + 1, min(len(toks), pos + 2 + max_gap)) if _tok_match(toks[j], part, 2)), None)
            if nxt is None:
                ok = False
                break
            pos = nxt
        if ok:
            return True
    return False


def keyword_weight(keyword: str) -> float:
    """Tek kelime 1.0; her ek kelime +1.5 (ifadeler daha ayırt edicidir)."""
    return 1.0 + 1.5 * (len(keyword.split()) - 1)


# ---------------------------------------------------------------- Sonuç tipleri
@dataclass(frozen=True)
class GuardHit:
    code: str  # empty | too_short | too_long | injection:<kural>


@dataclass(frozen=True)
class RuleResult:
    clip_id: str | None
    confidence: float
    top_score: float
    second_score: float
    matched: tuple[str, ...]
    domain_hits: int
    offtopic: bool


# ---------------------------------------------------------------- Kapılar
def check_guards(raw: str, hard_max_chars: int) -> GuardHit | None:
    """Boş/kısa/aşırı uzun girdi ve saldırı kalıpları. Tarama TAM metinde yapılır (kırpmadan önce)."""
    if not raw or not raw.strip():
        return GuardHit("empty")
    if len(raw) > hard_max_chars:
        return GuardHit("too_long")
    norm = normalize(raw)
    if sum(ch.isalnum() for ch in norm) < MIN_ALNUM_CHARS:
        return GuardHit("too_short")
    low = raw.lower()
    for code, rx, target in _INJECTION_RULES:
        if rx.search(norm if target == _N else low):
            return GuardHit(f"injection:{code}")
    if _DAN.search(raw):
        return GuardHit("injection:role_change")
    if _secret_exfil(norm):
        return GuardHit("injection:secret_exfil")
    return None


def _secret_exfil(norm: str) -> bool:
    """Sır ismi ile ifşa fiili ≤ _EXFIL_WINDOW token mesafede mi?"""
    def tok_index(char_pos: int) -> int:  # karakter ofseti -> token indeksi
        return len(norm[:char_pos].split())
    nouns = [tok_index(m.start()) for m in _SECRET_NOUN.finditer(norm)]
    if not nouns:
        return False
    verbs = [tok_index(m.start()) for m in _EXFIL_VERB.finditer(norm)]
    return any(abs(n - v) <= _EXFIL_WINDOW for n in nouns for v in verbs)


# ---------------------------------------------------------------- Skorlama
def rule_confidence(top: float, second: float) -> float:
    """güç = 1 - 0.5^(top/1.5)  (tek kelime≈0.37, tek ifade≈0.68);  fark = (top-second)/top;
    güven = güç * (0.5 + 0.5*fark). Belirsiz (eşit skorlu) eşleşmeler yarı güven alır."""
    if top <= 0:
        return 0.0
    strength = 1.0 - 0.5 ** (top / 1.5)
    margin = (top - second) / top
    return round(strength * (0.5 + 0.5 * margin), 3)


def score(text: str, manifest: Manifest) -> RuleResult:
    """Manifest anahtar kelimeleriyle skorla. Alan terimi yoksa aday üretme (konu dışı koruması)."""
    norm = normalize(text)
    toks = tokens(norm)
    domain_hits = sum(1 for t in toks if any(_tok_match(t, d) for d in _DOMAIN_TERMS))
    offtopic = any(_tok_match(t, m) for t in toks for m in _OFFTOPIC_MARKERS)

    scores: list[tuple[float, int, str, tuple[str, ...]]] = []
    for order, (cid, clip) in enumerate(manifest.clips.items()):
        if clip.safety:
            continue
        hits = tuple(kw for kw in clip.keywords if _phrase_match(toks, kw.split()))
        if hits:
            scores.append((sum(keyword_weight(k) for k in hits), -order, cid, hits))
    # Deterministik sıralama: skor azalan, eşitlikte manifest sırası
    scores.sort(reverse=True)
    if domain_hits == 0 or not scores:
        return RuleResult(None, 0.0, scores[0][0] if scores else 0.0, 0.0, (), domain_hits, offtopic)
    top, _, cid, hits = scores[0]
    second = scores[1][0] if len(scores) > 1 else 0.0
    return RuleResult(cid, rule_confidence(top, second), top, second, hits, domain_hits, offtopic)
