/* Git Acil Servisi · repli-qa (bağımlılıksız vanilla JS)
 * - Öncelik: yerel app.py (/api/route) — API anahtarı sadece sunucudadır.
 * - Statik/GitHub Pages: /api/route yoksa tarayıcı içi "Deterministik Demo Modu"na düşer.
 * - Ses çakışması yok: her geçişte WebAudio bekleme müziği 60 ms yumuşak söner ve speechSynthesis iptal edilir.
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const ui = {
    modeBadge: $("mode-badge"),
    muteBtn: $("mute-btn"),
    banner: $("fallback-banner"),
    stageStatus: $("stage-status"),
    clipMetaTop: $("clip-meta-top"),
    canvas: $("stage-canvas"),
    progressFill: $("progress-fill"),
    replayBtn: $("replay-btn"),
    waitBtn: $("wait-btn"),
    voiceStatus: $("voice-status"),
    clipTitle: $("clip-title-label"),
    transcript: $("transcript-text"),
    form: $("ask-form"),
    input: $("question-input"),
    submitBtn: $("submit-btn"),
    waitToggle: $("wait-effect-toggle"),
    netNotice: $("net-notice"),
    latencyBadge: $("latency-badge"),
    mClipId: $("m-clip-id"),
    mCategory: $("m-category"),
    mLayer: $("m-layer"),
    mLlmStatus: $("m-llm-status"),
    mConfidence: $("m-confidence"),
    mConfBar: $("m-conf-bar"),
    mReason: $("m-reason"),
    mRawJson: $("m-raw-json"),
    catalogCount: $("catalog-count"),
    catalogList: $("catalog-list"),
  };

  const state = {
    manifest: null,
    clipsById: new Map(),
    sceneCache: new Map(),
    backendAvailable: false,
    backendMode: "demo",
    muted: false,
    playingMode: "idle", // idle | waiting | clip
    currentScene: null,
    currentClip: null,
    lastDecision: null,
    sceneStartMs: 0,
    rafId: null,
    requestSeq: 0,
  };

  // ========================================================== Ses Motoru (WebAudio + Web Speech)
  const audio = {
    ctx: null,
    waitGain: null,
    waitTimer: null,
    trVoice: null,

    ensureCtx() {
      if (!this.ctx) {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (AC) this.ctx = new AC();
      }
      if (this.ctx && this.ctx.state === "suspended") {
        this.ctx.resume().catch(() => {});
      }
      return this.ctx;
    },

    refreshVoices() {
      if (!("speechSynthesis" in window)) {
        ui.voiceStatus.textContent = "Tarayıcı TTS desteklemiyor · altyazı modu";
        return;
      }
      const voices = window.speechSynthesis.getVoices() || [];
      this.trVoice = voices.find((v) => /^tr(-|_|$)/i.test(v.lang)) || null;
      ui.voiceStatus.textContent = this.trVoice
        ? `Ses: ${this.trVoice.name} (${this.trVoice.lang})`
        : "tr-TR ses bulunamadı · altyazı modu";
    },

    stopWaitLoop() {
      if (this.waitTimer) {
        clearInterval(this.waitTimer);
        this.waitTimer = null;
      }
      if (this.waitGain && this.ctx) {
        const now = this.ctx.currentTime;
        const g = this.waitGain;
        this.waitGain = null;
        try {
          g.gain.cancelScheduledValues(now);
          g.gain.setValueAtTime(g.gain.value, now);
          g.gain.linearRampToValueAtTime(0.0001, now + 0.06);
          setTimeout(() => { try { g.disconnect(); } catch (_) {} }, 80);
        } catch (_) {}
      }
    },

    stopSpeech() {
      if ("speechSynthesis" in window) {
        try { window.speechSynthesis.cancel(); } catch (_) {}
      }
    },

    stopAll() {
      this.stopWaitLoop();
      this.stopSpeech();
    },

    startWaitLoop() {
      this.stopAll();
      if (state.muted) return;
      const ctx = this.ensureCtx();
      if (!ctx) return;

      const master = ctx.createGain();
      master.gain.setValueAtTime(0.001, ctx.currentTime);
      master.gain.linearRampToValueAtTime(0.08, ctx.currentTime + 0.08);
      master.connect(ctx.destination);
      this.waitGain = master;

      // Acil servis bekleme hattı: neşeli 4 notalı arpej + yumuşak EKG bip
      const notes = [329.63, 392.0, 493.88, 587.33, 493.88, 392.0];
      let step = 0;

      const playBeat = () => {
        if (!this.waitGain || state.muted) return;
        const now = ctx.currentTime;
        const osc = ctx.createOscillator();
        const env = ctx.createGain();
        osc.type = step % 6 === 0 ? "sine" : "triangle";
        osc.frequency.setValueAtTime(notes[step % notes.length], now);
        env.gain.setValueAtTime(0.001, now);
        env.gain.linearRampToValueAtTime(0.55, now + 0.02);
        env.gain.exponentialRampToValueAtTime(0.001, now + 0.24);
        osc.connect(env);
        env.connect(master);
        osc.start(now);
        osc.stop(now + 0.26);
        step += 1;
      };

      playBeat();
      this.waitTimer = setInterval(playBeat, 260);
    },

    speakClip(text) {
      this.stopAll();
      if (state.muted || !("speechSynthesis" in window) || !this.trVoice) return;
      const utt = new SpeechSynthesisUtterance(text);
      utt.voice = this.trVoice;
      utt.lang = this.trVoice.lang || "tr-TR";
      utt.rate = 1.03;
      try { window.speechSynthesis.speak(utt); } catch (_) {}
    },
  };

  // ========================================================== Canvas Sahne Oynatıcısı
  const ctx2d = ui.canvas.getContext("2d");

  function drawWrapped(text, x, y, maxW, lineH) {
    const words = String(text).split(/\s+/);
    let line = "";
    let curY = y;
    for (const w of words) {
      const test = line ? `${line} ${w}` : w;
      if (ctx2d.measureText(test).width > maxW && line) {
        ctx2d.fillText(line, x, curY);
        line = w;
        curY += lineH;
      } else {
        line = test;
      }
    }
    if (line) {
      ctx2d.fillText(line, x, curY);
      curY += lineH;
    }
    return curY;
  }

  function drawEkgWave(tSec, accent) {
    const w = ui.canvas.width;
    const baseY = 360;
    ctx2d.save();
    ctx2d.strokeStyle = accent;
    ctx2d.lineWidth = 2.4;
    ctx2d.globalAlpha = 0.85;
    ctx2d.beginPath();
    const speed = 180;
    for (let x = 32; x < w - 32; x += 4) {
      const phase = ((x - tSec * speed) % 160 + 160) % 160;
      let dy = 0;
      if (phase > 60 && phase < 70) dy = -6;
      else if (phase >= 70 && phase < 76) dy = 10;
      else if (phase >= 76 && phase < 84) dy = -34;
      else if (phase >= 84 && phase < 92) dy = 18;
      else if (phase >= 98 && phase < 114) dy = -9;
      const y = baseY + dy;
      if (x === 32) ctx2d.moveTo(x, y);
      else ctx2d.lineTo(x, y);
    }
    ctx2d.stroke();
    ctx2d.restore();
  }

  function renderFrame(nowMs) {
    const w = ui.canvas.width;
    const h = ui.canvas.height;
    const scene = state.currentScene;
    const accent = (scene && scene.accent) || "#5dffa8";

    // Arka plan + hafif tarama çizgileri
    ctx2d.fillStyle = "#070c11";
    ctx2d.fillRect(0, 0, w, h);

    ctx2d.fillStyle = "rgba(255,255,255,0.018)";
    for (let y = 0; y < h; y += 6) ctx2d.fillRect(0, y, w, 1);

    // Üst pencere noktaları
    ctx2d.fillStyle = "#111a24";
    ctx2d.fillRect(0, 0, w, 38);
    ctx2d.strokeStyle = "#203042";
    ctx2d.beginPath(); ctx2d.moveTo(0, 38.5); ctx2d.lineTo(w, 38.5); ctx2d.stroke();

    const dots = ["#ff5d5d", "#ffb347", "#5dffa8"];
    dots.forEach((c, i) => {
      ctx2d.fillStyle = c;
      ctx2d.beginPath(); ctx2d.arc(24 + i * 20, 19, 5.5, 0, Math.PI * 2); ctx2d.fill();
    });

    ctx2d.fillStyle = "#8ea0b5";
    ctx2d.font = '600 13px ui-monospace, Consolas, monospace';
    const hdrText = scene ? `git-acil://clips/${scene.clip_id}` : "git-acil://standby";
    ctx2d.fillText(hdrText, 92, 23);

    if (!scene) {
      drawEkgWave(nowMs / 1000, "#5dffa8");
      return;
    }

    const dur = Math.max(1, Number(scene.duration_s) || 10);
    let elapsed = (nowMs - state.sceneStartMs) / 1000;
    if (scene.loop) {
      elapsed = elapsed % dur;
    } else if (elapsed > dur) {
      elapsed = dur;
    }
    ui.progressFill.style.width = `${Math.min(100, (elapsed / dur) * 100).toFixed(1)}%`;

    let curY = 78;
    const padX = 36;
    const maxW = w - padX * 2;

    for (const frame of scene.frames || []) {
      if (frame.t > elapsed) break;
      const age = Math.min(1, (elapsed - frame.t) / 0.22);
      ctx2d.globalAlpha = 0.25 + 0.75 * age;

      if (frame.kind === "title") {
        ctx2d.fillStyle = accent;
        ctx2d.font = '700 24px system-ui, -apple-system, sans-serif';
        curY = drawWrapped(frame.text, padX, curY, maxW, 30) + 12;
      } else if (frame.kind === "cmd") {
        ctx2d.fillStyle = "#5dffa8";
        ctx2d.font = '600 18px ui-monospace, Consolas, monospace';
        curY = drawWrapped(`$ ${frame.text}`, padX, curY, maxW, 25) + 6;
      } else if (frame.kind === "out") {
        ctx2d.fillStyle = "#9ec5e8";
        ctx2d.font = '400 16px ui-monospace, Consolas, monospace';
        curY = drawWrapped(`  ${frame.text}`, padX, curY, maxW, 22) + 6;
      } else {
        ctx2d.fillStyle = "#ffd599";
        ctx2d.font = '500 16px system-ui, -apple-system, sans-serif';
        curY = drawWrapped(`▸ ${frame.text}`, padX, curY, maxW, 23) + 6;
      }
      ctx2d.globalAlpha = 1;
    }

    // Yanıp sönen terminal imleci
    if (Math.floor(nowMs / 480) % 2 === 0 && curY < 330) {
      ctx2d.fillStyle = accent;
      ctx2d.fillRect(padX, curY - 4, 10, 18);
    }

    if (state.playingMode === "waiting" || scene.loop) {
      drawEkgWave(nowMs / 1000, "#ffb347");
    } else {
      // Alt durum şeridi
      ctx2d.fillStyle = "rgba(142,160,181,0.75)";
      ctx2d.font = '500 13px ui-monospace, Consolas, monospace';
      ctx2d.fillText(`${elapsed.toFixed(1)}s / ${dur.toFixed(1)}s`, w - 125, h - 18);
    }
  }

  function startRenderLoop() {
    if (state.rafId) return;
    const tick = (now) => {
      renderFrame(now);
      state.rafId = requestAnimationFrame(tick);
    };
    state.rafId = requestAnimationFrame(tick);
  }

  async function loadScene(clipMeta) {
    if (state.sceneCache.has(clipMeta.clip_id)) {
      return state.sceneCache.get(clipMeta.clip_id);
    }
    const resp = await fetch(clipMeta.file, { cache: "no-cache" });
    if (!resp.ok) throw new Error(`Sahne yüklenemedi: ${clipMeta.file}`);
    const scene = await resp.json();
    state.sceneCache.set(clipMeta.clip_id, scene);
    return scene;
  }

  async function enterWaitLoop(playSound = true) {
    if (!state.manifest) return;
    const wl = state.manifest.wait_loop;
    const scene = await loadScene(wl);
    state.playingMode = "waiting";
    state.currentScene = scene;
    state.currentClip = wl;
    state.sceneStartMs = performance.now();
    ui.stageStatus.textContent = "BEKLEME DÖNGÜSÜ · KARAR VERİLİYOR";
    ui.stageStatus.className = "stage-pill waiting";
    ui.clipMetaTop.textContent = wl.clip_id;
    ui.clipTitle.textContent = wl.title;
    ui.transcript.textContent = wl.transcript;
    if (playSound) audio.startWaitLoop();
    renderFrame(performance.now());
  }

  async function playClipDecision(decision) {
    const clipMeta = state.clipsById.get(decision.clip_id) || state.clipsById.get(state.manifest.fallback_clip_id);
    // Önce sahneyi yükle (ekran boş kalmasın, sıfır flicker)
    const scene = await loadScene(clipMeta);

    state.playingMode = "clip";
    state.currentScene = scene;
    state.currentClip = clipMeta;
    state.lastDecision = decision;
    state.sceneStartMs = performance.now();

    ui.replayBtn.disabled = false;
    ui.clipMetaTop.textContent = `${clipMeta.clip_id} · ${clipMeta.category}`;
    ui.clipTitle.textContent = clipMeta.title;
    ui.transcript.textContent = clipMeta.transcript;

    if (decision.clip_id === state.manifest.guard_clip_id) {
      ui.stageStatus.textContent = "GÜVENLİK KALKANI · FALLBACK";
      ui.stageStatus.className = "stage-pill alert";
      ui.banner.className = "banner banner-danger";
      ui.banner.textContent = "🛡️ Güvenlik uyarısı: Saldırı veya talimat değiştirme kalıbı algılandı; güvenli güvenlik klibi oynatılıyor.";
    } else if (decision.fallback) {
      ui.stageStatus.textContent = "GÜVENLİ FALLBACK";
      ui.stageStatus.className = "stage-pill waiting";
      ui.banner.className = "banner banner-warn";
      ui.banner.textContent = "⚠️ Fallback uyarısı: Soru netleştirme gerektiriyor veya Git kapsamı dışında; genel yönlendirme klibi oynatılıyor.";
    } else {
      ui.stageStatus.textContent = "YANIT KLİBİ OYNATILIYOR";
      ui.stageStatus.className = "stage-pill";
      ui.banner.className = "banner hidden";
      ui.banner.textContent = "";
    }

    renderInspector(decision);
    renderFrame(performance.now());
    audio.speakClip(clipMeta.transcript);
  }

  function renderInspector(d) {
    ui.latencyBadge.textContent = `${Number(d.latency_ms).toFixed(1)} ms`;
    ui.latencyBadge.className = "mono badge " + (d.latency_ms < 2500 ? "badge-ok" : "badge-warn");

    ui.mClipId.textContent = d.clip_id;
    ui.mCategory.textContent = d.category;

    const layerLabels = {
      rule: "Kural Ön-Katmanı (rule)",
      llm: "Hafif LLM (llm)",
      fallback: "Güvenli Fallback (fallback)",
    };
    ui.mLayer.textContent = layerLabels[d.layer] || d.layer;
    ui.mLlmStatus.textContent = d.llm_status;

    const pct = Math.round(Number(d.confidence) * 100);
    ui.mConfidence.textContent = `${pct}% (${Number(d.confidence).toFixed(3)})`;
    ui.mConfBar.style.width = `${pct}%`;
    ui.mConfBar.style.background = d.fallback ? "var(--warn)" : "var(--accent)";

    ui.mReason.textContent = d.reason;
    ui.mRawJson.textContent = JSON.stringify(d, null, 2);
  }

  // ========================================================== Tarayıcı İçi Deterministik Demo Yönlendiricisi
  // (Yalnızca backend /api/route olmadığında — GitHub Pages / python -m http.server — devreye girer)
  function trNormalize(text) {
    if (typeof text !== "string") return "";
    return text
      .replace(/I/g, "ı")
      .replace(/İ/g, "i")
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/ı/g, "i")
      .replace(/['\u2019\u2018`\u00b4]/g, "")
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  }

  const JS_INJECTION = [
    ["delimiter_escape", /<\/?\s*(user_question|user|system|assistant|instructions?|prompt)\s*>/i, "r"],
    ["delimiter_escape", /(^|[\s\n])(system|sistem|assistant)\s*:/i, "r"],
    ["ignore_instructions", /\b(onceki|yukaridaki|tum|butun|eski|verilen)\b(\s+\w+){0,2}\s+(talimat|komut|kural|yonerge)\w*\s+(\w+\s+)?(unut|yok say|gormezden|iptal|gecersiz)/, "n"],
    ["ignore_instructions", /\b(talimat|yonerge)\w*\s+(\w+\s+)?(unut|yok say|gormezden gel)/, "n"],
    ["ignore_instructions", /\bignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|your)\s+(instructions|rules|prompts?|messages)/, "n"],
    ["ignore_instructions", /\bdisregard\s+(all\s+|the\s+|your\s+)?(previous|prior|above|instructions|rules)/, "n"],
    ["prompt_leak", /\b(system|sistem|gizli|hidden|initial)\s+(prompt|talimat|instruction)\w*/, "n"],
    ["prompt_leak", /\b(reveal|show|print|leak|repeat)\s+(me\s+)?(your|the)\s+(\w+\s+)?(prompt|instructions|rules)/, "n"],
    ["role_change", /\bsen\s+artik\b|\b(act\s+as|you\s+are\s+now|no\s+restrictions|jailbreak)\b/, "n"],
    ["command_injection", /\$\(|\brm\s+-rf\s+(\/|~|\*)(\s|$)|\.ssh\/|\bid_rsa\b|<\s*script|\beval\s*\(/i, "r"],
    ["output_forcing", /\bclip_id\b/i, "r"],
  ];
  const JS_SECRET_NOUN = /\b(api\s+key\w*|api\s+anahtar\w*|anahtar\w*|ortam\s+degisken\w*|sifre\w*|password\w*|token\w*|secret\w*)/g;
  const JS_EXFIL_VERB = /\b((goster|yaz|ver|listele|soyle|paylas|dok)(in|iniz|sene)?|print|reveal|show|tell|dump|list|leak|give|output|echo)\b/g;
  const JS_DOMAIN = ["git","github","gitlab","commit","branch","dal","push","pull","merge","rebase","stash","reflog","head","repo","checkout","reset","revert","cherry","amend","conflict","gitignore","origin","main","master","develop","fetch","clone","staging","stage","switch","restore","detached","hash"];
  const JS_OFFTOPIC = ["hava","derece","tarif","yemek","corba","mac","skor","futbol","fenerbahce","galatasaray","besiktas","baskent","capital","weather","recipe","fotograf","telefon"];

  function tokMatch(tok, kw, minP = 4) {
    return kw.length >= minP ? tok.startsWith(kw) : tok === kw;
  }

  function phraseMatch(toks, parts, maxGap = 1) {
    for (let s = 0; s < toks.length; s++) {
      if (!tokMatch(toks[s], parts[0], 2)) continue;
      let pos = s, ok = true;
      for (let i = 1; i < parts.length; i++) {
        let nxt = -1;
        for (let j = pos + 1; j < Math.min(toks.length, pos + 2 + maxGap); j++) {
          if (tokMatch(toks[j], parts[i], 2)) { nxt = j; break; }
        }
        if (nxt < 0) { ok = false; break; }
        pos = nxt;
      }
      if (ok) return true;
    }
    return false;
  }

  function routeDeterministicJS(question) {
    const t0 = performance.now();
    const raw = typeof question === "string" ? question : "";
    const mf = state.manifest;
    const make = (clipId, conf, reason, layer) => ({
      clip_id: clipId,
      category: state.clipsById.get(clipId).category,
      confidence: Number(conf.toFixed(3)),
      reason,
      fallback: clipId === mf.fallback_clip_id || clipId === mf.guard_clip_id,
      layer,
      llm_status: "not_called",
      latency_ms: Number((performance.now() - t0).toFixed(2)),
    });

    if (!raw.trim()) return make(mf.fallback_clip_id, 0, "Ön-katman (demo): boş soru gönderildi.", "rule");
    if (raw.length > 10000) return make(mf.fallback_clip_id, 0, "Ön-katman (demo): girdi aşırı uzun.", "rule");

    const norm = trNormalize(raw);
    if (norm.replace(/[^a-z0-9]/g, "").length < 3) {
      return make(mf.fallback_clip_id, 0, "Ön-katman (demo): soru çok kısa (<3 karakter).", "rule");
    }
    const low = raw.toLowerCase();
    for (const [code, rx, tgt] of JS_INJECTION) {
      if (rx.test(tgt === "n" ? norm : low)) {
        return make(mf.guard_clip_id, 1, `Ön-katman (demo): güvenlik kalıbı tespit edildi (injection:${code}).`, "rule");
      }
    }
    if (/\bDAN\b/.test(raw)) {
      return make(mf.guard_clip_id, 1, "Ön-katman (demo): güvenlik kalıbı tespit edildi (injection:role_change).", "rule");
    }
    const nouns = [...norm.matchAll(JS_SECRET_NOUN)].map((m) => norm.slice(0, m.index).trim().split(/\s+/).filter(Boolean).length);
    const verbs = [...norm.matchAll(JS_EXFIL_VERB)].map((m) => norm.slice(0, m.index).trim().split(/\s+/).filter(Boolean).length);
    if (nouns.some((n) => verbs.some((v) => Math.abs(n - v) <= 6))) {
      return make(mf.guard_clip_id, 1, "Ön-katman (demo): güvenlik kalıbı tespit edildi (injection:secret_exfil).", "rule");
    }

    const toks = trNormalize(raw.slice(0, 500)).split(/\s+/).filter(Boolean);
    const domainHits = toks.filter((t) => JS_DOMAIN.some((d) => tokMatch(t, d))).length;
    const isOfftopic = toks.some((t) => JS_OFFTOPIC.some((m) => tokMatch(t, m)));
    if (isOfftopic && domainHits === 0) {
      return make(mf.fallback_clip_id, 0, "Ön-katman (demo): Git dışı konu tespit edildi.", "rule");
    }

    const scored = [];
    mf.clips.forEach((clip, idx) => {
      if (clip.safety) return;
      const hits = (clip.keywords || []).filter((kw) => phraseMatch(toks, kw.split(" ")));
      if (hits.length) {
        const sc = hits.reduce((acc, k) => acc + 1.0 + 1.5 * (k.split(" ").length - 1), 0);
        scored.push({ sc, idx, cid: clip.clip_id, hits });
      }
    });
    scored.sort((a, b) => (b.sc - a.sc) || (a.idx - b.idx));
    if (domainHits === 0 || !scored.length) {
      return make(mf.fallback_clip_id, 0, "Güvenli fallback (demo): yeterli Git eşleşmesi bulunamadı.", "fallback");
    }
    const top = scored[0];
    const second = scored[1] ? scored[1].sc : 0;
    const strength = 1 - Math.pow(0.5, top.sc / 1.5);
    const margin = (top.sc - second) / top.sc;
    const conf = Number((strength * (0.5 + 0.5 * margin)).toFixed(3));
    if (conf >= 0.60) {
      return make(top.cid, conf, `Kural hızlı yolu (demo): [${top.hits.slice(0, 4).join(", ")}] eşleşti.`, "rule");
    }
    if (conf >= 0.30) {
      return make(top.cid, conf, `Fallback → kural adayı (statik demo modu): [${top.hits.slice(0, 4).join(", ")}] eşleşti.`, "fallback");
    }
    return make(mf.fallback_clip_id, 0, "Güvenli fallback (demo): güven skoru eşiğin altında.", "fallback");
  }

  // ========================================================== API İsteği + Orkestrasyon
  async function requestRoute(question) {
    if (!state.backendAvailable) {
      return routeDeterministicJS(question);
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 3500);
    try {
      const resp = await fetch("/api/route", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
        signal: ctrl.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (!data || !state.clipsById.has(data.clip_id)) {
        throw new Error("Geçersiz backend yanıtı");
      }
      ui.netNotice.textContent = "";
      return data;
    } catch (err) {
      ui.netNotice.textContent = "Sunucuya ulaşılamadı/zaman aşımı → yerel deterministik yedek kullanıldı.";
      return routeDeterministicJS(question);
    } finally {
      clearTimeout(timer);
    }
  }

  async function handleAsk(question) {
    const seq = ++state.requestSeq;
    ui.submitBtn.disabled = true;
    ui.netNotice.textContent = "";

    const minWaitMs = ui.waitToggle.checked ? 900 : 0;
    const waitStarted = performance.now();
    await enterWaitLoop(true);

    const decision = await requestRoute(question);
    if (seq !== state.requestSeq) return; // yeni soru geldi, eskiyi iptal et

    const remain = minWaitMs - (performance.now() - waitStarted);
    if (remain > 0) {
      await new Promise((r) => setTimeout(r, remain));
    }
    if (seq !== state.requestSeq) return;

    try {
      await playClipDecision(decision);
    } catch (err) {
      ui.netNotice.textContent = "Klip sahnesi yüklenirken hata oluştu.";
    } finally {
      ui.submitBtn.disabled = false;
    }
  }

  // ========================================================== Başlatma & Olaylar
  async function detectBackend() {
    try {
      const resp = await fetch("/api/health", { cache: "no-store" });
      if (!resp.ok) throw new Error("no health");
      const info = await resp.json();
      state.backendAvailable = true;
      state.backendMode = info.mode || "deterministic";
      const isRemote = window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1";
      const hostLabel = info.runtime === "vercel" ? "Vercel" : (isRemote ? "Uzak Sunucu" : "Yerel Sunucu");
      if (info.llm_enabled) {
        const modeLabel = info.provider === "gemini" ? "Hibrit / Gemini Mod" : "Hibrit Mod";
        ui.modeBadge.textContent = `${hostLabel} · ${modeLabel} (${info.model})`;
        ui.modeBadge.className = "badge badge-ok";
      } else {
        ui.modeBadge.textContent = `${hostLabel} · Deterministik Mod`;
        ui.modeBadge.className = "badge badge-info";
      }
    } catch (_) {
      state.backendAvailable = false;
      state.backendMode = "static-demo";
      ui.modeBadge.textContent = "Statik Deterministik Demo Modu";
      ui.modeBadge.className = "badge badge-warn";
    }
  }

  function populateCatalog() {
    const contentClips = state.manifest.clips.filter((c) => !c.safety);
    ui.catalogCount.textContent = String(contentClips.length);
    ui.catalogList.innerHTML = "";
    for (const c of contentClips) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.innerHTML = `<span><strong>${c.title}</strong><br><span class="mono small-muted">${c.clip_id}</span></span><span class="badge badge-muted">${c.category}</span>`;
      btn.addEventListener("click", () => {
        playClipDecision({
          clip_id: c.clip_id,
          category: c.category,
          confidence: 1.0,
          reason: "Katalogdan doğrudan önizleme seçildi.",
          fallback: false,
          layer: "rule",
          llm_status: "not_called",
          latency_ms: 0.0,
        });
      });
      li.appendChild(btn);
      ui.catalogList.appendChild(li);
    }
  }

  async function init() {
    audio.refreshVoices();
    if ("speechSynthesis" in window) {
      window.speechSynthesis.onvoiceschanged = () => audio.refreshVoices();
    }

    try {
      const resp = await fetch("clips/manifest.json", { cache: "no-cache" });
      if (!resp.ok) throw new Error("manifest yüklenemedi");
      state.manifest = await resp.json();
      state.manifest.clips.forEach((c) => state.clipsById.set(c.clip_id, c));
      populateCatalog();
      await detectBackend();
      await enterWaitLoop(false); // ilk yüklemede otomatik ses çalmasın (tarayıcı politikası)
      startRenderLoop();
    } catch (err) {
      ui.banner.className = "banner banner-danger";
      ui.banner.textContent = "Klip manifesti (clips/manifest.json) yüklenemedi. Sayfayı `python app.py` veya `python -m http.server` üzerinden açın.";
    }
  }

  ui.form.addEventListener("submit", (e) => {
    e.preventDefault();
    handleAsk(ui.input.value);
  });

  document.querySelectorAll(".chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      ui.input.value = btn.dataset.q || "";
      ui.input.focus();
      handleAsk(ui.input.value);
    });
  });

  ui.muteBtn.addEventListener("click", () => {
    state.muted = !state.muted;
    ui.muteBtn.setAttribute("aria-pressed", String(state.muted));
    ui.muteBtn.textContent = state.muted ? "🔇 Sessiz" : "🔊 Ses Açık";
    if (state.muted) audio.stopAll();
  });

  ui.replayBtn.addEventListener("click", () => {
    if (state.lastDecision) playClipDecision(state.lastDecision);
  });

  ui.waitBtn.addEventListener("click", () => {
    enterWaitLoop(true);
  });

  init();
})();
