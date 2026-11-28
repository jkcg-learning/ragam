/* Ragam on Deezer: live wiring for the /ragam/ prototype.
 *
 * ragam.js owns the look (window.ui); this file connects it to the backend:
 *   search      GET  /catalog/search
 *   talk        WavRecorder -> POST /voice -> POST /chat -> POST /speak
 *   picks       GET  /recommendations
 *   learning    POST /feedback (resonance, mood, play, accept, reject), GET /profile
 * /ragam/?demo keeps the scripted demo from ragam.js and skips all of this.
 */
(() => {
  'use strict';
  if (new URLSearchParams(location.search).has('demo') || !window.ui) return;
  const ui = window.ui;
  const $ = (id) => document.getElementById(id);
  const LANG = new URLSearchParams(location.search).get('lang') || 'en';  // speech language: en, fr or any
  // Start screen: 5 random tracks from this pool on every visit. Songs people tend to have
  // feelings about, across genres, decades and languages.
  const SUGGESTION_POOL = [
    'Pink Floyd Time', 'Bon Iver Holocene', 'Tracy Chapman Fast Car', 'Serge Gainsbourg La Javanaise',
    'M83 Midnight City', 'Radiohead Exit Music', 'Daft Punk Something About Us', 'Stromae Formidable',
    'Édith Piaf Non je ne regrette rien', 'Jeff Buckley Hallelujah', 'Frank Ocean Pink + White',
    'Fleetwood Mac Landslide', 'Massive Attack Teardrop', 'Kendrick Lamar Alright', 'Nina Simone Feeling Good',
    'Christine and the Queens Tilted', 'The Cure Pictures of You', 'Sufjan Stevens Mystery of Love',
    'Air La femme d\'argent', 'Billie Eilish when the party\'s over', 'Joy Division Love Will Tear Us Apart',
    'Angèle Balance ton quoi', 'Johnny Cash Hurt', 'Tame Impala Let It Happen', 'Portishead Glory Box',
    'Arctic Monkeys 505', 'Yann Tiersen Comptine d\'un autre été', 'Coldplay Fix You', 'Lana Del Rey Video Games',
    'Phoebe Bridgers Motion Sickness', 'Jacques Brel Ne me quitte pas', 'The Weeknd Blinding Lights',
    'Khruangbin Maria También', 'Björk Jóga', 'Leonard Cohen Famous Blue Raincoat', 'PNL Au DD',
    'Mac Miller Good News', 'Fleet Foxes Helplessness Blues', 'Rosalía Malamente', 'Nick Drake Pink Moon',
  ];
  function pickSuggestions(n) {
    const pool = SUGGESTION_POOL.slice();
    for (let i = pool.length - 1; i > 0; i--) {  // Fisher–Yates shuffle
      const j = Math.floor(Math.random() * (i + 1));
      [pool[i], pool[j]] = [pool[j], pool[i]];
    }
    return pool.slice(0, n);
  }
  const VOICE_LABEL = {calme: 'calm', neutre: 'neutral', 'énergique': 'energetic'};
  const ASPECT_LINE = {lyrical: "It's the lyrics. Every time.", musical: "It's the sound that gets you.",
    emotional: "It's the feeling, every time."};

  let session = null;
  let recorder = null;
  let lastTurn = null;        // last /chat answer: resonance id and search terms for the next picks
  let talkedAbout = new Set();
  const liked = [];           // picks liked this session, for the recap
  const startedAt = Date.now();

  /* ---------- API ---------- */
  async function api(path, {method = 'GET', json, body, type} = {}) {
    const headers = {};
    if (method !== 'GET') headers['X-CSRF-Token'] = session?.csrf || '';
    if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
    if (type) headers['Content-Type'] = type;
    const response = await fetch(path, {method, headers, body, credentials: 'same-origin'});
    const isJson = (response.headers.get('Content-Type') || '').includes('json');
    const data = isJson ? await response.json() : await response.blob();
    if (!response.ok) throw new Error((isJson && data.error) || 'request_failed');
    return data;
  }
  function feedback(event) {
    const body = Object.fromEntries(Object.entries(event).filter(([, v]) => v !== '' && v != null));
    return api('/feedback', {method: 'POST', json: body});
  }

  /* ---------- errors -> toasts ---------- */
  const ERRORS = {
    llm_not_configured: ['The conversation is not set up', 'Add LLM_BASE_URL, LLM_API_KEY and LLM_MODEL to .env.'],
    llm_failed: ["I couldn't answer that one", 'Try saying it again.'],
    gradium_not_configured: ['Voice is not set up', 'Add GRADIUM_API_KEY to .env.'],
    stt_failed: ["I couldn't transcribe that", 'Try again, a little closer to the mic.'],
    audio_too_short: ['That was very short', 'Speak for at least a second.'],
    catalog_failed: ["Deezer's catalogue didn't answer", 'Try again in a moment.'],
    refresh_failed: ['Your Deezer session expired', 'Sign in again.'],
    forbidden: ['Your session expired', 'Reload the page.'],
  };
  function fail(error) {
    const code = error?.message;
    if (code === 'mic_denied') return ui.showToast('mic');
    if (code === 'stt_empty') return ui.showToast('silence');
    if (code === 'login_required') { ui.setBanner(true); return ui.showToast({kind: 'down', title: 'Sign in to Deezer first', body: 'Use the banner at the top.'}); }
    const [title, body] = ERRORS[code] || ['Ragam is having trouble right now', 'Your preview keeps playing. Try again in a moment.'];
    ui.showToast({kind: 'down', title, body});
  }

  /* ---------- shapes ---------- */
  function fromRecommendation(t) {
    return {id: String(t.id), title: t.title, artist: t.artist?.name || '', artistId: String(t.artist?.id || ''),
      genres: t.genres || [], cover: t.album?.cover || null, preview: t.preview || null,
      discovery: !!t.discovery, reason: t.reason || {themes: []},
      source: t.reason?.arm || (t.reason?.suggested_artist ? 'artist' : 'playlist')};
  }
  function trackFields(t) {
    return {track_id: t.id && /^\d+$/.test(t.id) ? t.id : '', artist_id: t.artistId && /^\d+$/.test(t.artistId) ? t.artistId : '',
      track_title: t.title, artist: t.artist, source: t.source, discovery: t.discovery || undefined};
  }
  const moodLabel = (energy) => energy == null ? 'neutral' : energy < 0.38 ? 'calm' : energy > 0.62 ? 'energetic' : 'neutral';
  function toProfile(p) {
    return {
      resonances: (p.resonances || []).map((r) => ({theme: r.theme, aspect: r.aspect, weight: r.weight})),
      sources: {playlist: p.sources?.playlist ?? 1, artist: p.sources?.artist ?? 1},
      exploration: p.exploration ?? 0.5,
      bandit: p.summary?.bandit || null,
      artists: p.artists || {liked: [], rejected: []},
      mood: {history: (p.mood?.history || []).filter((h) => h.energy != null)
        .map((h) => ({label: moodLabel(h.energy), energy: h.energy}))},
    };
  }
  async function refreshProfile() {
    try { ui.renderProfile(toProfile(await api('/profile'))); } catch { /* the panel keeps its last state */ }
  }

  /* ---------- preview listens -> implicit feedback ---------- */
  const player = $('previewAudio');
  let listening = null;  // {track, heard}
  function reportListen() {
    if (!listening) return;
    const {track, heard} = listening;
    listening = null;
    const duration = Math.round((player.duration || 30) * 1000);
    if (heard >= 1.5) feedback({type: 'play', ...trackFields(track), listened_ms: Math.round(heard * 1000), duration_ms: duration}).catch(() => {});
  }
  function startListen(track) { reportListen(); if (track?.preview) listening = {track, heard: 0}; }
  player.addEventListener('timeupdate', () => { if (listening) listening.heard = Math.max(listening.heard, player.currentTime); });
  player.addEventListener('ended', () => { if (listening) listening.heard = player.duration || listening.heard; reportListen(); });

  /* ---------- search and suggestions ---------- */
  ui.setSearchProvider(async (q) => (await api('/catalog/search?q=' + encodeURIComponent(q))).tracks.slice(0, 6));
  async function loadSuggestions() {
    // Ask for 7 so a missing or preview-less track never leaves a gap; show the first 5.
    const found = await Promise.all(pickSuggestions(7).map((q) =>
      api('/catalog/search?q=' + encodeURIComponent(q)).then((d) => {
        // The original artist's version, not a karaoke or cover version from another artist.
        const query = q.toLowerCase();
        return d.tracks.find((t) => t.preview && t.artist && query.startsWith(t.artist.toLowerCase())) || null;
      }).catch(() => null)));
    const list = found.filter(Boolean).slice(0, 5);
    if (list.length) ui.renderSuggestions(list);
  }

  ui.on('track', (track) => { startListen(track); });
  ui.on('play', (pick) => { startListen(pick); });

  /* ---------- talking ---------- */
  let audioCtx = null;
  function unlockAudio() {
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
    } catch { audioCtx = null; }
  }
  addEventListener('pointerdown', unlockAudio, {capture: true});
  addEventListener('keydown', unlockAudio, {capture: true});

  ui.on('micStart', async () => {
    reportListen();
    try {
      recorder = await WavRecorder.start();
    } catch {
      recorder = null;
      ui.setState('playing');
      return fail(new Error('mic_denied'));
    }
    if (ui.state !== 'listening') { recorder.stop(); recorder = null; return; }  // cancelled while the mic opened
    ui.attachAnalyser(recorder.analyser);
    recorder.timer = setTimeout(() => { if (ui.state === 'listening') $('micBtn').click(); }, 15000);
  });
  ui.on('micCancel', () => {
    if (!recorder) return;
    clearTimeout(recorder.timer);
    recorder.stop();
    recorder = null;
    ui.attachAnalyser(null);
  });
  ui.on('micStop', async () => {
    const active = recorder;
    recorder = null;
    if (!active) { ui.setState('playing'); return; }
    clearTimeout(active.timer);
    try {
      const wav = await active.stop();
      ui.attachAnalyser(null);
      const heard = await api('/voice?lang=' + encodeURIComponent(LANG), {method: 'POST', body: wav, type: 'audio/wav'});
      if (!heard.transcript) throw new Error('stt_empty');
      ui.showUserWords(heard.transcript);
      await converse(heard.transcript, heard.mood);
    } catch (error) {
      ui.attachAnalyser(null);
      ui.setState('playing');
      fail(error);
    }
  });

  async function converse(text, mood) {
    const track = ui.track;
    ui.setThinkingStep('why');
    const body = {text, track: {id: track.id, title: track.title, artist: track.artist}};
    if (mood && VOICE_LABEL[mood.label]) body.voice_mood = mood.label;
    const turn = await api('/chat', {method: 'POST', json: body});
    lastTurn = {resonanceId: turn.resonance?.id || null, search: turn.search};
    talkedAbout.add(track.id || track.title);
    ui.setThinkingStep('search');

    // Learning: what resonated, and the voice energy of a spoken turn.
    if (turn.resonance?.id) feedback({type: 'resonance', track_id: trackFields(track).track_id,
      resonance: {...turn.resonance, track_id: trackFields(track).track_id}}).catch(() => {});
    if (typeof mood?.arousal === 'number') feedback({type: 'mood', mood: {energy: mood.arousal}}).catch(() => {});

    const picks = fetchPicks();                                     // in parallel with the spoken reply
    const voice = api('/speak', {method: 'POST', json: {text: turn.reply.slice(0, 1000)}}).catch(() => null);
    ui.setState('speaking');
    await speak(turn.reply, await voice);
    ui.setState('playing');
    const voiceMood = mood && typeof mood.arousal === 'number' ? {label: VOICE_LABEL[mood.label] || 'neutral', arousal: mood.arousal} : null;
    ui.showUnderstood(turn, voiceMood || {label: 'typed', arousal: 0});
    ui.setPicksLoading(true);
    try { ui.renderPicks(await picks); } catch (error) { ui.renderPicks([]); fail(error); }
    refreshProfile();
  }

  async function speak(text, blob) {
    const words = text.split(/\s+/).filter(Boolean).length;
    if (!blob) return ui.showReply(text, words * 260);
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    // Route the voice through an analyser so the orb moves with it, only if the context runs
    // (a suspended context would silence the reply).
    let source = null, analyser = null;
    if (audioCtx && audioCtx.state === 'running') {
      try {
        source = audioCtx.createMediaElementSource(audio);
        analyser = audioCtx.createAnalyser();
        analyser.fftSize = 512;
        analyser.smoothingTimeConstant = 0.6;
        source.connect(analyser); analyser.connect(audioCtx.destination);
        ui.attachAnalyser(analyser);
      } catch { source = analyser = null; }
    }
    try {
      const started = new Promise((resolve) => { audio.onplaying = resolve; audio.onerror = resolve; });
      const ended = new Promise((resolve) => { audio.onended = resolve; audio.onerror = resolve; });
      const playing = audio.play().catch(() => null);
      await Promise.race([started, playing.then(() => null)]);
      const ms = Number.isFinite(audio.duration) ? audio.duration * 1000 * 0.92 : words * 260;
      await Promise.all([ui.showReply(text, ms), audio.paused ? null : ended]);
    } finally {
      ui.attachAnalyser(null);
      source?.disconnect(); analyser?.disconnect();
      URL.revokeObjectURL(url);
    }
  }

  /* ---------- picks ---------- */
  async function fetchPicks() {
    const params = new URLSearchParams({discover: '1', limit: '6'});
    const search = lastTurn?.search;
    if (search?.themes?.length) params.set('themes', search.themes.join(','));
    if (search?.artists?.length) params.set('artists', search.artists.join(','));
    const seed = ui.track && trackFields(ui.track).track_id;
    if (seed) params.set('seed', seed);
    const data = await api('/recommendations?' + params);
    return data.tracks.map(fromRecommendation);
  }
  async function react(pick, type) {
    if (listening?.track === pick) reportListen();  // the listen first, then the verdict
    await feedback({type, ...trackFields(pick), resonance_id: lastTurn?.resonanceId});
    if (type === 'accept') liked.push(pick);
    refreshProfile();
    ui.setPicksLoading(true);
    try { return await fetchPicks(); } catch (error) { fail(error); return []; }
  }
  // On failure, show the remaining cards again rather than leaving the loader up.
  const keepList = (e) => { fail(e); ui.setPicksLoading(false); return null; };
  ui.on('like', (pick) => react(pick, 'accept').catch(keepList));
  ui.on('dislike', (pick) => react(pick, 'reject').catch(keepList));
  ui.on('refresh', async () => {
    ui.setPicksLoading(true);
    try { ui.renderPicks(await fetchPicks()); } catch (error) { ui.renderPicks([]); fail(error); }
  });

  /* ---------- recap ---------- */
  let lastRecap = null;

  // Share card: draw the recap as a 1080×1350 image, then share it (phones) or download it.
  function loadImage(url) {
    return new Promise((resolve) => {
      if (!url) return resolve(null);
      const img = new Image();
      img.crossOrigin = 'anonymous';  // without CORS the canvas could not be exported, so skip the cover then
      img.onload = () => resolve(img);
      img.onerror = () => resolve(null);
      img.src = url;
    });
  }
  function wrapText(ctx, text, x, y, maxWidth, lineHeight, maxLines) {
    const words = String(text).split(/\s+/);
    let line = '', lines = 0;
    for (const word of words) {
      const test = line ? line + ' ' + word : word;
      if (ctx.measureText(test).width > maxWidth && line) {
        ctx.fillText(line, x, y); y += lineHeight; line = word;
        if (++lines >= maxLines - 1) break;
      } else line = test;
    }
    ctx.fillText(line, x, y);
    return y + lineHeight;
  }
  async function drawRecapCard(r) {
    await document.fonts?.ready;
    const W = 1080, H = 1350, c = document.createElement('canvas');
    c.width = W; c.height = H;
    const ctx = c.getContext('2d');
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, '#5b1aa8'); bg.addColorStop(0.45, '#2a0f55'); bg.addColorStop(1, '#0b0a0f');
    ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
    const glow = ctx.createRadialGradient(W * 0.8, H * 0.15, 0, W * 0.8, H * 0.15, 600);
    glow.addColorStop(0, 'rgba(201,139,255,.55)'); glow.addColorStop(1, 'rgba(162,56,255,0)');
    ctx.fillStyle = glow; ctx.fillRect(0, 0, W, H);
    const font = (weight, size) => `${weight} ${size}px Figtree, system-ui, sans-serif`;
    const P = 90;
    ctx.fillStyle = '#fff'; ctx.font = font(900, 52); ctx.fillText('Ragam', P, 140);
    ctx.fillStyle = 'rgba(255,255,255,.6)'; ctx.font = font(700, 30); ctx.fillText('on Deezer', P + 190, 138);

    const label = (text, y) => { ctx.fillStyle = '#d9b3ff'; ctx.font = font(800, 28); ctx.fillText(text.toUpperCase(), P, y); };
    label('What moves me', 300);
    ctx.fillStyle = '#fff'; ctx.font = font(900, 92);
    let y = wrapText(ctx, `“${r.topResonance}”`, P, 400, W - 2 * P, 100, 3);
    if (r.aspectLine) { ctx.fillStyle = 'rgba(255,255,255,.75)'; ctx.font = font(700, 40); ctx.fillText(r.aspectLine, P, y + 10); y += 70; }

    label('My mood', y + 70);
    ctx.fillStyle = '#fff'; ctx.font = font(800, 48); ctx.fillText(r.moods.join('  →  '), P, y + 135);

    const d = r.discovery || {};
    label('Best discovery', y + 250);
    const cover = await loadImage(d.cover);
    const cy = y + 285, size = 200;
    if (cover) {
      ctx.save(); ctx.beginPath(); ctx.roundRect(P, cy, size, size, 28); ctx.clip();
      ctx.drawImage(cover, P, cy, size, size); ctx.restore();
    } else {
      ctx.fillStyle = 'rgba(255,255,255,.12)'; ctx.beginPath(); ctx.roundRect(P, cy, size, size, 28); ctx.fill();
    }
    ctx.fillStyle = '#fff'; ctx.font = font(900, 50);
    wrapText(ctx, d.title || '', P + size + 40, cy + 80, W - P * 2 - size - 40, 56, 2);
    ctx.fillStyle = 'rgba(255,255,255,.7)'; ctx.font = font(700, 34); ctx.fillText(d.note || '', P + size + 40, cy + 185);

    ctx.fillStyle = 'rgba(255,255,255,.7)'; ctx.font = font(700, 32);
    ctx.fillText(r.stats.join('  ·  '), P, H - 110);
    return new Promise((resolve) => c.toBlob(resolve, 'image/png'));
  }
  $('recapShare').addEventListener('click', async () => {
    if (!lastRecap) return;
    try {
      const blob = await drawRecapCard(lastRecap);
      const file = new File([blob], 'ragam-recap.png', {type: 'image/png'});
      if (navigator.canShare?.({files: [file]})) {
        await navigator.share({files: [file], title: 'What moves me · Ragam', text: `What moves me: “${lastRecap.topResonance}”`});
        return;
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = 'ragam-recap.png';
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      ui.showToast({kind: 'silence', title: 'Card saved', body: 'ragam-recap.png is in your downloads.', action: '', ms: 4000});
    } catch (error) {
      if (error?.name !== 'AbortError') ui.showToast({kind: 'down', title: "Couldn't create the card", body: 'Try again.'});
    }
  });

  // Save likes as a playlist on the signed-in Deezer account (Pipe GraphQL through /api/pipe).
  async function pipe(query, variables) {
    const result = await api('/api/pipe', {method: 'POST', json: {query, variables}});
    if (result.errors?.length) throw new Error('pipe_error');
    return result.data;
  }
  let playlistField = null;  // the field of PlaylistCreateMutationOutput that holds the new playlist
  async function findPlaylistField() {
    if (playlistField) return playlistField;
    const data = await pipe('{ __type(name: "PlaylistCreateMutationOutput") { fields { name type { name kind ofType { name kind } } } } }');
    const fields = data.__type?.fields || [];
    const isPlaylist = (f) => [f.type?.name, f.type?.ofType?.name].includes('Playlist');
    playlistField = (fields.find(isPlaylist) || fields.find((f) => /playlist/i.test(f.name)))?.name;
    if (!playlistField) throw new Error('pipe_error');
    return playlistField;
  }
  let savingPlaylist = false;
  $('recapPlaylist').addEventListener('click', async () => {
    if (savingPlaylist) return;
    const ids = [...new Set(liked.map((p) => p.id).filter((id) => /^\d+$/.test(id)))];
    if (!ids.length) return ui.showToast({kind: 'silence', title: 'No likes yet', body: 'Give a pick a 👍 first, then save.', action: '', ms: 4000});
    if (!session?.authenticated) return fail(new Error('login_required'));
    savingPlaylist = true;
    const button = $('recapPlaylist');
    const label = button.textContent;
    button.textContent = 'Saving…'; button.disabled = true;
    try {
      const field = await findPlaylistField();
      const title = ('Ragam · ' + (lastRecap?.topResonance || 'my discoveries')).slice(0, 100);
      const created = await pipe(`mutation Create($input: PlaylistCreateMutationInput!) {
        createPlaylist(input: $input) { ${field} { id } } }`,
        {input: {title, description: 'Tracks I liked in a Ragam session.', isPrivate: true, isCollaborative: false}});
      const playlistId = created.createPlaylist?.[field]?.id;
      if (!playlistId) throw new Error('pipe_error');
      const added = await pipe(`mutation Add($input: PlaylistAddTracksMutationInput!) {
        addTracksToPlaylist(input: $input) { __typename } }`, {input: {playlistId: String(playlistId), trackIds: ids}});
      if (/error|fail/i.test(added.addTracksToPlaylist?.__typename || '')) throw new Error('pipe_error');
      button.textContent = 'Saved to Deezer ✓';
      ui.showToast({kind: 'silence', title: `“${title}” is on your Deezer`, body: `${ids.length} track${ids.length > 1 ? 's' : ''} in a private playlist.`,
        action: 'Open', onAction: () => window.open('https://www.deezer.com/playlist/' + encodeURIComponent(playlistId), '_blank', 'noopener'), ms: 8000});
      return;
    } catch (error) {
      button.textContent = label; button.disabled = false;
      if (error.message === 'pipe_error') ui.showToast({kind: 'down', title: "Deezer didn't accept the playlist", body: 'Your likes are still saved in Ragam.'});
      else fail(error);
    } finally {
      savingPlaylist = false;
    }
  });

  ui.on('endSession', async () => {
    let profile = null;
    try { profile = await api('/profile'); } catch { /* recap from this page only */ }
    const top = (profile?.resonances || []).slice().sort((a, b) => b.weight - a.weight)[0];
    const moods = (profile?.mood?.history || []).filter((h) => h.energy != null).slice(-3).map((h) => moodLabel(h.energy));
    const best = liked.find((p) => p.discovery) || liked[0];
    const genres = new Set(liked.filter((p) => p.discovery).flatMap((p) => p.genres));
    ui.showRecap(lastRecap = {
      minutes: Math.max(1, Math.round((Date.now() - startedAt) / 60000)),
      topResonance: top?.theme || 'still listening',
      aspectLine: ASPECT_LINE[top?.aspect] || '',
      moods: moods.length ? moods : ['curious'],
      discovery: best ? {title: best.title, artist: best.artist, cover: best.cover, note: best.artist + (best.genres[0] ? ' · ' + best.genres[0] : '')}
        : {title: 'No likes yet', note: 'Like a pick to see it here'},
      stats: [`${talkedAbout.size} song${talkedAbout.size === 1 ? '' : 's'} talked about`, `${liked.length} liked`,
        `${genres.size} new genre${genres.size === 1 ? '' : 's'}`],
    });
  });

  /* ---------- sign in: /login is a CSRF-protected POST ---------- */
  ui.on('signIn', () => {
    const form = document.createElement('form');
    form.method = 'post'; form.action = '/login';
    const csrf = document.createElement('input');
    csrf.type = 'hidden'; csrf.name = 'csrf'; csrf.value = session?.csrf || '';
    form.append(csrf); document.body.append(form); form.submit();
  });

  /* ---------- boot ---------- */
  (async () => {
    try {
      session = await api('/api/session');
      ui.setBanner(!session.authenticated && !session.chatWithoutLogin);
      if (!session.llmReady) fail(new Error('llm_not_configured'));
      else if (!session.voiceReady) fail(new Error('gradium_not_configured'));
    } catch (error) { fail(error); }
    loadSuggestions();
    refreshProfile();
  })();
})();
