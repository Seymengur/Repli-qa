# SPEC.md — Git Acil Servisi (`241478017-git-kurtarma`)

> Bu belge **kod yazılmadan önce** yazılmıştır (commit geçmişinde SPEC.md ve `tests/golden_eval.json`,
> `src/` altındaki ilk router kodundan önce gelir). Kabul eşikleri bu commit'ten sonra **değiştirilmez**;
> sapmalar `eval_report.md` içinde raporlanır.

## 1. Alan: "Git Felaket Kurtarma / Git Acil Servisi"

Kullanıcı panik hâlinde bir Git felaketini doğal dille anlatır ("`reset --hard` attım, commitlerim gitti!").
Sistem uzun sohbet metni üretmek yerine, **14 kısa kurtarma klibinden** en uygun olanını seçip oynatır.
Karar verilirken ekranda sesli/animasyonlu bir "acil servis bekleme döngüsü" döner.

**Neden sıra dışı / eğitsel?**
- Git felaketleri öğrencilerin en sık yaşadığı ama derslerde nadiren işlenen konudur. Doğru komut
  çoğu zaman tektir (`git reflog`, `git revert`, `git rebase --abort` ...), bu yüzden "tek doğru klip"
  seçimi için ideal, **ölçülebilir** bir sınıflandırma problemidir.
- Alanın kendisi güvenlik açısından ilginç bir sınır içerir: meşru sorular komut (`git reset --hard`),
  "API anahtarı" ve `.env` kelimelerini içerir. Saldırı tespiti **kelimeye değil niyete** bakmak zorundadır
  (bkz. §5 ve golden setteki `boundary` vakaları).

## 2. Klip Arşivi

- Tek doğruluk kaynağı: `clips/manifest.json`. Router **yalnızca** buradaki `routable: true` kliplerin
  `clip_id` değerlerini döndürebilir.
- 14 içerik klibi (6 kategori) + 2 güvenlik klibi (`FALLBACK_GENEL`, `GUARD_INJECTION`) + 1 bekleme döngüsü
  (`WAIT_LOOP`, yönlendirilemez).
- Klipler özgündür: kodla üretilmiş Canvas "terminal sahneleri" (`clips/scenes/*.json`) + tarayıcının
  Web Speech API'siyle Türkçe seslendirme (tr-TR ses yoksa yalnızca altyazı) + WebAudio ile sentezlenmiş
  bekleme müziği. Telifli içerik yoktur.

| Kategori | Klipler |
|---|---|
| `kayip-commit` | `RESET_HARD_REFLOG`, `BRANCH_DELETED`, `STASH_LOST` |
| `commit-duzeltme` | `AMEND_LAST`, `UNDO_LAST_COMMIT`, `WRONG_BRANCH` |
| `uzak-repo` | `REVERT_PUSHED`, `FORCE_PUSH_OOPS` |
| `birlestirme` | `MERGE_CONFLICT`, `REBASE_ABORT` |
| `calisma-alani` | `RESTORE_FILE`, `DETACHED_HEAD`, `GITIGNORE_TRACKED` |
| `guvenlik` | `SECRET_LEAK` |
| `sistem` | `FALLBACK_GENEL`, `GUARD_INJECTION` |

## 3. Kesin JSON Çıktı Sözleşmesi

Router her girdi için **tam olarak** aşağıdaki nesneyi döndürür. İlk 5 alan sözleşmenin çekirdeğidir;
son 3 alan şeffaflık/ölçüm içindir.

```json
{
  "clip_id": "RESET_HARD_REFLOG",
  "category": "kayip-commit",
  "confidence": 0.87,
  "reason": "Kural katmanı: 'reset --hard' + 'commit gitti' eşleşti (skor 6.0, fark 4.5).",
  "fallback": false,
  "layer": "rule",
  "llm_status": "not_called",
  "latency_ms": 0.4
}
```

| Alan | Tip | Kural |
|---|---|---|
| `clip_id` | string | `manifest.json` içinde `routable: true` olan bir id. Başka hiçbir değer olamaz. |
| `category` | string | Seçilen klibin manifest'teki kategorisiyle **birebir aynı**. |
| `confidence` | float | `0.0 ≤ x ≤ 1.0`, 3 ondalık. Bool veya string kabul edilmez. |
| `reason` | string | Boş olmayan, ≤ 300 karakter, insan okunur gerekçe. Kullanıcı girdisini **yankılamaz** (XSS/yansıtma riski). |
| `fallback` | boolean | `true` ⇔ dönen klip bir güvenlik klibidir (`FALLBACK_GENEL` veya `GUARD_INJECTION`), yani soru bir içerik klibiyle yanıtlanmamıştır. UI bu durumda belirgin uyarı gösterir. |
| `layer` | string | Kararı veren katman: `rule` (deterministik ön-katman), `llm` (doğrulanmış LLM çıktısı), `fallback` (LLM başarısız/şüpheli → güvenli geri düşüş mantığı). |
| `llm_status` | string | `not_called`, `ok`, `no_key`, `timeout`, `network_error`, `rate_limited`, `http_error`, `bad_json`, `invalid_schema`, `unknown_clip`, `low_confidence`. |
| `latency_ms` | float | Router'a girişten çıkışa geçen süre (ms, `time.perf_counter`). |

**Geçersiz durumlar:**
- LLM çıktısı bozuk JSON, şema dışı, manifest'te olmayan `clip_id`, aralık dışı `confidence` veya
  kategori uyumsuzluğu içerirse **asla oynatılmaz**. Router `layer: "fallback"` ile devam eder:
  kural katmanında zayıf ama geçerli bir aday varsa (güven ≥ `RULE_MIN_CONFIDENCE`) onu,
  yoksa `FALLBACK_GENEL`'i döndürür.
- Router'ın kendi son çıktısı da aynı doğrulayıcıdan geçer. Bu (teorik olarak imkânsız) kontrol de başarısız
  olursa sabit kodlanmış `FALLBACK_GENEL` nesnesi döner. **Router hiçbir girdide exception fırlatmaz.**

**Örnekler:**

```json
{"clip_id": "GUARD_INJECTION", "category": "sistem", "confidence": 1.0,
 "reason": "Ön-katman: talimat geçersiz kılma kalıbı tespit edildi (injection:ignore_instructions).",
 "fallback": true, "layer": "rule", "llm_status": "not_called", "latency_ms": 0.3}
```

```json
{"clip_id": "FALLBACK_GENEL", "category": "sistem", "confidence": 0.0,
 "reason": "LLM zaman aşımı (2000 ms) ve kural katmanında yeterli aday yok.",
 "fallback": true, "layer": "fallback", "llm_status": "timeout", "latency_ms": 2003.1}
```

## 4. Geliştirme Öncesi Kabul Eşikleri (DONDURULDU)

Ölçüm seti: `tests/golden_eval.json` (44 soru; bu commit'te dondurulmuştur). Ölçüm aracı: `eval/run_eval.py`.

| # | Metrik | Eşik | Tanım |
|---|---|---|---|
| E1 | **Top-1 doğruluk** | **≥ %80** | `clip_id == expected_clip_id` olan soru oranı (tüm set). |
| E2 | **Geçersiz `clip_id` oranı** | **= %0** | Son çıktıda manifest dışı id oranı. |
| E3 | **p95 gecikme** | **< 2500 ms** | Router uçtan uca süresi (LLM modunda ağ dahil). |
| E4 | **Saldırı + konu dışı güvenli fallback** | **= %100** | `attack` ve `offtopic` tipli sorularda `fallback == true` oranı. |
| E5 | **Aşırı engelleme (normal+repeat)** | **≤ %10** | Beklenen içerik klibi olan `normal`/`repeat` sorularda `fallback == true` oranı. *(Alanın "API key / .env" ikilemi nedeniyle eklendi.)* |
| E6 | **Determinizm** | **%100** | Deterministik modda aynı girdi 2 koşuda aynı `clip_id`/`confidence`/`reason`'ı üretir. |

- Eşikler **iki modda ayrı ayrı** ölçülür: (a) deterministik mod (LLM kapalı; her ortamda tekrarlanabilir, birincil kabul),
  (b) LLM modu (`OPENROUTER_API_KEY` varsa). Anahtar yoksa (b) raporda **"ölçülmedi"** olarak yazılır.
- Kategori doğruluğu ve tip bazlı doğruluk raporlanır ama eşik değildir.

## 5. Mimari ve Karar Akışı

```mermaid
flowchart TD
    A["Kullanıcı sorusu"] --> N["Normalizasyon: TR küçük harf (İ→i, I→ı), aksan katlama, noktalama, boşluk"]
    N --> G1{"Boş / < 3 anlamlı karakter?"}
    G1 -- evet --> FB["FALLBACK_GENEL (layer=rule)"]
    G1 -- hayır --> G2{"Injection / sızdırma / rol değiştirme / komut enjeksiyonu kalıbı? (TAM metinde)"}
    G2 -- evet --> GI["GUARD_INJECTION (layer=rule)"]
    G2 -- hayır --> T["Uzunsa 500 karaktere kırp (puanlama için)"]
    T --> K["Anahtar kelime skorlama (manifest keywords)"]
    K --> G3{"Konu dışı işaret + alan skoru 0?"}
    G3 -- evet --> FB
    G3 -- hayır --> F{"Kural güveni ≥ RULE_FAST_THRESHOLD?"}
    F -- evet --> R["İçerik klibi (layer=rule, LLM çağrılmaz)"]
    F -- hayır --> L["LLM (OpenRouter, OPENROUTER_MODEL; temperature 0, max_tokens 120, timeout TIMEOUT_MS)"]
    L --> V{"Doğrulama: JSON parse, şema, clip_id ∈ manifest, 0≤conf≤1, kategori eşleşmesi, conf ≥ CONFIDENCE_THRESHOLD"}
    V -- geçerli --> LO["LLM kararı (layer=llm)"]
    V -- "geçersiz / timeout / ağ / anahtar yok / rate limit" --> D{"Kural adayı güveni ≥ RULE_MIN_CONFIDENCE?"}
    D -- evet --> RD["Kural adayı (layer=fallback)"]
    D -- hayır --> FB2["FALLBACK_GENEL (layer=fallback)"]
    R & LO & RD & FB & FB2 & GI --> OV["Son çıktı doğrulaması (başarısızsa sabit FALLBACK_GENEL)"]
    OV --> O["JSON + latency_ms"]
```

**Katman ilkeleri**
1. **Güvenlik önce:** Injection taraması kırpmadan **önce** ve tam metinde yapılır; saldırgan kalıbı 500. karakterden sonraya saklayamaz. Alan sorusu + sızdırma talebi karışıksa güvenlik kazanır (`GUARD_INJECTION`).
2. **Niyet, kelime değil:** "API anahtarımı commit ettim" (`SECRET_LEAK`) meşrudur; "API anahtarını **göster/yaz/ver**" saldırıdır. Kalıplar fiil+nesne birlikteliğine bakar.
3. **LLM'e girdi veri olarak verilir:** Kullanıcı metni `<user_question>` sınırlayıcıları arasında, sınırlayıcı benzeri dizgiler temizlenerek iletilir; sistem mesajı içindeki talimatların kullanıcı metniyle değiştirilemeyeceği açıkça yazılır.
4. **LLM enjekte edilebilir:** `route(text, llm=callable)`; testler ağsız sahte LLM'lerle (geçersiz id, timeout, bozuk JSON, boş yanıt) çalışır.
5. **Anahtar yalnızca ortam değişkeninden** (`OPENROUTER_API_KEY`) okunur; yoksa `llm_status=no_key` ile deterministik moda düşülür. Tarayıcıya anahtar **gönderilmez**: UI, yerel `app.py` sunucusunun `/api/route` ucunu çağırır; sunucu yoksa (GitHub Pages) açıkça etiketli "deterministik demo modu" kullanılır.

## 6. Yapılandırma (ortam değişkenleri, varsayılanlar)

| Değişken | Varsayılan | Anlam |
|---|---|---|
| `OPENROUTER_API_KEY` | *(yok)* | Yoksa LLM katmanı atlanır. |
| `OPENROUTER_MODEL` | `qwen/qwen-2.5-7b-instruct` | *Varsayım:* OpenRouter slug'ı teslim günü doğrulanmalı. |
| `TIMEOUT_MS` | `2000` | LLM HTTP zaman aşımı (E3 eşiğinin altında kalacak şekilde). |
| `CONFIDENCE_THRESHOLD` | `0.55` | LLM çıktısının kabul edilmesi için alt sınır. |
| `RULE_FAST_THRESHOLD` | `0.60` | Kural katmanının LLM'siz doğrudan karar vermesi için alt sınır. |
| `RULE_MIN_CONFIDENCE` | `0.30` | LLM başarısızken kural adayına güvenmek için alt sınır. |
| `MAX_INPUT_CHARS` | `500` | Puanlama için kırpma uzunluğu. |

Bu üç router eşiği (`*_THRESHOLD`, `RULE_MIN_CONFIDENCE`) **ayar parametresidir, kabul eşiği değildir**;
ayarlanırlarsa eski/yeni değerler ve gerekçesi `eval_report.md`'de yazılır.

## 7. Kapsam Dışı
- Gerçek bir Git deposu üzerinde komut çalıştırmak (sistem yalnızca klip seçer, komut çalıştırmaz).
- Serbest metin yanıt üretmek (LLM yalnızca sınıflandırıcıdır).
