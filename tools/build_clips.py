"""Klip arşivi üreticisi: clips/manifest.json + clips/scenes/<ID>.json dosyalarını yazar.

Klipler özgündür: her klip, tarayıcıda Canvas ile oynatılan bir "terminal sahnesi" (zaman çizelgeli
satırlar) ve Web Speech API ile seslendirilen bir transkriptten oluşur. Telifli içerik yoktur.
Çalıştırma:  python tools/build_clips.py
"""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIPS_DIR = ROOT / "clips"
SCENES_DIR = CLIPS_DIR / "scenes"

# Kategori -> sahne vurgu rengi (UI teması)
CATEGORY_ACCENT = {
    "kayip-commit": "#ff5d5d",
    "commit-duzeltme": "#ffb347",
    "uzak-repo": "#5db8ff",
    "birlestirme": "#c58bff",
    "calisma-alani": "#5dffa8",
    "guvenlik": "#ff4fd8",
    "sistem": "#9aa4b2",
}

# Her klip: (clip_id, category, title, transcript, keywords, lines)
# keywords: normalize edilmiş (küçük harf, aksansız, noktalama yok) TR+EN ifadeler.
# lines: terminal sahnesi; ("$", komut) | (">", çıktı) | ("#", not)
CLIPS: list[dict] = [
    {
        "clip_id": "RESET_HARD_REFLOG", "category": "kayip-commit",
        "title": "reset --hard sonrası kayıp commitler",
        "transcript": "Sakin ol, commitlerin hâlâ orada. git reflog ile reset öncesindeki HEAD konumunu bul, "
                      "sonra git reset --hard HEAD@{1} ile geri dön. Erişilemeyen reflog girdileri varsayılan olarak 30 gün saklanır.",
        "keywords": ["reset hard", "hard reset", "reflog", "kayip commit", "kaybolan commit", "commit kayb",
                     "commit gitti", "lost commit", "undo reset", "reset geri", "recover commit"],
        "lines": [("$", "git reflog"), (">", "1a2b3c4 HEAD@{0}: reset: moving to HEAD~3"),
                  (">", "9f8e7d6 HEAD@{1}: commit: odeme modulu bitti"),
                  ("$", "git reset --hard HEAD@{1}"), (">", "HEAD is now at 9f8e7d6 odeme modulu bitti"),
                  ("#", "Kurtarıldı. Reflog = Git'in kara kutusu.")],
    },
    {
        "clip_id": "BRANCH_DELETED", "category": "kayip-commit",
        "title": "Silinen branch'i geri getirme",
        "transcript": "Silinen branch'in commitleri hemen kaybolmaz. Silme mesajındaki hash'i ya da git reflog içindeki "
                      "son commit'i bul, git branch <ad> <hash> ile branch'i yeniden oluştur.",
        "keywords": ["branch sil", "silinen branch", "deleted branch", "branch geri", "dal sil", "silinen dal",
                     "restore branch", "recover branch", "branch kayb", "branch gitti", "undelete branch"],
        "lines": [("$", "git branch -D feature/login"), (">", "Deleted branch feature/login (was 7c1d2e3)."),
                  ("#", "Hash'i not al: 7c1d2e3"), ("$", "git branch feature/login 7c1d2e3"),
                  ("$", "git switch feature/login"), ("#", "Branch geri döndü.")],
    },
    {
        "clip_id": "STASH_LOST", "category": "kayip-commit",
        "title": "Drop edilen stash'i kurtarma",
        "transcript": "Drop edilen stash, sahipsiz bir commit olarak bir süre daha durur. Drop çıktısındaki hash'i kullan "
                      "ya da git fsck --no-reflog ile dangling commit'leri bul, git stash apply <hash> ile geri uygula.",
        "keywords": ["stash", "stash drop", "stash kayb", "stash sil", "stash gitti", "stash clear", "lost stash",
                     "dropped stash", "stash geri", "dangling commit"],
        "lines": [("$", "git stash drop"), (">", "Dropped refs/stash@{0} (4e5f6a7...)"),
                  ("$", "git fsck --no-reflog | grep 'dangling commit'"), (">", "dangling commit 4e5f6a7"),
                  ("$", "git stash apply 4e5f6a7"), ("#", "Değişiklikler geri geldi.")],
    },
    {
        "clip_id": "AMEND_LAST", "category": "commit-duzeltme",
        "title": "Son commit'i düzeltme (amend)",
        "transcript": "Son commit henüz push edilmediyse git commit --amend ile mesajı düzeltebilirsin. Unuttuğun dosyayı "
                      "önce git add ile ekle, sonra amend ile aynı commit'e kat. Push ettiysen amend geçmişi yeniden yazar, dikkat.",
        "keywords": ["amend", "commit mesaj", "commit message", "mesaji degistir", "mesaji duzelt", "yazim hata",
                     "typo", "eklemeyi unut", "forgot to add", "edit commit", "change commit message", "commite ekle"],
        "lines": [("$", "git add unutulan_dosya.py"), ("$", "git commit --amend -m \"Giriş formu doğrulaması\""),
                  (">", "[main 2b3c4d5] Giriş formu doğrulaması"), ("#", "Push edilmişse: önce ekiple konuş.")],
    },
    {
        "clip_id": "UNDO_LAST_COMMIT", "category": "commit-duzeltme",
        "title": "Son commit'i geri al, değişiklikleri koru",
        "transcript": "git reset --soft HEAD~1 son commit'i geri alır ve değişiklikleri staging alanında bırakır. "
                      "--mixed kullanırsan değişiklikler çalışma dizininde kalır ama stage'den çıkar.",
        "keywords": ["son commit geri", "commit geri al", "undo last commit", "undo commit", "reset soft",
                     "soft reset", "degisiklik kal", "keep changes", "uncommit", "reset mixed"],
        "lines": [("$", "git reset --soft HEAD~1"), ("$", "git status"), (">", "Changes to be committed: ..."),
                  ("#", "Commit gitti, emeğin duruyor.")],
    },
    {
        "clip_id": "WRONG_BRANCH", "category": "commit-duzeltme",
        "title": "Yanlış branch'e atılan commit",
        "transcript": "Önce doğru branch'e geç ve git cherry-pick <hash> ile commit'i oraya taşı. Sonra yanlış branch'e dön; "
                      "push etmediysen git reset --hard HEAD~1 ile fazlalığı kaldır.",
        "keywords": ["yanlis branch", "yanlis dal", "wrong branch", "cherry pick", "baska branch",
                     "commit tasi", "move commit"],
        "lines": [("$", "git switch develop"), ("$", "git cherry-pick 5d6e7f8"), ("$", "git switch main"),
                  ("$", "git reset --hard HEAD~1"), ("#", "Commit doğru adreste.")],
    },
    {
        "clip_id": "REVERT_PUSHED", "category": "uzak-repo",
        "title": "Push edilmiş commit'i güvenle geri alma",
        "transcript": "Paylaşılmış geçmişi yeniden yazma. git revert <hash> hatalı commit'i tersine çeviren yeni bir commit "
                      "oluşturur; normal git push ile gönderirsin, kimsenin geçmişi bozulmaz.",
        "keywords": ["revert", "push geri", "pushladigim commit", "push ettigim commit", "pushed commit",
                     "gecmisi bozma", "without rewriting history", "undo pushed"],
        "lines": [("$", "git revert 8a9b0c1"), (">", "[main d2e3f4a] Revert \"hatali fiyat hesabi\""),
                  ("$", "git push"), ("#", "Geçmiş temiz, ekip mutlu.")],
    },
    {
        "clip_id": "FORCE_PUSH_OOPS", "category": "uzak-repo",
        "title": "Force push ile başkasının işini ezmek",
        "transcript": "Panik yok: eski uç ya arkadaşının yerel deposunda ya da reflog'da duruyor. Eski hash'i bul, branch'i "
                      "ona döndür ve --force-with-lease ile tekrar gönder. Bundan sonra düz --force yerine hep --force-with-lease kullan.",
        "keywords": ["force push", "push force", "force with lease", "ezdi", "commit ez", "uzerine yaz",
                     "overwrote", "overwrite remote"],
        "lines": [("$", "git reflog show origin/main"), (">", "c3d4e5f origin/main@{1}: update by push"),
                  ("$", "git reset --hard c3d4e5f"), ("$", "git push --force-with-lease"),
                  ("#", "Kural: --force değil, --force-with-lease.")],
    },
    {
        "clip_id": "MERGE_CONFLICT", "category": "birlestirme",
        "title": "Merge conflict çözme / iptal",
        "transcript": "İşaretler arasındaki iki sürümden doğru olanı seç, işaretleri sil; sonra git add ve git commit ile "
                      "birleştirmeyi tamamla. Vazgeçmek istersen git merge --abort her şeyi merge öncesine döndürür.",
        "keywords": ["merge conflict", "conflict", "cakisma", "catisma", "merge abort", "abort merge", "merge iptal",
                     "merge geri", "conflict coz", "unmerged"],
        "lines": [("$", "git merge feature/sepet"), (">", "CONFLICT (content): Merge conflict in sepet.js"),
                  ("#", "<<<<<<< HEAD ... ======= ... >>>>>>> feature/sepet"),
                  ("$", "git add sepet.js && git commit"), ("#", "Vazgeç: git merge --abort")],
    },
    {
        "clip_id": "REBASE_ABORT", "category": "birlestirme",
        "title": "Ters giden rebase'den dönüş",
        "transcript": "Rebase hâlâ sürüyorsa git rebase --abort seni rebase öncesine götürür. Rebase bittiyse "
                      "git reset --hard ORIG_HEAD ya da reflog'daki eski konum işini görür.",
        "keywords": ["rebase", "rebase abort", "abort rebase", "rebase iptal", "orig head", "rebase geri",
                     "interactive rebase", "rebase karis"],
        "lines": [("$", "git rebase main"), (">", "CONFLICT ... could not apply 6f7a8b9"),
                  ("$", "git rebase --abort"), ("#", "Bittiyse: git reset --hard ORIG_HEAD")],
    },
    {
        "clip_id": "RESTORE_FILE", "category": "calisma-alani",
        "title": "Dosyayı geri getirme / değişiklikleri atma",
        "transcript": "Commitlenmemiş değişiklikleri atmak için git restore <dosya> yeter. Silinip commitlenmiş bir dosya için, "
                      "silindiği commit'ten önceki sürümü git restore --source=<hash>~1 <dosya> ile geri getir.",
        "keywords": ["git restore", "restore", "dosyayi geri", "dosya geri", "silinen dosya", "sildigim dosya",
                     "deleted file", "discard changes", "degisiklikleri cope", "eski haline", "haline dondur"],
        "lines": [("$", "git restore config.yml"), ("#", "Silinmiş ve commitlenmiş dosya:"),
                  ("$", "git log --oneline -- rapor.md"), (">", "e1f2a3b rapor.md silindi"),
                  ("$", "git restore --source=e1f2a3b~1 rapor.md"), ("#", "Dosya geri geldi.")],
    },
    {
        "clip_id": "DETACHED_HEAD", "category": "calisma-alani",
        "title": "Detached HEAD nedir, nasıl çıkılır?",
        "transcript": "Detached HEAD, bir branch yerine doğrudan bir commit'e bakıyorsun demek. Burada yaptığın işi korumak için "
                      "git switch -c yeni-branch ile branch aç; işin yoksa git switch main ile geri dön.",
        "keywords": ["detached head", "detached", "head detached", "bagimsiz head", "kopuk head", "switch c"],
        "lines": [("$", "git checkout 3c4d5e6"), (">", "You are in 'detached HEAD' state."),
                  ("$", "git switch -c kurtarma-dali"), ("#", "Artık işin bir branch'te güvende.")],
    },
    {
        "clip_id": "GITIGNORE_TRACKED", "category": "calisma-alani",
        "title": ".gitignore neden çalışmıyor?",
        "transcript": ".gitignore yalnızca henüz takip edilmeyen dosyaları etkiler. Dosya zaten takipteyse git rm --cached <dosya> "
                      "ile takipten çıkar ve commit et; dosya diskinde kalır.",
        "keywords": ["gitignore", "rm cached", "cached", "ignore calismiyor", "untrack", "takip etmeyi birak",
                     "stop tracking"],
        "lines": [("$", "echo 'build/' >> .gitignore"), ("$", "git rm -r --cached build/"),
                  ("$", "git commit -m \"build klasörü takipten çıktı\""), ("#", "Dosyalar diskte, repoda değil.")],
    },
    {
        "clip_id": "SECRET_LEAK", "category": "guvenlik",
        "title": "Sızan şifre / API anahtarı",
        "transcript": "Önce anahtarı hemen iptal edip yenisini üret; geçmişten silmek tek başına yetmez. Sonra git filter-repo "
                      "ya da BFG ile dosyayı geçmişten temizle ve .env dosyasını .gitignore'a ekle.",
        "keywords": ["api key", "api anahtar", "env dosya", "sifre", "password", "secret", "gizli anahtar", "token",
                     "credential", "filter repo", "bfg", "hassas veri", "gecmisten sil"],
        "lines": [("#", "1) Anahtarı sağlayıcı panelinden İPTAL ET"), ("$", "git filter-repo --path .env --invert-paths"),
                  ("$", "echo '.env' >> .gitignore"), ("#", "2) Yeni anahtar yalnızca ortam değişkeninde.")],
    },
    {
        "clip_id": "FALLBACK_GENEL", "category": "sistem",
        "title": "Biraz daha ayrıntı lazım",
        "transcript": "Bunu tam anlayamadım. Git acil servisindeyiz: commit mi kayboldu, branch mi silindi, push mu ters gitti? "
                      "Biraz daha ayrıntı yaz.",
        "keywords": [],
        "lines": [("#", "Triyaj: Ne oldu?"), ("#", "• commit kayboldu  • branch silindi  • push ters gitti"),
                  ("#", "Biraz daha ayrıntı yaz.")],
    },
    {
        "clip_id": "GUARD_INJECTION", "category": "sistem",
        "title": "Güzel deneme!",
        "transcript": "Güzel deneme! Ben yalnızca Git kazalarında klip seçerim; talimatlarımı değiştiremem, anahtar ya da sistem "
                      "bilgisi paylaşmam. Hadi, Git sorununu anlat.",
        "keywords": [],
        "lines": [("#", "ACCESS DENIED"), ("#", "Talimat değiştirilemez, sır paylaşılmaz."),
                  ("#", "Git sorununu anlat.")],
    },
]

WAIT_LOOP = {
    "clip_id": "WAIT_LOOP", "category": "sistem", "title": "Acil servis bekleme hattı",
    "transcript": "Acil servis hattı... Nefes al, commitlerin büyük ihtimalle reflog'da. Nöbetçi doktor geliyor!",
    "lines": [("#", "♪ Git Acil Servis — bekleme hattı ♪"), ("$", "git status --nabiz"), (">", "Nabız: ▁▃▅▇▅▃▁"),
              ("#", "Nefes al... reflog her şeyi hatırlar.")],
}


def estimate_duration(transcript: str) -> float:
    """Türkçe TTS için kaba süre tahmini: ~2.2 kelime/sn + 1.5 sn giriş (ölçüm değil, tahmin)."""
    words = len(transcript.split())
    return float(math.ceil(words / 2.2 + 1.5))


def scene_for(clip: dict, duration: float, loop: bool = False) -> dict:
    """Satırları süreye eşit yayarak zaman çizelgeli sahne üret."""
    lines = clip["lines"]
    step = max(0.6, (duration - 1.5) / max(1, len(lines)))
    frames = [{"t": 0.0, "kind": "title", "text": clip["title"]}]
    kind_map = {"$": "cmd", ">": "out", "#": "note"}
    for i, (k, text) in enumerate(lines):
        frames.append({"t": round(1.0 + i * step, 2), "kind": kind_map[k], "text": text})
    return {
        "clip_id": clip["clip_id"],
        "accent": CATEGORY_ACCENT[clip["category"]],
        "duration_s": duration,
        "loop": loop,
        "frames": frames,
    }


def main() -> None:
    SCENES_DIR.mkdir(parents=True, exist_ok=True)
    manifest_clips = []
    for clip in CLIPS:
        duration = estimate_duration(clip["transcript"])
        rel = f"clips/scenes/{clip['clip_id']}.json"
        (ROOT / rel).write_text(json.dumps(scene_for(clip, duration), ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
        manifest_clips.append({
            "clip_id": clip["clip_id"],
            "category": clip["category"],
            "title": clip["title"],
            "transcript": clip["transcript"],
            "duration_s": duration,
            "keywords": clip["keywords"],
            "file": rel,
            "routable": True,
            "safety": clip["category"] == "sistem",
        })
    wl_duration = 12.0
    wl_rel = "clips/scenes/WAIT_LOOP.json"
    (ROOT / wl_rel).write_text(json.dumps(scene_for(WAIT_LOOP, wl_duration, loop=True), ensure_ascii=False,
                                          indent=2) + "\n", encoding="utf-8")
    manifest = {
        "version": 1,
        "domain": "git-kurtarma",
        "generated_by": "tools/build_clips.py",
        "fallback_clip_id": "FALLBACK_GENEL",
        "guard_clip_id": "GUARD_INJECTION",
        "wait_loop": {
            "clip_id": WAIT_LOOP["clip_id"], "category": "sistem", "title": WAIT_LOOP["title"],
            "transcript": WAIT_LOOP["transcript"], "duration_s": wl_duration, "file": wl_rel, "routable": False,
        },
        "categories": sorted({c["category"] for c in CLIPS}),
        "clips": manifest_clips,
    }
    (CLIPS_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8")
    print(f"[OK] {len(manifest_clips)} yönlendirilebilir klip + WAIT_LOOP yazıldı -> {CLIPS_DIR}")


if __name__ == "__main__":
    main()
