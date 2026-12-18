// Demo mode: when the page is opened in a normal browser (no pywebview), install an in-memory
// fake backend with sample data so the UI can be previewed. The desktop app never uses this.
// Translation here is a simple machine translation (demo only); in the app it is adapted by the configured AI.
(function () {
  setTimeout(() => {
    if (window.pywebview) return;
    const texts = [
      "Televisão, agora tem esse pequeno trailer mostrando basicamente o que saiu nessa nova atualização. Olha lá, algumas pessoas se divertindo dentro do novo Clube Brookhaven.",
      "Bom, agora tá na hora de vermos a nova atualização do Clube Brookhaven, e galera, vocês já deixaram o like e se inscreveram aqui no canal?",
      "Tá esperando o quê? Deixa o like e se inscreve! Ali atrás tem um globo, algumas estrelas, isso aqui é novo né.",
      "Não sei se vocês lembram, ali na frente ficava escrito só Clube Brookhaven, era bem simples e sem graça.",
      "E é por isso galera que eu chamei os inscritos daqui do canal, todo mundo veio pra festa comigo!",
      "Olha só uma placa aqui falando oi pessoal, que legal! Mano do céu, olha o tanto de gente, tem até um sapo.",
      "Bora entrar aqui dentro pra ver como ficou a pista de dança, porque tá insano demais.",
      "Caraca véi, as luzes mudam de cor quando a gente pula, isso aqui ficou muito top.",
      "E aí, o que vocês acharam dessa atualização? Comenta aqui embaixo que eu leio todos os comentários.",
      "Então é isso galera, um beijo pra quem é de beijo, um abraço pra quem é de abraço, e até o próximo vídeo!",
    ];
    let t = 0;
    const segments = texts.map((text, i) => {
      const dur = +(text.length / 15).toFixed(2), s = { id: i + 1, start: +t.toFixed(2), end: +(t + dur).toFixed(2), text };
      t += dur + 0.4 + (i % 3) * 0.3;
      return s;
    });
    const slotsOf = (segs) => Object.fromEntries(segs.map((s, i) => {
      if (s.start == null) { const ideal = Math.max(0.5, s.text.length / 14); return [s.id, { ideal: +ideal.toFixed(2), max: +(ideal * 1.15).toFixed(2), estimated: true }]; }
      const nxt = segs[i + 1] && segs[i + 1].start != null ? segs[i + 1].start : s.end + 1.5, ideal = Math.max(0.3, s.end - s.start);
      return [s.id, { ideal: +ideal.toFixed(2), max: +Math.max(ideal, nxt - s.start - 0.1).toFixed(2) }];
    }));
    const adapted = {
      1: "TV time! Here's a quick trailer showing basically everything that dropped in this update. Look, people are already having a blast inside the brand new Brookhaven Club.",
      2: "Alright, time to check out the new Brookhaven Club update, and guys, did you already smash that like button and subscribe to the channel?",
      3: "What are you waiting for? Hit like and subscribe right now! There's a globe back there, some stars, this is totally new, right?",
    };
    const db = {
      settings: { leads_per_day: 10, part_size: 12, portfolio_files: [], gmail_address: "", sender_name: "", whisper_model: "large-v3", whisper_device: "auto",
        translate_engine: "auto", gemini_model: "gemini-3.8-flash", ollama_model: "qwen2.5:7b", auto_translate: true,
        leads_min_subscribers: 50000, leads_query_terms: ["roblox", "minecraft"], leads_exclude_words: ["react", "cortes"],
        email_template_subject: "Dublagem do seu canal para outros idiomas", email_template_body: "Olá, {canal}!\n\n...", last_leads_run: "2099-01-01" },
      creators: [{ id: 1, name: "Youtuber Exemplo (demo)", channel_url: "https://www.youtube.com/@exemplo", languages: ["en", "es"], cps: {},
        glossary: "Clube Brookies => Clube Brookhaven\nMinicraft => Minecraft\nBrookhaven = mapa do Roblox, não traduzir\nmano do céu = bordão de surpresa, adaptar", style_notes: "Animado, público jovem" },
        { id: 2, name: "Gamer Turbo (demo)", channel_url: "https://www.youtube.com/@exemplo2", languages: ["en", "ja"], cps: {}, glossary: "", style_notes: "" }],
      jobs: [{ id: 1, title: "NOVA ATUALIZAÇÃO DE FESTA no BROOKHAVEN (demo)", creator_id: 1, status: "em revisão", video_path: "demo.mp4", source_url: "",
        segments, parts_done: { "en:1": true }, translations: { en: { ...adapted }, es: {} },
        tr_src: { en: Object.fromEntries(Object.keys(adapted).map((k) => [k, texts[k - 1]])) }, updated_at: "2026-12-03T10:00:00", done_at: "" },
        // finished last month: every paragraph checked in both languages
        { id: 2, title: "CONSTRUÍ UMA CASA SECRETA no MINECRAFT (demo)", creator_id: 1, status: "em revisão", video_path: "demo.mp4", source_url: "",
          segments: JSON.parse(JSON.stringify(segments)), translations: { en: {}, es: {} }, tr_src: {},
          parts_done: Object.fromEntries(["en", "es"].flatMap((l) => segments.map((s) => [`${l}:${s.id}`, true]))),
          updated_at: "2026-11-21T18:30:00", done_at: "2026-11-21T18:30:00" },
        // nothing done yet
        { id: 3, title: "PASSEI 24 HORAS NO ROBLOX (demo)", creator_id: 2, status: "em revisão", video_path: "demo.mp4", source_url: "",
          segments: JSON.parse(JSON.stringify(segments)), translations: { en: {}, ja: {} }, tr_src: {}, parts_done: {},
          updated_at: "2026-12-01T09:15:00", done_at: "" }],
      leads: [{ id: 1, title: "Canal Exemplo Gamer", url: "https://www.youtube.com/@exemplo", subscribers: 1250000, category: "gaming", score: 85,
        reason: "gaming, 8/10 vídeos recentes de jogos, só áudio em português", email: "contato@exemplo.com", found_on: "2026-12-02", status: "novo",
        email_draft_subject: "Dublagem do seu canal para outros idiomas", email_draft_body: "Olá, Canal Exemplo Gamer!\n\n..." }],
    };
    const job = (id) => db.jobs.find((j) => j.id === id);
    // same rule as app/db.py progress(): vermelho nothing done, amarelo partly, verde everything in every language
    const progressOf = (j) => {
      const done = Object.fromEntries(Object.keys(j.translations).map((l) => [l, j.segments.filter((s) => j.parts_done[`${l}:${s.id}`]).length]));
      const count = Object.values(done).reduce((a, b) => a + b, 0), total = j.segments.length * Object.keys(done).length;
      return { done, light: count === 0 ? "vermelho" : count === total ? "verde" : "amarelo" };
    };
    const touch = (j) => {
      j.updated_at = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 19);
      const { light } = progressOf(j);
      if (light === "verde" && !j.done_at) j.done_at = j.updated_at; else if (light !== "verde") j.done_at = "";
    };
    const clone = (x) => JSON.parse(JSON.stringify(x));
    const copy = async (text) => { try { await navigator.clipboard.writeText(text); } catch (e) { console.log(text); } };
    let taskN = 0;
    const demoUser = (provider) => ({ id: "demo", name: "Gustavo", email: "gustavo@exemplo.com", avatar: "", provider: provider || "E-mail" });
    const task = (work) => { const id = "demo" + ++taskN; setTimeout(async () => {
      try { window.onTask(id, "done", await work((m) => window.onTask(id, "progress", m))); } catch (e) { window.onTask(id, "error", e.message || String(e)); }
    }, 60); return id; };
    const gtx = async (text, lang) => {
      try {
        const r = await fetch(`https://translate.googleapis.com/translate_a/single?client=gtx&sl=pt&tl=${lang}&dt=t&q=${encodeURIComponent(text)}`);
        return (await r.json())[0].map((p) => p[0]).join("").trim();
      } catch (e) { return `[${lang}] ${text}`; }
    };
    const restructure = (old, texts) => {
      let next = Math.max(0, ...old.map((s) => s.id)) + 1, p = 0;
      const out = texts.map((text) => {
        if (p < old.length && old[p].text === text) return { ...old[p++] };
        if (p + 1 < old.length && old[p + 1].text === text) { p++; return { ...old[p++] }; }
        if (p < old.length && texts.indexOf(old[p].text) === -1) { const o = old[p++]; return { ...o, text }; }
        const prev = old[p - 1]; const st = prev ? prev.end : 0;
        return { id: next++, start: prev && prev.start != null ? st : null, end: prev && prev.start != null ? +(st + text.length / 14).toFixed(2) : null, text };
      });
      return out;
    };
    window.pywebview = { api: {
      get_settings: async () => ({ settings: db.settings, secrets: { youtube_api_key: false, gmail_app_password: false, gemini_api_key: false },
        languages: { en: "Inglês", es: "Espanhol", fr: "Francês", de: "Alemão", it: "Italiano", ja: "Japonês" },
        default_cps: { en: 15, es: 15.5, fr: 15, de: 14.5, it: 15, ja: 7.5 }, engine: "ChatGPT (adaptada) — demo", data_dir: "(demo)", version: "demo" }),
      save_settings: async (s) => { Object.assign(db.settings, s); return window.pywebview.api.get_settings(); },
      // the demo account is always Gustavo (gustavo@exemplo.com), whatever was typed at login
      auth_status: async () => { const p = sessionStorage.getItem("demoUser"); return { configured: true, user: p ? demoUser(JSON.parse(p).provider) : null }; },
      login: async (provider) => task(async () => { await new Promise((r) => setTimeout(r, 1500)); const u = demoUser(provider === "google" ? "Google" : "Discord"); sessionStorage.setItem("demoUser", JSON.stringify(u)); return u; }),
      login_email: async (email) => task(() => new Promise(() => {})),
      login_email_code: async () => { const u = demoUser("E-mail"); sessionStorage.setItem("demoUser", JSON.stringify(u)); return u; },
      login_cancel: async () => true,
      logout: async () => { sessionStorage.removeItem("demoUser"); return { configured: true, user: null }; },
      // open the preview with ?update to see the update pop-up
      check_update: async () => (location.search.includes("update")
        ? { current: "1.0.1", latest: "1.0.2", available: true, notes: "Correções na tradução e pop-up de atualização." }
        : { current: "demo", latest: "demo", available: false }),
      install_update: async () => task(async (progress) => {
        for (let p = 0; p <= 100; p += 10) { progress(`Baixando a versão v1.0.2… ${p}%`); await new Promise((r) => setTimeout(r, 180)); }
        progress("Instalando…"); await new Promise((r) => setTimeout(r, 400)); return { version: "1.0.2" };
      }),
      restart: async () => { location.reload(); return true; },
      diagnostics: async (pageLog) => ["Dubstudio — diagnóstico (demo)", "Versão demo", "", "Erros do app:", "  (nenhum)", "",
        `Erros da tela (${(pageLog || []).length}):`, ...(pageLog || []).map((l) => "  " + l)].join("\n"),
      test_translation: async () => ({ engine: "ChatGPT (adaptada) — demo", sample: await gtx("E aí galera, bora que hoje o vídeo tá insano!", "en") }),
      list_jobs: async () => db.jobs.map((j) => ({ id: j.id, title: j.title, creator_id: j.creator_id, creator: (db.creators.find((c) => c.id === j.creator_id) || {}).name, status: j.status, phrases: j.segments.length,
        updated_at: j.updated_at, done_at: j.done_at || "", ...progressOf(j),
        languages: Object.fromEntries(Object.entries(j.translations).map(([l, tr]) => [l, Object.values(tr).filter((x) => x.trim()).length])) }))
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at)),
      list_creators: async () => clone(db.creators),
      save_creator: async (c) => { if (c.id) Object.assign(db.creators.find((x) => x.id === c.id), c); else db.creators.push({ ...c, id: db.creators.length + 1, cps: {} }); return c.id || db.creators.length; },
      delete_creator: async () => true,
      set_cps: async (cid, lang, v) => { db.creators.find((c) => c.id === cid).cps[lang] = v; return true; },
      get_job: async (id) => ({ ...clone(job(id)), slots: slotsOf(job(id).segments), engine: "ChatGPT (adaptada) — demo" }),
      create_job: async (cid, title, src, script, langs) => {
        const paras = (script || "").split(/\n+/).map((x) => x.trim()).filter(Boolean);
        if (!paras.length) { alert("Demo: aqui não dá para baixar/transcrever vídeo. Cole um roteiro para testar a tradução."); throw new Error("Demo: cole um roteiro."); }
        const id = db.jobs.length + 1;
        db.jobs.push({ id, title: title || "Roteiro (demo)", creator_id: cid, status: "em revisão", video_path: "", source_url: "",
          segments: paras.map((text, i) => ({ id: i + 1, start: null, end: null, text })), parts_done: {},
          translations: Object.fromEntries(langs.map((l) => [l, {}])), tr_src: {}, updated_at: new Date().toISOString().slice(0, 19) });
        return id;
      },
      process_job: async (id) => task(async () => ({ paragraphs: job(id).segments.length, glossary_fixes: 0, warning: "" })),
      redo_job: async (id) => task(async () => ({ paragraphs: job(id).segments.length, glossary_fixes: 0, warning: "" })),
      stop_job: async (id, kind) => { job(id).status = kind; return true; },
      prioritize_job: async () => true,
      queue_info: async () => ({ queue: [], active: [] }),
      attach_source: async () => { throw new Error("Demo: adicionar vídeo só no app instalado."); },
      read_script_file: async () => "",
      delete_job: async (id) => { db.jobs = db.jobs.filter((j) => j.id !== id); return true; },
      save_script: async (id, texts) => {
        const j = job(id); j.segments = restructure(j.segments, texts.map((x) => x.trim()).filter(Boolean));
        const alive = new Set(j.segments.map((s) => String(s.id)));
        for (const m of [...Object.values(j.translations), ...Object.values(j.tr_src)]) for (const k of Object.keys(m)) if (!alive.has(k)) delete m[k];
        touch(j);
        return clone({ segments: j.segments, slots: slotsOf(j.segments), translations: j.translations, tr_src: j.tr_src, parts_done: j.parts_done });
      },
      apply_glossary: async () => 0,
      set_part_done: async (id, k, v) => { job(id).parts_done[k] = v; touch(job(id)); return clone(job(id).parts_done); },
      set_status: async (id, s) => { job(id).status = s; return true; },
      save_translations: async (id, lang, texts) => {
        const j = job(id); j.translations[lang] = { ...(j.translations[lang] || {}), ...texts };
        const src = (j.tr_src[lang] ||= {}); for (const k of Object.keys(texts)) { const s = j.segments.find((x) => x.id === +k); if (s) src[k] = s.text; }
        return true;
      },
      remove_language: async (id, lang) => { delete job(id).translations[lang]; delete job(id).tr_src[lang]; touch(job(id)); return true; },
      translate: async (id, lang, ids, force) => task(async (progress) => {
        const j = job(id), tr = (j.translations[lang] ||= {}), src = (j.tr_src[lang] ||= {});
        const pick = j.segments.filter((s) => ids ? ids.includes(s.id) : force || !(tr[s.id] || "").trim() || src[s.id] !== s.text);
        let n = 0;
        for (const s of pick) {
          progress(`Traduzindo ${++n}/${pick.length}…`);
          const used = s.text, out = await gtx(used, lang);
          if (!j.translations[lang]) break;
          tr[s.id] = out; src[s.id] = used;
          window.onEvent("translated", id, lang, { [s.id]: out }, { [s.id]: used });
        }
        return { count: pick.length };
      }),
      copy_text: async (t) => { await copy(t); return true; },
      clip_audio: async () => { throw new Error("Demo: o áudio original toca só no app instalado."); },
      export: async () => { throw new Error("Demo: os arquivos são gerados só no app instalado."); },
      open_path: async () => true, open_url: async (u) => { window.open(u); return true; },
      pick_files: async (kind, multiple) => (kind === "audio" ? (multiple ? ["ElevenLabs_1.mp3", "ElevenLabs_2.mp3", "ElevenLabs_3.mp3"] : ["ElevenLabs_voz.mp3"]) : []),
      attach_voices: async (id, lang, paths, sid) => {
        const j = job(id), d = ((j.dubs ||= {})[lang] ||= {});
        const targets = sid != null && paths.length === 1 ? [String(sid)] : j.segments.map((s) => String(s.id)).filter((k) => !d[k]);
        targets.slice(0, paths.length).forEach((k, i) => {
          const s = j.segments.find((x) => String(x.id) === k), room = s.end != null ? s.end - s.start : 3;
          d[k] = { file: k + ".mp3", name: paths[i], seconds: +(room * (0.8 + 0.25 * ((+k * 7) % 5) / 2)).toFixed(2), text: (j.translations[lang] || {})[k] || "" };
        });
        return { assigned: Math.min(targets.length, paths.length), left: Math.max(0, paths.length - targets.length) };
      },
      split_voice: async () => { throw new Error("Demo: cortar o áudio só no app instalado."); },
      remove_voice: async (id, lang, sid) => { delete ((job(id).dubs || {})[lang] || {})[String(sid)]; return true; },
      voice_audio: async () => { throw new Error("Demo: o áudio toca só no app instalado."); },
      compile_dub: async () => task(async (progress) => {
        for (let p = 1; p <= 5; p++) { progress(`Cortando e montando o vídeo… ${p}/5`); await new Promise((r) => setTimeout(r, 300)); }
        return { path: "C:\\demo\\video_en_dublado.mp4", folder: "C:\\demo", seconds: 612.4, slowed: 3, sped: 7, trimmed: 41.5, missing: 0,
          checks: [{ ok: true, text: "Imagem e som com a mesma duração (612.4s e 612.4s)" }, { ok: true, text: "Volume no padrão do YouTube: -14.0 LUFS (meta -14)" }, { ok: true, text: "Sem estouro no som: pico -2.3 dB (máximo -1)" }, { ok: false, text: "1 áudio(s) foram gerados antes da última mudança na tradução (a legenda segue o que a voz diz)" }] };
      }),
      list_leads: async () => clone(db.leads), channel_avatar: async () => "", check_hidden_email: async () => false, test_youtube_key: async () => true,
      find_leads: async () => { throw new Error("Demo: a busca de leads precisa da chave do YouTube no app instalado."); },
      update_lead: async (id, f) => { Object.assign(db.leads.find((l) => l.id === id), f); return true; },
      send_lead_email: async () => { throw new Error("Demo: o envio pelo Gmail funciona só no app instalado."); },
    } };
    document.title = "Dubstudio (demo)";
    window.dispatchEvent(new Event("pywebviewready"));
  }, 800);
})();
