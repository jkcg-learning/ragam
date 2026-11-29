/* Ragam on Deezer — UI prototype.
 *
 * Plain JS, no build, no external resources. Everything visual is driven through
 * `window.ui` (see the HOOKS section at the bottom). With FAKE.demo = true the page
 * runs a scripted session so every state can be shown without a backend.
 *
 * Events the UI emits (subscribe with ui.on(name, fn)):
 *   micStart, micStop, micCancel      — mic button / Space / Esc
 *   track(track)                      — a track was picked (search, suggestion, "talk about this")
 *   play(pick), like(pick), dislike(pick), talk(pick)
 *   refresh, endSession, signIn
 * like/dislike handlers run after the exit animation; return (or resolve) a new
 * pick list to re-render, or call ui.renderPicks yourself.
 */
(() => {
  'use strict';

  /* ====================================================================== */
  /* ==== FAKE DATA — replace with live API data. Shapes match the API. ==== */
  /* ====================================================================== */
  const FAKE = {
    demo: new URLSearchParams(location.search).has('demo'),  // /ragam/?demo runs the scripted session; otherwise ragam-live.js drives the page
    signedIn: false,     // false shows the "not signed in" banner

    // cover: Deezer CDN URL at runtime; null draws a generated placeholder
    suggestions: [
      { title: 'Time', artist: 'Pink Floyd', cover: null, preview: null },
      { title: 'Holocene', artist: 'Bon Iver', cover: null, preview: null },
      { title: 'Fast Car', artist: 'Tracy Chapman', cover: null, preview: null },
      { title: 'La Javanaise', artist: 'Serge Gainsbourg', cover: null, preview: null },
      { title: 'Midnight City', artist: 'M83', cover: null, preview: null }
    ],
    extraCatalog: [
      { title: 'Shine On You Crazy Diamond', artist: 'Pink Floyd', cover: null, preview: null },
      { title: 'Wish You Were Here', artist: 'Pink Floyd', cover: null, preview: null },
      { title: 'Comfortably Numb', artist: 'Pink Floyd', cover: null, preview: null }
    ],

    turn: {
      reply: "That unease is the clock itself: it keeps ticking while you wait for life to start. Let's find songs where time slips away like that.",
      resonance: {
        theme: 'time slipping away', aspect: 'lyrical', scope: 'lasting',
        listener_words: "It's not just sad, it unsettles me, like time is slipping away."
      },
      preferences: { sentiment: 'mixed', mood: 'reflective' },
      search: { themes: ['time passing', 'nostalgia', 'melancholy', 'growing older'], artists: ['Pink Floyd'] }
    },
    voiceMood: { label: 'calm', arousal: 0.26 },

    picks: [
      { title: 'Landslide', artist: 'Fleetwood Mac', genres: ['Rock', 'Soft rock'], cover: null, preview: null, discovery: false,
        reason: { themes: [{ theme: 'time slipping away', playlists: [{ title: 'Nostalgia' }, { title: 'Years Go By' }, { title: 'Soft Rock Evenings' }, { title: 'Growing Up' }] }] } },
      { title: 'Holocene', artist: 'Bon Iver', genres: ['Indie folk'], cover: null, preview: null, discovery: true,
        reason: { themes: [{ theme: 'time slipping away', playlists: [{ title: 'Mélancolie' }, { title: 'Quiet Hours' }, { title: 'Nostalgia' }] }] } },
      { title: 'Les Feuilles mortes', artist: 'Yves Montand', genres: ['Chanson'], cover: null, preview: null, discovery: true,
        reason: { themes: [{ theme: 'time passing', playlists: [{ title: 'Mélancolie' }] }] } },
      { title: "Comptine d'un autre été", artist: 'Yann Tiersen', genres: ['Soundtrack', 'Piano'], cover: null, preview: null, discovery: true,
        reason: { themes: [{ theme: 'nostalgia', playlists: [{ title: 'Nostalgia' }, { title: 'Piano Rain' }] }] } },
      { title: 'Shine On You Crazy Diamond', artist: 'Pink Floyd', genres: ['Progressive rock'], cover: null, preview: null, discovery: false,
        reason: { themes: [], suggested_artist: 'Pink Floyd' } },
      { title: 'The Night We Met', artist: 'Lord Huron', genres: ['Indie folk'], cover: null, preview: null, discovery: false,
        reason: { themes: [{ theme: 'time slipping away', playlists: [{ title: 'Nostalgia' }, { title: 'Late Night Drive' }] }] } }
    ],
    spares: [
      { title: 'Avec le temps', artist: 'Léo Ferré', genres: ['Chanson'], cover: null, preview: null, discovery: true,
        reason: { themes: [{ theme: 'time slipping away', playlists: [{ title: 'Mélancolie' }, { title: 'Chanson Noire' }] }] } },
      { title: 'Old Man', artist: 'Neil Young', genres: ['Folk rock'], cover: null, preview: null, discovery: false,
        reason: { themes: [{ theme: 'growing older', playlists: [{ title: 'Nostalgia' }, { title: 'Years Go By' }, { title: 'Folk Classics' }] }] } },
      { title: 'Us and Them', artist: 'Pink Floyd', genres: ['Progressive rock'], cover: null, preview: null, discovery: false,
        reason: { themes: [], suggested_artist: 'Pink Floyd' } }
    ],

    profile: {
      resonances: [
        { theme: 'time slipping away', aspect: 'lyrical', weight: 1.4 },
        { theme: 'late-night solitude', aspect: 'musical', weight: 1.2 },
        { theme: 'bittersweet nostalgia', aspect: 'emotional', weight: 0.8 }
      ],
      sources: { playlist: 1.6, artist: 0.9 },
      exploration: 0.45,
      artists: { liked: ['Fleetwood Mac'], rejected: ['Coldplay'] },
      mood: { energy: 0.3, positivity: 0.45, history: [{ label: 'calm', energy: 0.28 }, { label: 'reflective', energy: 0.16 }] }
    },

    recap: {
      minutes: 18,
      topResonance: 'time slipping away',
      aspectLine: "It's the lyrics. Every time.",
      moods: ['calm', 'reflective', 'energetic'],
      discovery: { title: 'Les Feuilles mortes', artist: 'Yves Montand', cover: null, note: 'Yves Montand · first chanson you liked' },
      stats: ['3 songs talked about', '5 liked', '2 new genres']
    }
  };
  /* ======================== END OF FAKE DATA ============================ */

  const $ = (id) => document.getElementById(id);
  const body = document.body;
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const wait = (ms) => new Promise((r) => setTimeout(r, reduceMotion.matches ? Math.min(ms, 60) : ms)); // animation waits
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));                                          // demo pacing
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function svgIcon(path, solid) {
    const ns = 'http://www.w3.org/2000/svg';
    const s = document.createElementNS(ns, 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('class', 'ic'); s.setAttribute('aria-hidden', 'true');
    const p = document.createElementNS(ns, 'path');
    p.setAttribute('d', path); if (solid) p.setAttribute('class', 'solid');
    s.appendChild(p);
    return s;
  }
  const ICON = {
    play: 'M8 5.5v13l11-6.5z',
    like: 'M7 11v9H4v-9zM7 11l4-8a2 2 0 012 2v4h5.5a2 2 0 012 2.3l-1.2 7A2 2 0 0117.3 20H7',
    dislike: 'M17 13V4h3v9zM17 13l-4 8a2 2 0 01-2-2v-4H5.5a2 2 0 01-2-2.3l1.2-7A2 2 0 016.7 4H17',
    talk: 'M4 5h16v11H9l-5 4z',
    mic: 'M12 3a3 3 0 013 3v6a3 3 0 01-6 0V6a3 3 0 013-3zM5 11a7 7 0 0014 0M12 18v3M3 3l18 18',
    wave: 'M3 12h4l2-4 4 8 2-4h6',
    alert: 'M12 8v5M12 16.5v.5M10.3 3.9L2.5 18a2 2 0 001.7 3h15.6a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z',
    check: 'M5 12.5l4.5 4.5L19 7.5',
    x: 'M6 6l12 12M18 6L6 18'
  };

  /* ---------- covers: real URL, or a generated placeholder ---------- */
  function hash(s) { let h = 2166136261; for (const c of String(s)) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
  function placeholderCover(seed) {
    const h = hash(seed), a = h % 360, b = (h >> 9) % 360, x = 25 + (h >> 4) % 50, y = 30 + (h >> 12) % 45;
    return `radial-gradient(circle at ${x}% ${y}%, hsl(${b} 90% 62%) 0 17%, transparent 17.5%),` +
           `linear-gradient(160deg, hsl(${a} 62% 26%), hsl(${(a + 40) % 360} 70% 40%) 55%, hsl(${a} 55% 10%))`;
  }
  function setCover(node, url, seed) {
    if (!node) return;
    node.style.backgroundImage = url ? `url("${String(url).replace(/["\\\n]/g, encodeURIComponent)}")` : placeholderCover(seed);
  }

  /* ---------- tiny event bus ---------- */
  const handlers = {};
  function on(name, fn) { (handlers[name] = handlers[name] || []).push(fn); return () => off(name, fn); }
  function off(name, fn) { handlers[name] = (handlers[name] || []).filter((f) => f !== fn); }
  function emit(name, ...args) { return (handlers[name] || []).map((fn) => { try { return fn(...args); } catch (e) { console.error(e); } }); }

  /* ====================================================================== */
  /* Voice presence: Canvas 2D orb                                           */
  /* ====================================================================== */
  const PALETTE = {
    idle:      [[242, 226, 255], [162, 56, 255], [64, 16, 127]],
    playing:   [[242, 226, 255], [162, 56, 255], [64, 16, 127]],
    listening: [[255, 227, 241], [255, 92, 168], [162, 56, 255]],
    thinking:  [[243, 234, 255], [185, 140, 255], [91, 47, 168]],
    speaking:  [[255, 255, 255], [201, 139, 255], [162, 56, 255]]
  };
  const SCALE = { idle: 0.8, playing: 0.86, listening: 0.92, thinking: 0.6, speaking: 0.92 };
  const NBANDS = 48;

  const orb = {
    canvas: null, ctx: null, w: 0, t: 0, last: 0,
    level: 0, target: 0, bands: new Float32Array(NBANDS), targetBands: new Float32Array(NBANDS),
    lastExternal: 0, analyser: null, freq: null,
    col: PALETTE.idle.map((c) => c.slice()), scale: SCALE.idle, ripples: [], lastRipple: 0,

    init() {
      this.canvas = $('voiceCanvas');
      this.ctx = this.canvas.getContext('2d');
      const fit = () => {
        const r = this.canvas.getBoundingClientRect(), d = Math.min(window.devicePixelRatio || 1, 2);
        this.canvas.width = Math.max(1, Math.round(r.width * d)); this.canvas.height = Math.max(1, Math.round(r.height * d));
        this.w = this.canvas.width;
      };
      new ResizeObserver(fit).observe(this.canvas); fit();
      requestAnimationFrame((ts) => this.frame(ts));
    },

    synth(state) {
      const t = this.t;
      if (state === 'listening') {
        const burst = Math.max(0, Math.sin(t * 2.1) * Math.sin(t * 0.7 + 1));
        this.target = clamp(0.25 + 0.35 * burst + 0.15 * Math.sin(t * 13) * Math.sin(t * 5.3), 0, 1);
        for (let i = 0; i < NBANDS; i++) this.targetBands[i] = clamp(this.target * (0.45 + 0.55 * Math.abs(Math.sin(i * 0.9 + t * 7) * Math.cos(i * 0.31 - t * 3))), 0, 1);
      } else if (state === 'speaking') {
        this.target = clamp(Math.abs(Math.sin(t * 9.5)) * (0.55 + 0.45 * Math.sin(t * 1.7)), 0, 1);
        for (let i = 0; i < NBANDS; i++) this.targetBands[i] = this.target * (0.5 + 0.5 * Math.sin(i * 0.5 + t * 6));
      } else {
        this.target = 0; this.targetBands.fill(0);
      }
    },

    readAnalyser() {
      if (!this.analyser) return false;
      this.analyser.getByteFrequencyData(this.freq);
      const n = this.freq.length, step = Math.max(1, Math.floor(n * 0.6 / NBANDS));
      let sum = 0;
      for (let i = 0; i < NBANDS; i++) {
        let m = 0; for (let k = 0; k < step; k++) m = Math.max(m, this.freq[i * step + k] || 0);
        this.targetBands[i] = m / 255; sum += m;
      }
      this.target = clamp(sum / (NBANDS * 255) * 1.8, 0, 1);
      return true;
    },

    frame(ts) {
      requestAnimationFrame((n) => this.frame(n));
      if (document.hidden || !this.w) return;
      const dt = Math.min(0.05, (ts - (this.last || ts)) / 1000); this.last = ts;
      const still = reduceMotion.matches;
      if (!still) this.t += dt;
      const state = body.dataset.state || 'idle';

      // Synthetic motion in the demo, and while speaking when the voice can't be analysed.
      if (!this.readAnalyser() && performance.now() - this.lastExternal > 300 && (FAKE.demo || state === 'speaking')) this.synth(state);
      if (state !== 'listening' && state !== 'speaking' && performance.now() - this.lastExternal > 300) { this.target = 0; this.targetBands.fill(0); }

      this.level += (this.target - this.level) * 0.25;
      for (let i = 0; i < NBANDS; i++) this.bands[i] += (this.targetBands[i] - this.bands[i]) * 0.3;
      const pal = PALETTE[state] || PALETTE.idle;
      for (let c = 0; c < 3; c++) for (let k = 0; k < 3; k++) this.col[c][k] += (pal[c][k] - this.col[c][k]) * 0.08;
      const lvl = still ? Math.min(this.level, 0.3) : this.level;
      let s = SCALE[state] || 0.8;
      if (state === 'listening') s += lvl * 0.22;
      if (state === 'speaking') s += lvl * 0.14;
      if (state === 'idle' || state === 'playing') s += still ? 0 : Math.sin(this.t * 1.6) * 0.02;
      this.scale += (s - this.scale) * 0.12;
      this.draw(state, lvl, still);
    },

    draw(state, lvl, still) {
      const ctx = this.ctx, W = this.w, cx = W / 2, cy = W / 2, R = W * 0.28 * this.scale, t = this.t;
      const [c0, c1, c2] = this.col.map((c) => c.map(Math.round));
      const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
      ctx.clearRect(0, 0, W, W);

      const glow = ctx.createRadialGradient(cx, cy, R * 0.3, cx, cy, R * 1.8);
      glow.addColorStop(0, rgba(c1, 0.5 + lvl * 0.3)); glow.addColorStop(1, rgba(c1, 0));
      ctx.fillStyle = glow; ctx.fillRect(0, 0, W, W);

      if (state === 'speaking' && !still) {
        if (lvl > 0.55 && t - this.lastRipple > 0.3) { this.ripples.push({ r: R * 1.05, a: 0.55 }); this.lastRipple = t; }
      }
      this.ripples = this.ripples.filter((rp) => rp.a > 0.01);
      for (const rp of this.ripples) {
        rp.r += W * 0.0035; rp.a *= 0.965;
        ctx.beginPath(); ctx.arc(cx, cy, rp.r, 0, Math.PI * 2);
        ctx.strokeStyle = rgba(c1, rp.a); ctx.lineWidth = W * 0.006; ctx.stroke();
      }

      if (state === 'listening') {
        const inner = R * 1.14, bw = W * 0.014;
        ctx.lineCap = 'round'; ctx.lineWidth = bw;
        for (let i = 0; i < NBANDS; i++) {
          const a = (i / NBANDS) * Math.PI * 2 - Math.PI / 2, len = W * 0.02 + this.bands[i] * W * 0.13;
          ctx.strokeStyle = rgba([255, 179, 217], 0.4 + this.bands[i] * 0.6);
          ctx.beginPath();
          ctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner);
          ctx.lineTo(cx + Math.cos(a) * (inner + len), cy + Math.sin(a) * (inner + len));
          ctx.stroke();
        }
      }

      if (state === 'thinking') {
        const orbitR = R * 1.6;
        ctx.setLineDash([W * 0.008, W * 0.014]); ctx.lineWidth = W * 0.003;
        ctx.strokeStyle = 'rgba(214,190,255,.35)';
        ctx.beginPath(); ctx.arc(cx, cy, orbitR, 0, Math.PI * 2); ctx.stroke(); ctx.setLineDash([]);
        [0.018, 0.013, 0.009].forEach((sz, i) => {
          const a = t * 2.6 + i * 2.1;
          ctx.beginPath(); ctx.arc(cx + Math.cos(a) * orbitR, cy + Math.sin(a) * orbitR, W * sz, 0, Math.PI * 2);
          ctx.fillStyle = rgba(i === 0 ? c0 : c1, 1 - i * 0.2); ctx.fill();
        });
      }

      const N = 120;
      ctx.beginPath();
      for (let k = 0; k <= N; k++) {
        const a = (k / N) * Math.PI * 2;
        const wob = still ? 0 : 0.035 * Math.sin(3 * a + t * 1.1) + 0.025 * Math.sin(5 * a - t * 1.7) + lvl * 0.1 * Math.sin(7 * a + t * 6);
        const r = R * (1 + wob);
        const x = cx + Math.cos(a) * r, y = cy + Math.sin(a) * r;
        if (k) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      }
      ctx.closePath();
      const fill = ctx.createRadialGradient(cx - R * 0.35, cy - R * 0.45, R * 0.05, cx, cy, R * 1.25);
      fill.addColorStop(0, rgba(c0, 1)); fill.addColorStop(0.45, rgba(c1, 1)); fill.addColorStop(1, rgba(c2, 1));
      ctx.fillStyle = fill; ctx.fill();
    }
  };

  /* ====================================================================== */
  /* States                                                                   */
  /* ====================================================================== */
  let state = 'idle', currentTrack = null, recTimer = null, recStart = 0, hasPicks = false;

  function syncPicksLink() {
    const link = $('seePicks');
    const hasReflection = !$('understood').hidden;
    link.hidden = !(body.classList.contains('mode-talk') &&
      (hasReflection || hasPicks || !$('picksLoading').hidden || !$('picksEmpty').hidden));
    link.textContent = hasReflection ? 'See what I understood' : 'See your picks';
  }

  function setMode(mode) {
    body.classList.remove('mode-empty', 'mode-talk', 'mode-results');
    body.classList.add('mode-' + mode);
    // the search lives in the hero on the empty screen, in the top bar otherwise
    const box = $('searchBox'), slot = $('searchSlot'), top = document.querySelector('.top');
    if (mode === 'empty' && box.parentNode !== slot) slot.appendChild(box);
    if (mode !== 'empty' && box.parentNode === slot) top.insertBefore(box, top.querySelector('.top-actions'));
    syncPicksLink();
  }

  const STATUS = { listening: 'Listening', thinking: '', speaking: '', playing: '', idle: '' };
  const LIVE_STATUS = {connecting: 'Connecting mic…', listening: 'Listening…', thinking: 'Working…', speaking: 'Replying…'};
  let liveVoice = false;
  function setVoiceStatus(message) {
    $('resultsVoiceStatus').textContent = message;
    if (state === 'thinking' || state === 'connecting') $('statusLine').textContent = message;
  }
  function setState(next) {
    state = next;
    body.dataset.state = next;
    if (!liveVoice && (next === 'listening' || next === 'thinking' || next === 'speaking')) setMode('talk');
    if (!currentTrack && (next === 'idle' || next === 'playing')) setMode('empty');

    const mic = $('micBtn');
    mic.setAttribute('aria-label', liveVoice ? 'End live voice' : next === 'listening' ? 'Stop and send' : 'Start talking');
    mic.disabled = !liveVoice && (next === 'thinking' || next === 'speaking');
    $('micLabel').textContent = liveVoice ? 'End voice' : 'Stop & send';
    $('micHint').innerHTML = '';
    $('micHint').append(...(liveVoice
      ? ['Mic on · ', el('kbd', null, 'Esc'), ' to end']
      : next === 'listening'
      ? [el('kbd', null, 'Space'), ' ', el('kbd', null, 'Esc'), ' to cancel']
      : ['or press ', el('kbd', null, 'Space')]));
    $('prompt').textContent = next === 'listening' ? "Go on, I'm listening."
      : liveVoice ? '' : 'Tap and tell me what this does to you';
    $('thinkSteps').hidden = next !== 'thinking';
    if (next === 'listening') { showUserWords(''); $('caption').textContent = ''; }
    $('userWords').hidden = !(next === 'thinking' || next === 'speaking') || !$('userWords').textContent;

    clearInterval(recTimer);
    if (next === 'listening') {
      recStart = Date.now();
      const tick = () => { const s = Math.floor((Date.now() - recStart) / 1000); $('statusLine').textContent = `${STATUS.listening} · ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
      tick(); recTimer = setInterval(tick, 500);
      if (!liveVoice) audio.duck(true);
    } else {
      $('statusLine').textContent = liveVoice ? LIVE_STATUS[next] || '' : STATUS[next] || '';
      if (!liveVoice) audio.duck(false);
    }
    if (liveVoice) setVoiceStatus(LIVE_STATUS[next] || 'Mic on');
    syncPicksLink();
  }

  function setVoiceLevel(level, bands) {
    orb.lastExternal = performance.now();
    orb.target = clamp(+level || 0, 0, 1);
    if (bands && bands.length) {
      for (let i = 0; i < NBANDS; i++) orb.targetBands[i] = clamp(+bands[Math.floor(i * bands.length / NBANDS)] || 0, 0, 1);
    } else {
      for (let i = 0; i < NBANDS; i++) orb.targetBands[i] = orb.target;
    }
  }
  function attachAnalyser(analyser) {
    orb.analyser = analyser || null;
    orb.freq = analyser ? new Uint8Array(analyser.frequencyBinCount) : null;
  }

  function showUserWords(text) {
    const n = $('userWords');
    n.textContent = text ? (state === 'speaking' ? 'You: ' : '') + `“${text}”` : '';
    n.hidden = !text;
  }

  function setThinkingStep(step) {
    const order = ['heard', 'why', 'search'], idx = order.indexOf(step);
    document.querySelectorAll('#thinkSteps li').forEach((li, i) => {
      li.classList.toggle('done', i < idx); li.classList.toggle('active', i === idx);
    });
  }

  let captionRun = 0;
  function showReply(text, ms) {
    const run = ++captionRun, cap = $('caption'), words = String(text || '').split(/\s+/).filter(Boolean);
    cap.textContent = '';
    const spans = words.map((w) => { const s = el('span', 'w', w); cap.append(s, ' '); return s; });
    const uw = $('userWords'); if (uw.textContent && !uw.textContent.startsWith('You: ')) uw.textContent = 'You: ' + uw.textContent;
    uw.hidden = !uw.textContent;
    const per = (ms || words.length * 320) / Math.max(1, words.length);
    return new Promise((resolve) => {
      if (reduceMotion.matches) { spans.forEach((s) => s.classList.add('said')); }
      let i = 0;
      const step = () => {
        if (run !== captionRun) return resolve(false);
        if (i > 0) { spans[i - 1].classList.remove('now'); spans[i - 1].classList.add('said'); }
        if (i >= spans.length) return resolve(true);
        spans[i].classList.add('now'); i++;
        setTimeout(step, per);
      };
      step();
    });
  }

  /* ====================================================================== */
  /* Now playing + preview audio                                             */
  /* ====================================================================== */
  const audio = {
    node: null, fake: null, fakePos: 0, owner: null, previewTrack: null,
    originalVolume: null, ducked: 1, fade: null, playRevision: 0,
    init() {
      this.node = $('previewAudio');
      this.node.addEventListener('timeupdate', () => { if (this.owner === 'hero') this.progress(this.node.currentTime, this.node.duration || 30); });
      this.node.addEventListener('ended', () => { this.setPaused(true); emit('previewEnded', this.previewTrack); });
      $('npPlay').addEventListener('click', () => this.toggleHero());
      $('npLike').addEventListener('click', () => { if (currentTrack) emit('heroLike', currentTrack); });
      $('npDislike').addEventListener('click', () => { if (currentTrack) emit('heroDislike', currentTrack); });
    },
    progress(pos, dur) {
      $('npProgress').style.width = `${clamp(pos / (dur || 30), 0, 1) * 100}%`;
      $('npTime').textContent = `0:${String(Math.floor(pos)).padStart(2, '0')}`;
    },
    setPaused(p) {
      body.classList.toggle('is-paused', p);
      const ended = p && this.node.ended;
      $('npPlay').setAttribute('aria-label', ended ? 'Replay preview' : p ? 'Play preview' : 'Pause preview');
      if (p && state === 'playing') { /* stay in playing: the companion is still ready */ }
    },
    playHero(track) {
      const revision = ++this.playRevision;
      this.stopAll(); this.owner = 'hero'; this.previewTrack = track;
      this.progress(0, 30);
      this.setPaused(false);
      if (track && track.preview) {
        this.node.src = track.preview;
        return this.node.play().then(() => true, () => {
          if (this.playRevision === revision) this.setPaused(true);
          return false;
        });
      }
      else { this.fakePos = 0; this.fake = setInterval(() => { this.fakePos += 0.25; this.progress(this.fakePos, 30); if (this.fakePos >= 30) { this.stopAll(); this.setPaused(true); } }, 250); }
      return Promise.resolve(false);
    },
    toggleHero() {
      if (this.owner !== 'hero') return this.playHero(currentTrack);
      if (this.node.ended) return this.replay();
      const paused = body.classList.contains('is-paused');
      if (currentTrack && currentTrack.preview) { if (paused) this.node.play(); else this.node.pause(); }
      else if (paused) { this.fake = setInterval(() => { this.fakePos += 0.25; this.progress(this.fakePos, 30); if (this.fakePos >= 30) { this.stopAll(); this.setPaused(true); } }, 250); }
      else clearInterval(this.fake);
      this.setPaused(!paused);
    },
    replay() {
      if (!this.previewTrack?.preview) return false;
      const track = this.previewTrack;
      const playback = this.playHero(track);
      emit('replay', track);
      return playback;
    },
    playPick(pick, li) {
      document.querySelectorAll('.pick.is-playing').forEach((n) => n.classList.remove('is-playing'));
      if (this.owner === pick) { this.stopAll(); this.owner = null; return; }
      this.stopAll(); this.setPaused(true); this.owner = pick; this.previewTrack = pick; li.classList.add('is-playing');
      if (pick.preview) { this.node.src = pick.preview; this.node.play().catch(() => {}); }
    },
    stopAll() { clearInterval(this.fake); this.node.pause(); },
    // duck(true) = speech level (25 %), duck(false) = full volume, duck(0.5) = any level in between.
    duck(on) {
      const level = on === true ? 0.25 : on === false ? 1 : clamp(+on || 1, 0, 1);
      if (level === this.ducked) return;
      this.ducked = level;
      cancelAnimationFrame(this.fade);
      const from = this.node.volume;
      this.originalVolume ??= from;
      const target = this.originalVolume * level;
      on = level < 1;
      const started = performance.now();
      const step = (now) => {
        const fraction = clamp((now - started) / 160, 0, 1);
        this.node.volume = from + (target - from) * fraction;
        if (fraction < 1) this.fade = requestAnimationFrame(step);
        else if (!on) this.originalVolume = null;
      };
      this.fade = requestAnimationFrame(step);
    }
  };

  // Highlights the now-playing 👍/👎: 'like', 'dislike' or null.
  function setVerdict(verdict) {
    for (const [id, v] of [['npLike', 'like'], ['npDislike', 'dislike']]) {
      const on = verdict === v;
      $(id).classList.toggle('on', on);
      $(id).setAttribute('aria-pressed', String(on));
      if (on) { $(id).classList.remove('pop'); void $(id).offsetWidth; $(id).classList.add('pop'); }
    }
  }

  let pendingVoicePreview = null;

  function playerSnapshot() {
    if (pendingVoicePreview?.revision === audio.playRevision) return pendingVoicePreview.previous;
    const track = audio.previewTrack || currentTrack;
    const node = audio.node;
    const playback = !track?.preview || node.error ? 'unavailable' :
      node.ended ? 'ended' : node.paused ? 'paused' : node.readyState < 3 ? 'loading' : 'playing';
    return {track: track ? {id: String(track.id), title: track.title, artist: track.artist || ''} : null, playback};
  }

  function clearDiscovery() {
    hasPicks = false; $('picks').textContent = ''; $('resonanceMini').hidden = true;
    $('understood').hidden = true; $('picksEmpty').hidden = true;
    $('picksSub').textContent = 'Recommended from your listening';
    setPicksLoading(false);
  }

  function renderTrack(track, keepView) {
    currentTrack = track;
    $('npTitle').textContent = track.title;
    $('npArtist').textContent = track.artist;
    $('npCover').setAttribute('aria-label', `Cover of ${track.title} by ${track.artist}`);
    setCover($('npCover'), track.cover, track.title + track.artist);
    setCover($('bgCover'), track.cover, track.title + track.artist);
    if (!liveVoice) { $('caption').textContent = ''; showUserWords(''); }
    setVerdict(null);
    clearDiscovery();
    if (!keepView || body.classList.contains('mode-empty')) setMode('talk');
    else syncPicksLink();
    if (!liveVoice) setState('playing');
  }

  function setTrack(track, {keepView = false} = {}) {
    renderTrack(track, keepView);
    return audio.playHero(track);
  }

  async function playVoiceTrack(track, current) {
    if (pendingVoicePreview || !track.preview) return false;
    const previous = playerSnapshot();
    const oldTrack = audio.previewTrack;
    const position = audio.node.currentTime;
    const duration = audio.node.duration;
    const playback = audio.playHero(track);
    const revision = audio.playRevision;
    pendingVoicePreview = {revision, previous};
    let timeout;
    const deadline = new Promise((resolve) => { timeout = setTimeout(() => resolve(false), 3500); });
    const started = await Promise.race([playback, deadline]);
    clearTimeout(timeout);
    pendingVoicePreview = null;
    if (audio.playRevision !== revision) return false;
    if (started && current()) {
      renderTrack(track, true);
      return true;
    }

    const restoreRevision = ++audio.playRevision;
    audio.stopAll();
    audio.previewTrack = oldTrack;
    if (oldTrack?.preview) {
      audio.node.src = oldTrack.preview;
      audio.node.currentTime = position;
      audio.progress(position, duration);
      if (previous.playback === 'playing') {
        audio.node.play().then(() => {
          if (audio.playRevision === restoreRevision) audio.setPaused(false);
        }).catch(() => {});
      }
    }
    audio.setPaused(true);
    return false;
  }

  /* ====================================================================== */
  /* What I understood                                                       */
  /* ====================================================================== */
  const SENTIMENT = { like: ['You love it', 'like'], dislike: ['Not your thing', 'dislike'], mixed: ['Mixed feelings', 'mixed'], neutral: ['Neutral', ''] };
  const ASPECT = { lyrical: 'Lyrics', musical: 'Music', emotional: 'Emotion' };

  function showUnderstood(turn, voiceMood, focus = true) {
    const r = turn.resonance || {}, p = turn.preferences || {}, s = turn.search || {};
    $('uTheme').textContent = r.theme ? `“${r.theme}”` : '';
    $('uAspect').querySelectorAll('span').forEach((n) => n.classList.toggle('on', n.dataset.v === r.aspect));
    $('uScope').querySelectorAll('span').forEach((n) => n.classList.toggle('on', n.dataset.v === r.scope));
    const [sl, sc] = turn.comparison ? ['Compared', ''] : SENTIMENT[p.sentiment] || SENTIMENT.neutral;
    const sent = $('uSentiment'); sent.textContent = sl; sent.className = 'chip ' + sc;
    const hasEnergy = Number.isFinite(voiceMood?.arousal);
    $('uVoice').hidden = !hasEnergy;
    $('uVoice').textContent = hasEnergy ? `Voice: ${voiceMood.label}` : '';
    $('uEnergy').closest('.u-field').hidden = !hasEnergy;
    $('uEnergy').style.width = `${hasEnergy ? clamp(voiceMood.arousal, 0, 1) * 100 : 0}%`;
    $('uEnergyLabel').textContent = hasEnergy ? voiceMood.label : '';
    $('uAspect').closest('.u-field').hidden = !r.aspect;
    $('uScope').closest('.u-field').hidden = !r.scope;
    $('uComparison').textContent = turn.comparison || '';
    $('uComparison').hidden = !turn.comparison;
    $('uQuote').textContent = r.listener_words ? `“${r.listener_words}”` : '';
    $('uQuote').hidden = !r.listener_words;
    const chips = $('uThemes'); chips.textContent = '';
    (s.themes || []).forEach((t) => chips.append(el('span', 'chip', t)));
    (s.artists || []).forEach((a) => chips.append(el('span', 'chip', a)));

    $('resonanceMini').hidden = !r.theme;
    $('resonanceMiniTheme').textContent = r.theme ? `“${r.theme}”` : '';
    $('resonanceMiniMeta').textContent = [ASPECT[r.aspect], r.scope === 'lasting' ? 'lasting taste' : 'just right now', sl.toLowerCase()].filter(Boolean).join(' · ');
    $('picksSub').textContent = r.theme ? `Songs that share “${r.theme}”` : 'Recommended from your listening';
    const u = $('understood'); u.hidden = false; u.style.animation = 'none'; void u.offsetWidth; u.style.animation = '';
    if (focus) setMode('results');
    else syncPicksLink();
  }

  /* ====================================================================== */
  /* Picks                                                                   */
  /* ====================================================================== */
  let picks = [];

  function sameLabel(a, b) {
    const clean = (value) => String(value || '').trim().replace(/\s+/g, ' ').toLowerCase();
    return clean(a) === clean(b);
  }

  function reasonChips(p) {
    const out = [], r = p.reason || {}, near = r.goes_with, blend = r.blend;
    if (r.sounds_like) out.push(`Sounds like ${r.sounds_like}`);
    if (blend?.mode === 'bridge') {
      out.push(`For both of you · ${blend.between.join(' & ')}`);
      out.push(blend.playlist_count ? `${blend.playlist_count} shared playlist${blend.playlist_count === 1 ? '' : 's'}`
        : 'Related to both sides');
    } else if (blend?.mode === 'for') {
      out.push(`For ${blend.person || 'you'} · like ${blend.via}`);
    }
    if (near) out.push(near.source === 'dataset' ? `Often with “${near.with}” · ${near.count} playlists` : `In the Deezer mix of “${near.with}”`);
    const MOMENTS = {'morning': 'For your morning', 'afternoon': 'For your afternoon', 'evening': 'For your evening',
      'late night': 'For a late night'};
    (r.themes || []).forEach((t) => {
      if (MOMENTS[t.theme]) { out.push(MOMENTS[t.theme]); return; }
      const matches = (t.playlists || []).filter((playlist) =>
        typeof playlist?.title === 'string' && playlist.title.trim());
      if (!matches.length) return;
      const evidence = matches.filter((playlist) => !sameLabel(playlist.title, t.theme));
      out.push(evidence.length > 1 ? `Matches “${t.theme}” · ${evidence.length} playlists`
        : evidence.length === 1 ? `Matches “${t.theme}” · ${evidence[0].title}` : `Matches “${t.theme}”`);
    });
    if (r.suggested_artist) out.push('Mentioned in the conversation');
    return out.slice(0, 2);
  }
  function whySentence(p) {
    if (p.why) return p.why;
    const r = p.reason || {}, parts = [], near = r.goes_with, blend = r.blend;
    if (r.sounds_like) parts.push(`Deezer lists this artist among the closest to ${r.sounds_like}, the song you were playing.`);
    if (blend?.mode === 'bridge') {
      const names = (blend.playlists || []).map((pl) => `“${pl.title}”`).join(', ');
      parts.push(blend.playlist_count
        ? `It bridges ${blend.between.join(' and ')}: it's in ${blend.playlist_count} public playlist${blend.playlist_count === 1 ? '' : 's'} that already mix both tastes${names ? ` (${names})` : ''}.`
        : `Deezer relates this artist to both of your tastes (${blend.between.join(' and ')}).`);
    } else if (blend?.mode === 'for') {
      parts.push(`Picked for ${blend.person || 'you'}: Deezer relates this artist to ${blend.via}. Your tastes are far apart, so the picks take turns.`);
    }
    if (near) parts.push(near.source === 'dataset'
      ? `It's often in the same playlists as “${near.with}” (${near.count} of the ${near.total} that contain it).`
      : `It's in Deezer's mix of “${near.with}”.`);
    const t = (r.themes || []).find((theme) => (theme.playlists || []).some((playlist) =>
      typeof playlist?.title === 'string' && playlist.title.trim()));
    if (t) {
      const evidence = (t.playlists || []).filter((playlist) =>
        typeof playlist?.title === 'string' && playlist.title.trim() && !sameLabel(playlist.title, t.theme));
      parts.push(evidence.length > 1 ? `Deezer found it in ${evidence.length} playlists when looking for “${t.theme}”.`
        : evidence.length === 1 ? `Deezer found it in “${evidence[0].title}” when looking for “${t.theme}”.`
          : `It came up in Deezer’s playlist search for “${t.theme}”.`);
    }
    if (r.suggested_artist) parts.push(`You mentioned ${r.suggested_artist} while we talked.`);
    if (p.discovery) parts.push("It's a different genre from the track that seeded these picks.");
    return parts.join(' ') || 'It shares what you described.';
  }

  function buildPick(p, i) {
    const li = el('li', 'pick'); li.style.setProperty('--i', i);
    const cover = el('div', 'pick-cover'); cover.setAttribute('role', 'img'); cover.setAttribute('aria-label', `Cover of ${p.title}`);
    setCover(cover, p.cover, p.title + p.artist);
    const play = el('button', 'pick-play'); play.type = 'button'; play.setAttribute('aria-label', `Play preview of ${p.title}`);
    play.append(svgIcon(ICON.play, true)); cover.append(play);

    const b = el('div', 'pick-body');
    const tr = el('div', 'pick-title-row'); tr.append(el('span', 'pick-title', p.title));
    if (p.discovery) tr.append(el('span', 'disc', 'GENRE SHIFT'));
    const meta = el('div', 'pick-meta', [p.artist, (p.genres || []).join(' · ')].filter(Boolean).join(' · '));
    const reason = el('div', 'reason'); reasonChips(p).forEach((c) => reason.append(el('span', 'chip', c)));
    const why = el('p', 'pick-why', whySentence(p)); why.hidden = true; why.id = `why-${i}`;

    const acts = el('div', 'pick-actions');
    const whyBtn = el('button', 'why-btn', 'Why this pick?'); whyBtn.type = 'button';
    whyBtn.setAttribute('aria-expanded', 'false'); whyBtn.setAttribute('aria-controls', why.id);
    const mk = (cls, label, icon) => { const x = el('button', 'act ' + cls); x.type = 'button'; x.setAttribute('aria-label', label); x.title = label; x.append(svgIcon(icon)); return x; };
    const like = mk('like', 'I like it', ICON.like), dislike = mk('dislike', 'Not for me', ICON.dislike), talk = mk('talk', 'Talk about this one', ICON.talk);
    acts.append(whyBtn, like, dislike, talk);
    b.append(tr, meta, reason, why, acts);
    li.append(cover, b);

    whyBtn.addEventListener('click', () => {
      const open = why.hidden; why.hidden = !open; reason.hidden = open;
      whyBtn.textContent = open ? 'Hide why' : 'Why this pick?'; whyBtn.setAttribute('aria-expanded', String(open));
    });
    play.addEventListener('click', () => {
      if ((handlers.play || []).length) emit('play', p);
      else audio.playPick(p, li);
    });
    like.addEventListener('click', () => feedback(li, p, 'like'));
    dislike.addEventListener('click', () => feedback(li, p, 'dislike'));
    talk.addEventListener('click', () => { emit('talk', p); setTrack(p); emit('track', p); });
    return li;
  }

  async function feedback(li, p, kind) {
    if (li.classList.contains('out-like') || li.classList.contains('out-dislike')) return;
    const theme = ((p.reason || {}).themes || [])[0];
    const flash = el('div', 'flash' + (kind === 'dislike' ? ' no' : ''), kind === 'like' ? `Liked${theme ? ` · “${theme.theme}” +1` : ''}` : 'Noted. Fewer like this');
    li.append(flash);
    await wait(380);
    li.classList.add(kind === 'like' ? 'out-like' : 'out-dislike');
    if (kind === 'like') bumpBadge();
    await wait(440);
    const results = emit(kind, p);
    const next = await Promise.resolve(results.find((r) => Array.isArray(r) || (r && r.then)));
    if (Array.isArray(next)) renderPicks(next, false);
    else if (!(handlers[kind] || []).length) renderPicks(picks.filter((x) => x !== p));
  }

  function renderPicks(list, focus = true) {
    picks = Array.isArray(list) ? list.slice() : [];
    setPicksLoading(false);
    const ul = $('picks'); ul.textContent = '';
    picks.forEach((p, i) => ul.append(buildPick(p, i)));
    $('picksEmpty').hidden = picks.length > 0;
    hasPicks = picks.length > 0;
    if (focus && hasPicks && state !== 'listening' && state !== 'thinking' && state !== 'speaking') setMode('results');
    syncPicksLink();
  }
  function setPicksLoading(on, focus = true) {
    $('picksLoading').hidden = !on;
    $('picks').hidden = on;
    $('picks').setAttribute('aria-busy', String(!!on));
    if (on && focus) setMode('results');
    if (on) $('picksEmpty').hidden = true;
    syncPicksLink();
  }

  /* ====================================================================== */
  /* Profile panel                                                           */
  /* ====================================================================== */
  let prevWeights = {};
  function row(name, sub, frac, val, fillCls, grew) {
    const li = el('li', 'p-row' + (grew ? ' grew' : ''));
    const left = el('div'); left.append(el('div', 'name', name)); if (sub) left.append(el('div', 'sub', sub));
    const track = el('div', 'track'), fill = el('div', 'fill ' + (fillCls || ''));
    track.append(fill);
    li.append(left, track, el('span', 'val', val));
    requestAnimationFrame(() => requestAnimationFrame(() => { fill.style.width = `${clamp(frac, 0, 1) * 100}%`; }));
    return li;
  }
  function renderProfile(profile) {
    if (!profile) return;
    const res = $('pResonances'); res.textContent = '';
    const list = (profile.resonances || []).slice().sort((a, b) => b.weight - a.weight);
    if (!list.length) res.append(el('li', 'dim', "Talk about a song and I'll start learning."));
    list.forEach((r, i) => {
      const prev = prevWeights[r.theme], grew = prev != null && r.weight > prev + 1e-6;
      res.append(row(r.theme, ASPECT[r.aspect] ? ASPECT[r.aspect].toLowerCase() : '', r.weight / 3, grew ? `+${(r.weight - prev).toFixed(1)}` : r.weight.toFixed(1), ['', 'c2', 'c3'][Math.min(i, 2)], grew));
    });
    prevWeights = Object.fromEntries(list.map((r) => [r.theme, r.weight]));

    const src = profile.sources || {}, sl = $('pSources'); sl.textContent = '';
    sl.append(row('Theme playlists', '', (src.playlist || 0) / 3, (src.playlist || 0).toFixed(1), 'playlist'));
    sl.append(row('Artists you mentioned', '', (src.artist || 0) / 3, (src.artist || 0).toFixed(1), 'artist'));

    $('pExploration').style.left = `${clamp(1 - (profile.exploration ?? 0.5), 0, 1) * 100}%`; // 1 = adventurous → left (lesser-known)

    const ar = $('pArtists'); ar.textContent = '';
    const a = profile.artists || {};
    (a.liked || []).forEach((n) => { const c = el('span', 'chip liked'); c.append(svgIcon(ICON.check), n); ar.append(c); });
    (a.rejected || []).forEach((n) => { const c = el('span', 'chip rejected'); c.append(svgIcon(ICON.x), n); ar.append(c); });
    if (!ar.children.length) ar.append(el('span', 'dim', 'Like or skip a pick to teach me.'));

    const hist = ((profile.mood || {}).history || []).slice(-6), svg = $('pMood'), labels = $('pMoodLabels');
    svg.textContent = ''; labels.textContent = '';
    if (hist.length) {
      const ns = 'http://www.w3.org/2000/svg', pts = hist.map((h, i) => [10 + (hist.length === 1 ? 230 : i * 460 / (hist.length - 1)), 86 - clamp(h.energy, 0, 1) * 76]);
      const path = document.createElementNS(ns, 'path');
      path.setAttribute('d', pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' '));
      svg.append(path);
      pts.forEach((p, i) => { const c = document.createElementNS(ns, 'circle'); c.setAttribute('cx', p[0]); c.setAttribute('cy', p[1]); c.setAttribute('r', i === pts.length - 1 ? 8 : 6); c.setAttribute('fill', i === pts.length - 1 ? '#ff9b3d' : '#c98bff'); svg.append(c); });
      hist.forEach((h) => labels.append(el('span', null, h.label)));
      svg.setAttribute('aria-label', 'Mood over the session: ' + hist.map((h) => h.label).join(', then '));
    }
  }
  function toggleProfile(open) {
    const p = $('profilePanel'), show = open ?? p.hidden;
    p.hidden = !show; $('profileToggle').setAttribute('aria-expanded', String(show));
    if (show) { $('tasteBadge').hidden = true; $('profileClose').focus(); }
  }
  let badgeN = 0;
  function bumpBadge() {
    if (!$('profilePanel').hidden) return;
    badgeN++; const b = $('tasteBadge'); b.textContent = `+${badgeN}`; b.hidden = false;
    b.style.animation = 'none'; void b.offsetWidth; b.style.animation = '';
  }

  /* ====================================================================== */
  /* Recap, toasts, banner                                                   */
  /* ====================================================================== */
  function showRecap(d) {
    $('recapEyebrow').textContent = `Session complete${d.minutes ? ` · ${d.minutes} min` : ''}`;
    $('recapTheme').textContent = `“${d.topResonance}”`;
    $('recapAspect').textContent = d.aspectLine || '';
    const m = $('recapMoods'); m.textContent = '';
    (d.moods || []).forEach((x, i) => { if (i) m.append(el('span', 'arrow', '→')); m.append(el('span', 'm', x)); });
    const disc = d.discovery || {};
    $('recapDiscTitle').textContent = disc.title || '';
    $('recapDiscNote').textContent = disc.note || disc.artist || '';
    setCover($('recapDiscCover'), disc.cover, (disc.title || '') + (disc.artist || ''));
    setCover($('recapBg'), currentTrack && currentTrack.cover, currentTrack ? currentTrack.title + currentTrack.artist : 'ragam');
    const st = $('recapStats'); st.textContent = ''; (d.stats || []).forEach((s) => st.append(el('span', null, s)));
    // "My discoveries": new artists met through Ragam, how many are lesser-known, Loved Tracks, new genres.
    const f = d.finds, row = $('recapFinds');
    row.textContent = '';
    $('recapFindsBlock').hidden = !f;
    if (f) {
      [[f.artists.length, f.artists.length === 1 ? 'new artist' : 'new artists'], [f.lesser, 'lesser-known'],
        [f.loved, 'in Loved Tracks'], [f.genres, f.genres === 1 ? 'new genre' : 'new genres']].forEach(([n, label]) => {
        const tile = el('div', 'find' + (n ? '' : ' zero'));
        tile.append(el('strong', null, String(n)), el('span', null, label));
        row.append(tile);
      });
      $('recapArtists').textContent = f.artists.length
        ? f.artists.slice(0, 4).join(' · ') + (f.artists.length > 4 ? ` +${f.artists.length - 4}` : '')
        : 'Like or play a pick to meet new artists.';
    }
    $('recap').hidden = false; $('recapShare').focus();
  }
  function hideRecap() { $('recap').hidden = true; }

  const TOASTS = {
    mic: { kind: 'mic', icon: ICON.mic, title: "I can't hear you: the mic is blocked", body: "Allow the microphone in your browser's address bar.", action: 'Try again' },
    silence: { kind: 'silence', icon: ICON.wave, title: "I didn't catch anything", body: 'Speak a little closer, then tap the mic again.', action: 'Talk again' },
    down: { kind: 'down', icon: ICON.alert, title: 'Ragam is having trouble right now', body: 'Your preview keeps playing. Try again in a moment.' }
  };
  function showToast(opts) {
    const o = typeof opts === 'string' ? TOASTS[opts] : { ...(TOASTS[opts.kind] || {}), ...opts };
    const t = el('div', 'toast ' + (o.kind || ''));
    const ic = el('div', 'tic'); ic.append(svgIcon(o.icon || ICON.alert));
    const tx = el('div', 'tx'); tx.append(el('div', 'tt', o.title || 'Something went wrong')); if (o.body) tx.append(el('div', 'tb', o.body));
    t.append(ic, tx);
    const close = () => { t.classList.add('leaving'); setTimeout(() => t.remove(), 320); };
    if (o.action) { const b = el('button', 'tbtn', o.action); b.type = 'button'; if (o.actionLabel) b.setAttribute('aria-label', o.actionLabel); b.addEventListener('click', () => { close(); (o.onAction || (() => toggleMic()))(); }); t.append(b); }
    const x = el('button', 'tbtn'); x.type = 'button'; x.setAttribute('aria-label', 'Dismiss'); x.append(svgIcon(ICON.x)); x.addEventListener('click', close); t.append(x);
    $('toast').append(t);
    setTimeout(close, o.ms || 7000);
    return close;
  }
  function setBanner(show) { $('banner').hidden = !show; body.classList.toggle('has-banner', !!show); }

  /* ====================================================================== */
  /* Search                                                                   */
  /* ====================================================================== */
  let searchProvider = async (q) => {
    const all = [...FAKE.suggestions, ...FAKE.extraCatalog, ...FAKE.picks, ...FAKE.spares];
    const s = q.toLowerCase();
    return all.filter((t) => (t.title + ' ' + t.artist).toLowerCase().includes(s)).slice(0, 6);
  };
  let results = [], active = -1, searchSeq = 0, searchTimer, searchRequest;
  function renderResults(list) {
    results = list; active = list.length ? 0 : -1;
    const ul = $('searchResults'); ul.textContent = '';
    list.forEach((t, i) => {
      const li = el('li'); li.id = `sr-${i}`; li.setAttribute('role', 'option'); li.setAttribute('aria-selected', String(i === active));
      const th = el('span', 'thumb'); setCover(th, t.cover, t.title + t.artist);
      const tx = el('div'); tx.append(el('div', 't', t.title), el('div', 'a', t.artist));
      li.append(th, tx);
      li.addEventListener('mousedown', (e) => { e.preventDefault(); pickResult(i); });
      ul.append(li);
    });
    ul.hidden = !list.length;
    $('searchInput').setAttribute('aria-expanded', String(!!list.length));
    $('searchInput').setAttribute('aria-activedescendant', active >= 0 ? `sr-${active}` : '');
  }
  function pickResult(i) {
    const t = results[i]; if (!t) return;
    clearSearch(); $('searchInput').value = ''; $('searchInput').blur();
    setTrack(t); emit('track', t);
  }
  function setSearchStatus(message) {
    $('searchStatus').textContent = message;
    $('searchStatus').hidden = !message;
  }
  function clearSearch() {
    searchSeq += 1;
    clearTimeout(searchTimer);
    searchRequest?.abort();
    searchRequest = null;
    renderResults([]);
    setSearchStatus('');
  }
  function initSearch() {
    const input = $('searchInput');
    input.addEventListener('input', () => {
      clearSearch();
      const q = input.value.trim();
      if (!q) return;
      const seq = searchSeq;
      setSearchStatus('Searching…');
      searchTimer = setTimeout(async () => {
        const request = new AbortController();
        searchRequest = request;
        try {
          const list = await searchProvider(q, request.signal);
          if (seq !== searchSeq || document.activeElement !== input) return;
          setSearchStatus(list?.length ? '' : 'No tracks found');
          renderResults(list || []);
        } catch {
          if (seq === searchSeq && document.activeElement === input) setSearchStatus('Search unavailable. Try again.');
        }
      }, 150);
    });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); if (!results.length) return;
        active = (active + (e.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length;
        document.querySelectorAll('#searchResults li').forEach((li, i) => li.setAttribute('aria-selected', String(i === active)));
        input.setAttribute('aria-activedescendant', `sr-${active}`);
      } else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); pickResult(active); }
      else if (e.key === 'Escape' && (input.value || results.length || !$('searchStatus').hidden)) {
        e.preventDefault(); e.stopPropagation();
        input.value = ''; clearSearch();
      }
    });
    input.addEventListener('blur', clearSearch);
  }
  function renderSuggestions(list) {
    const box = $('suggestions'); box.textContent = '';
    list.forEach((t) => {
      const b = el('button', 'sugg'); b.type = 'button';
      const c = el('span', 'c'); setCover(c, t.cover, t.title + t.artist);
      b.append(c, el('span', 't', t.title), el('span', 'a', t.artist));
      b.addEventListener('click', () => { setTrack(t); emit('track', t); });
      box.append(b);
    });
  }

  /* ====================================================================== */
  /* Mic, keyboard, wiring                                                   */
  /* ====================================================================== */
  function toggleMic() {
    if (!currentTrack) return $('searchInput').focus();
    if (liveVoice) { emit('micStop'); return; }
    if (state === 'listening') { setState('thinking'); setThinkingStep('heard'); emit('micStop'); }
    else if (state === 'playing' || state === 'idle') { setState('listening'); emit('micStart'); }
  }
  function cancelMic() { if (liveVoice || state === 'listening') { setState('playing'); emit('micCancel'); } }

  function wire() {
    $('micBtn').addEventListener('click', toggleMic);
    $('talkAgain').addEventListener('click', () => { setMode('talk'); if (!liveVoice) toggleMic(); });
    $('seePicks').addEventListener('click', () => setMode('results'));
    $('backToListening').addEventListener('click', () => { setMode('talk'); $('micBtn').focus(); });
    $('resultsVoiceEnd').addEventListener('click', () => emit('micStop'));
    $('profileToggle').addEventListener('click', () => toggleProfile());
    $('profileClose').addEventListener('click', () => { toggleProfile(false); $('profileToggle').focus(); });
    $('refreshPicks').addEventListener('click', () => emit('refresh'));
    $('recapBtn').addEventListener('click', () => emit('endSession'));
    $('recapClose').addEventListener('click', hideRecap);
    $('bannerSignIn').addEventListener('click', (e) => { if ((handlers.signIn || []).length) { e.preventDefault(); emit('signIn'); } });

    document.addEventListener('keydown', (e) => {
      const t = e.target, typing = t.closest && t.closest('input, textarea, select, [contenteditable="true"]');
      if (e.key === 'Escape') {
        if (!$('recap').hidden) return hideRecap();
        if (!$('profilePanel').hidden) return toggleProfile(false);
        return cancelMic();
      }
      if (typing || e.repeat || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.code === 'Space' && !(t.closest && t.closest('button, a'))) { e.preventDefault(); toggleMic(); }
      if (FAKE.demo && e.shiftKey && e.key === 'E') { const k = ['mic', 'silence', 'down']; showToast(k[(demoErr++) % 3]); }
      if (FAKE.demo && e.shiftKey && e.key === 'B') setBanner($('banner').hidden);
    });
  }
  let demoErr = 0;

  /* ====================================================================== */
  /* Demo script (FAKE.demo) — shows every state without a backend          */
  /* ====================================================================== */
  function demo() {
    let profile = JSON.parse(JSON.stringify(FAKE.profile));
    const empty = { resonances: [], sources: { playlist: 1, artist: 1 }, exploration: 0.5, artists: { liked: [], rejected: [] }, mood: { history: [] } };
    renderProfile(empty);
    let spares = FAKE.spares.slice(), liked = 0;

    on('micStop', async () => {
      const turn = FAKE.turn;
      showUserWords(turn.resonance.listener_words);
      await sleep(900); setThinkingStep('why');
      await sleep(1300); setThinkingStep('search');
      await sleep(700);
      setState('speaking');
      await showReply(turn.reply, 7000);
      setState('playing');
      showUnderstood(turn, FAKE.voiceMood);
      setPicksLoading(true);
      await sleep(1600);
      renderPicks(FAKE.picks);
      renderProfile(profile);
    });

    const update = (p, kind) => {
      const t = ((p.reason || {}).themes || [])[0];
      if (kind === 'like') {
        liked++;
        if (t) { const r = profile.resonances.find((x) => x.theme === t.theme) || profile.resonances[0]; r.weight = clamp(r.weight + 0.5, 0, 3); profile.sources.playlist = clamp(profile.sources.playlist + 0.3, 0.1, 3); }
        else profile.sources.artist = clamp(profile.sources.artist + 0.3, 0.1, 3);
        if (!profile.artists.liked.includes(p.artist)) profile.artists.liked.push(p.artist);
        if (p.discovery) profile.exploration = clamp(profile.exploration + 0.1, 0, 1);
        profile.mood.history.push({ label: liked > 1 ? 'energetic' : 'lifting', energy: clamp(0.3 + liked * 0.2, 0, 1) });
      } else {
        if (!profile.artists.rejected.includes(p.artist)) profile.artists.rejected.push(p.artist);
        if (p.discovery) profile.exploration = clamp(profile.exploration - 0.08, 0, 1);
      }
      renderProfile(profile);
      const next = picks.filter((x) => x !== p);
      if (spares.length) next.push(spares.shift());
      return next;
    };
    on('like', (p) => update(p, 'like'));
    on('dislike', (p) => update(p, 'dislike'));
    on('refresh', () => { setPicksLoading(true); setTimeout(() => renderPicks(picks.slice().reverse()), 900); });
    on('endSession', () => showRecap({ ...FAKE.recap, stats: ['1 song talked about', `${liked} liked`, `${profile.artists.liked.length} artists you like`] }));
    on('micStart', () => { /* real code: start MediaRecorder + ui.attachAnalyser(analyserNode) */ });
  }

  /* ====================================================================== */
  /* HOOKS — call these from real code                                       */
  /* ====================================================================== */
  window.ui = {
    on, off,
    setState,                 // 'idle' | 'playing' | 'listening' | 'thinking' | 'speaking'
    setLiveVoice: (active) => {
      liveVoice = active;
      body.classList.toggle('live-voice', active);
      $('resultsVoice').hidden = !active;
    },
    setVoiceStatus,
    get showingPicks() { return body.classList.contains('mode-results'); },
    showPicks: () => { if (hasPicks) setMode('results'); },
    playerSnapshot,
    replayPreview: () => audio.replay(),
    pausePreview: () => { audio.node.pause(); audio.setPaused(true); },
    duckMusic: (duck) => audio.duck(duck),
    setVerdict,               // ('like' | 'dislike' | null) now-playing thumbs state
    setVoiceLevel,            // (0..1, bands[] 0..1) — call per animation frame while recording / speaking
    attachAnalyser,           // (AnalyserNode | null) — or let the orb read a Web Audio analyser itself
    setTrack,                 // ({title, artist, cover, preview})
    playVoiceTrack,
    showUserWords,            // (text) — the listener's transcript
    setThinkingStep,          // ('heard' | 'why' | 'search')
    showReply,                // (text, ms) → Promise, caption reveals word by word over ms
    showUnderstood,           // (chatTurn, voiceMood)
    setPicksLoading,          // (bool)
    clearDiscovery,
    renderPicks,              // (Pick[])
    renderProfile,            // (Profile)
    toggleProfile,            // (open?)
    showRecap, hideRecap,     // ({minutes, topResonance, aspectLine, moods[], discovery{title,artist,cover,note}, stats[]})
    showToast,                // ('mic' | 'silence' | 'down') or ({kind, title, body, action, onAction, ms})
    setBanner,                // (bool) not-signed-in banner
    setSearchProvider: (fn) => { searchProvider = fn; },   // async (query) → Track[]
    renderSuggestions,        // (Track[]) covers on the empty screen
    get state() { return state; },
    get track() { return currentTrack; }
  };

  /* ---------- boot ---------- */
  audio.init(); orb.init(); initSearch(); wire();
  if (FAKE.demo) { renderSuggestions(FAKE.suggestions); setBanner(!FAKE.signedIn); }
  setMode('empty'); setState('idle');
  if (FAKE.demo) demo();
})();
