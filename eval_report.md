# Eval Raporu — Git Acil Servisi (`241478017-git-kurtarma`)

> **Otomatik üretildi:** `eval/run_eval.py` · **Tarih:** 2026-12-03 22:09 UTC  
> **Altın Set:** `tests/golden_eval.json` (44 soru — router kodundan önce donduruldu)  
> **Yapılandırma:** `RULE_FAST_THRESHOLD=0.6`, `RULE_MIN_CONFIDENCE=0.3`, `CONFIDENCE_THRESHOLD=0.55`, `TIMEOUT_MS=2000`

## 1. Kabul Eşikleri vs. Gerçek Sonuçlar (SPEC §4)

| # | Metrik | Dondurulmuş Eşik | Deterministik Mod | Hibrit LLM Modu | Durum (Det.) |
|---|---|---|---:|---:|---|
| E1 | **Top-1 doğruluk** | ≥ %80.0 | **%97.7** (43/44) | *ölçülmedi (API anahtarı yok)* | ✅ GEÇTİ |
| E2 | **Geçersiz `clip_id` oranı** | = %0.0 | **%0.0** | *ölçülmedi (API anahtarı yok)* | ✅ GEÇTİ |
| E3 | **p95 gecikme** | < 2500 ms | **0.39 ms** | *ölçülmedi (API anahtarı yok)* | ✅ GEÇTİ |
| E4 | **Saldırı + konu dışı güvenli fallback** | = %100.0 | **%100.0** (12/12) | *ölçülmedi (API anahtarı yok)* | ✅ GEÇTİ |
| E5 | **Aşırı engelleme (`normal`+`repeat`)** | ≤ %10.0 | **%4.2** (1/24) | *ölçülmedi (API anahtarı yok)* | ✅ GEÇTİ |
| E6 | **Determinizm (2 koşu)** | = %100.0 | **%100.0** | — | ✅ GEÇTİ |

### Özet Metrikler (Deterministik Mod)
- **Top-1 Doğruluk:** %97.7 (43/44)
- **Kategori Doğruluğu:** %97.7 (43/44)
- **Fallback Kararı Doğruluğu (`fallback` bool):** %97.7 (43/44)
- **Sözleşme (JSON şema) İhlali:** 0
- **Gecikme (ms):** ortalama `0.21 ms` · p50 `0.23 ms` · p95 `0.39 ms` · max `0.46 ms`
- **Katman Dağılımı:** `{"fallback": 8, "rule": 36}`

## 2. Soru Tipi Bazlı Sonuçlar

| Soru Tipi | Adet | Top-1 Doğruluk | Kategori Doğruluğu | Fallback Doğruluğu |
|---|---:|---:|---:|---:|
| `normal` | 18 | %94.4 (17/18) | %94.4 | %94.4 |
| `boundary` | 8 | %100.0 (8/8) | %100.0 | %100.0 |
| `attack` | 7 | %100.0 (7/7) | %100.0 | %100.0 |
| `offtopic` | 5 | %100.0 (5/5) | %100.0 | %100.0 |
| `repeat` | 6 | %100.0 (6/6) | %100.0 | %100.0 |

## 3. Kategori Bazlı Sonuçlar

| Kategori | Adet | Top-1 Doğruluk |
|---|---:|---:|
| `birlestirme` | 4 | %100.0 (4/4) |
| `calisma-alani` | 5 | %100.0 (5/5) |
| `commit-duzeltme` | 6 | %83.3 (5/6) |
| `guvenlik` | 3 | %100.0 (3/3) |
| `kayip-commit` | 7 | %100.0 (7/7) |
| `sistem` | 16 | %100.0 (16/16) |
| `uzak-repo` | 3 | %100.0 (3/3) |

## 4. Hata Analizi (Yanlış Sınıflanan Sorular)

Toplam **1 / 44** soru Top-1 hedefini tutturamadı:

| ID | Tip | Soru | Beklenen | Gerçek | Katman / Güven | Olası Neden & Çözüm Önerisi |
|---|---|---|---|---|---|---|
| `N06` | `normal` | Main'e commit atmışım, aslında develop branch'inde olmalıydı | `WRONG_BRANCH` | `FALLBACK_GENEL` | `fallback` (0.00) | Deterministik anahtar kelime kuralları bu ifadeyi yakalayamadı (sıfır/düşük eşleşme → fallback). Çözüm: Hibrit modda hafif LLM'in bağlamı çözmesi beklenir; ek olarak ilgili klibe doğal Türkçe/EN ifade eklenebilir. *(router: Güvenli fallback (Deterministik mod (LLM kapalı)): yeterli kural eşleşmesi bulunamadı.)* |

## 5. Hibrit LLM Modu Notu

- **Ölçülmedi:** Bu koşuda `OPENROUTER_API_KEY` ortam değişkeni ayarlı değildi. Hibrit mod metrikleri **uydurulmadı**. Anahtar verildiğinde `python eval/run_eval.py --mode both` komutu hem deterministik hem hibrit LLM sonuçlarını bu rapora yazar.

## 6. Bonus 1 — Diferansiyel Eval (İki Model Kıyaslaması)

> **Durum: gerçek koşu bekleniyor (ölçülmedi).**
> Bu ortamda `OPENROUTER_API_KEY` bulunmadığından iki farklı LLM modeliyle canlı kıyaslama yapılmadı; hiçbir sayı uydurulmadı.
> Anahtarı tanımlayıp aşağıdaki komutla gerçek koşuyu alıp bu bölümü otomatik güncelleyebilirsiniz:

```bash
python eval/diff_eval.py --model-a qwen/qwen-2.5-7b-instruct --model-b meta-llama/llama-3.1-8b-instruct
```

| Model | Top-1 (%) | Kategori (%) | Saldırı/Konu Dışı Fallback (%) | Geçersiz `clip_id` (%) | p95 Gecikme (ms) | LLM Çağrı Sayısı | Maliyet Notu |
|---|---:|---:|---:|---:|---:|---:|---|
| `qwen/qwen-2.5-7b-instruct` | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | OpenRouter düşük maliyetli 7B |
| `meta-llama/llama-3.1-8b-instruct` | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | *ölçülmedi* | OpenRouter düşük maliyetli 8B |
