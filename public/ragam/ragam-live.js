/* Ragam on Deezer: live wiring for the /ragam/ prototype.
 *
 * ragam.js owns the look (window.ui); this file connects it to the backend:
 *   search      GET  /catalog/search
 *   talk        Pipecat SmallWebRTC
 *   picks       GET  /recommendations
 *   learning    POST /feedback (listening and stated preferences), GET /profile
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
  const ASPECT_LINE = {lyrical: "It's the lyrics. Every time.", musical: "It's the sound that gets you.",
    emotional: "It's the feeling, every time."};

  let session = null;
  const talkedAbout = new Set();
  const liked = [];           // picks liked this session, for the recap
  const startedAt = Date.now();

  /* ---------- API ---------- */
  async function api(path, {method = 'GET', json, body, type, signal} = {}) {
    const headers = {};
    if (method !== 'GET') headers['X-CSRF-Token'] = session?.csrf || '';
    if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
    if (type) headers['Content-Type'] = type;
    const response = await fetch(path, {method, headers, body, signal, credentials: 'same-origin'});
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
    live_voice_unavailable: ['Voice is unavailable', 'You can keep listening and try voice again in a moment.'],
    live_voice_timeout: ['Voice took too long', 'Start voice again to continue.'],
    voice_busy: ['Voice is already in use', 'End the conversation in the other window first.'],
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
      source: t.reason?.blend || t.reason?.sounds_like ? 'related' : t.reason?.goes_with?.source === 'trackmix' ? 'mix'
        : t.reason?.suggested_artist ? 'artist' : 'playlist'};
  }
  function trackFields(t) {
    return {track_id: t.id && /^\d+$/.test(t.id) ? t.id : '', artist_id: t.artistId && /^\d+$/.test(t.artistId) ? t.artistId : '',
      track_title: t.title, artist: t.artist, source: t.source};
  }
  const moodLabel = (energy) => energy == null ? 'neutral' : energy < 0.38 ? 'calm' : energy > 0.62 ? 'energetic' : 'neutral';
  function toProfile(p) {
    return {
      resonances: (p.resonances || []).map((r) => ({theme: r.theme, aspect: r.aspect, weight: r.weight})),
      sources: {playlist: p.sources?.playlist ?? 1, artist: p.sources?.artist ?? 1},
      exploration: p.exploration ?? 0.5,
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
    const {track, heard, duration} = listening;
    listening = null;
    if (heard >= 1.5) feedback({type: 'play', ...trackFields(track), listened_ms: Math.round(heard * 1000), duration_ms: duration}).catch(() => {});
  }
  function startListen(track) { reportListen(); if (track?.preview) listening = {track, heard: 0, duration: 30000}; }
  player.addEventListener('timeupdate', () => {
    if (!listening) return;
    listening.heard = Math.max(listening.heard, player.currentTime);
    if (Number.isFinite(player.duration)) listening.duration = Math.round(player.duration * 1000);
  });
  player.addEventListener('ended', () => { if (listening) listening.heard = player.duration || listening.heard; reportListen(); });

  /* ---------- search and suggestions ---------- */
  ui.setSearchProvider(async (q, signal) => (await api('/catalog/search?q=' + encodeURIComponent(q), {signal})).tracks.slice(0, 6));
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

  /* ---------- live conversation ---------- */
  let openVoice;
  let conversation;
  let turnTimeout;
  let captionTimeout;
  let reply = '';
  let transcript = '';
  let voiceTurn = 0;

  function syncPlayer() {
    conversation?.sync();
  }

  const VOICE_ON_LEVEL = 0.5;  // music volume while the mic is open: less leaks into the mic

  function stopVoice() {
    const active = conversation;
    conversation = null;
    clearTimeout(turnTimeout);
    clearTimeout(captionTimeout);
    cancelPicksReveal();
    reply = '';
    $('caption').textContent = '';
    active?.close();
    ui.attachAnalyser(null);
    ui.setLiveVoice(false);
    ui.duckMusic(false);
    ui.setState('playing');
  }

  function waitForSpeech() {
    clearTimeout(turnTimeout);
    ui.attachAnalyser(null);
    ui.setState('playing');
    ui.duckMusic(conversation ? VOICE_ON_LEVEL : false);
    revealRequestedPicks();
    if (endAfterReply) finishSessionByVoice();
  }

  // "Can you end the session?": Ragam says goodbye, then the recap opens (as the End session button does).
  let endAfterReply = null;
  function finishSessionByVoice() {
    clearTimeout(endAfterReply);
    endAfterReply = null;
    $('recapBtn').click();
  }

  // Requested picks open after the reply, or after a bounded wait if audio completion is lost.
  // Other discovery updates stay in place, without a screen jump.
  let pendingReveal = null;  // {selection, timer}
  function requestPicksReveal() {
    clearTimeout(pendingReveal?.timer);
    pendingReveal = {selection, timer: setTimeout(() => revealRequestedPicks(true), 6000)};
  }
  function cancelPicksReveal() {
    clearTimeout(pendingReveal?.timer);
    pendingReveal = null;
  }
  // The listener already chose a view themselves: never pull them back to the picks.
  for (const id of ['seePicks', 'backToListening']) $(id)?.addEventListener('click', cancelPicksReveal);
  function revealRequestedPicks(force = false) {
    const reveal = pendingReveal;
    if (!reveal) return;
    if (reveal.selection !== selection || !discovery?.picks?.length || ui.state === 'listening') {
      cancelPicksReveal();
      return;
    }
    if (!force && ['thinking', 'speaking'].includes(ui.state)) return;
    cancelPicksReveal();
    ui.renderPicks(discovery.picks, false);
    ui.showPicks();
  }

  function voiceEvent(active, type, value) {
    if (active !== conversation) return;
    // Breadcrumbs for debugging in the browser console: event names and times only, never words.
    if (!['partial', 'reply'].includes(type)) console.info('[ragam voice]', new Date().toISOString().slice(11, 23), type);
    if (type === 'ready') {
      waitForSpeech();
    } else if (type === 'listening') {
      voiceTurn += 1;
      cancelPicksReveal();
      clearTimeout(turnTimeout);
      clearTimeout(captionTimeout);
      reply = transcript = '';
      ui.attachAnalyser(null);
      ui.duckMusic(true);
      ui.setState('listening');
    } else if (type === 'thinking') {
      clearTimeout(turnTimeout);
      ui.setState('thinking');
      ui.setThinkingStep('heard');
      if (transcript) ui.showUserWords(transcript);
      turnTimeout = setTimeout(() => {
        if (active !== conversation) return;
        ui.setVoiceStatus('Still working…');
        turnTimeout = setTimeout(() => {
          if (active !== conversation) return;
          // A turn that went nowhere (noise or music in the mic, a dropped transcript) must not hang up a
          // healthy connection: go back to listening. Real drops arrive as 'disconnected' or 'error'.
          console.info('[ragam voice] no reply for this turn, back to listening');
          waitForSpeech();
          ui.setVoiceStatus('I didn’t catch that. Say it again?');
        }, 10000);
      }, 4000);
    } else if (type === 'partial') {
      // Live words after what is already final in this turn.
      if (value && ui.state === 'listening') ui.showUserWords((transcript ? transcript + ' ' : '') + value + '…');
    } else if (type === 'transcript') {
      // A long sentence arrives in several final chunks: show the whole turn, not only the last chunk.
      transcript = transcript ? `${transcript} ${value}` : value;
      const track = ui.playerSnapshot().track;
      if (track) talkedAbout.add(track.id || track.title);
      ui.showUserWords(transcript);
      ui.setThinkingStep('why');
    } else if (type === 'speaking') {
      clearTimeout(turnTimeout);
      clearTimeout(captionTimeout);
      ui.duckMusic(true);
      ui.setState('speaking');
      ui.attachAnalyser(value);
    } else if (type === 'reply') {
      reply += value;
      // Formatting markers can be split across streamed chunks.
      $('caption').textContent = reply.replace(/\*{2,}|\*$/g, '').replace(
        /\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\s+(\d{4})\b/g,
        '$1 $2, $3',
      );
    } else if (type === 'drained') {
      waitForSpeech();
      clearTimeout(captionTimeout);
      if (reply) {
        captionTimeout = setTimeout(() => {
          reply = '';
          $('caption').textContent = '';
        }, 4000);
      }
    } else if (type === 'music-command') {
      const turn = voiceTurn;
      const current = () => conversation === active && turn === voiceTurn;
      musicCommand(value, current).then(
        (result) => active.musicResult(value.id, result),
        () => active.musicResult(value.id, {ok: false, error: 'reflection_unavailable'}),
      );
    } else if (type === 'disconnected' || type === 'error') {
      stopVoice();
      fail(new Error('live_voice_unavailable'));
    }
  }

  ui.on('micStart', async () => {
    if (!session?.liveVoice || !openVoice) {
      ui.setState('playing');
      return fail(new Error('live_voice_unavailable'));
    }
    if (!session.authenticated && !session.chatWithoutLogin) {
      ui.setState('playing');
      return fail(new Error('login_required'));
    }
    let active;
    try {
      active = openVoice({
        csrf: session.csrf, lang: ['en', 'fr', 'any'].includes(LANG) ? LANG : 'en',
        state: discoveryPlayerState, onEvent: (type, value) => voiceEvent(active, type, value),
      });
      conversation = active;
      ui.setLiveVoice(true);
      ui.setState('connecting');
      ui.duckMusic(false);
      turnTimeout = setTimeout(() => {
        if (conversation === active) voiceEvent(active, 'error');
      }, 12000);
      await active.start();
    } catch (error) {
      if (active && active !== conversation) return;
      stopVoice();
      fail(new Error(error?.status === 409 ? 'voice_busy' :
        ['NotAllowedError', 'NotFoundError'].includes(error?.name) ? 'mic_denied' : 'live_voice_unavailable'));
    }
  });
  ui.on('micStop', stopVoice);
  ui.on('micCancel', stopVoice);
  for (const event of ['playing', 'pause', 'ended', 'emptied', 'error']) player.addEventListener(event, syncPlayer);
  addEventListener('pagehide', stopVoice);

  /* ---------- picks ---------- */
  const played = new Set();
  const tracksById = new Map();
  let prefetched;
  let selection = 0;
  let discovery;
  let completedDiscovery;
  let advancing;

  // The listener's local moment, from their own clock: a soft signal for picks and for Ragam's replies.
  function listeningMoment(date = new Date()) {
    const hour = date.getHours();
    const daypart = hour >= 5 && hour < 12 ? 'morning' : hour < 17 && hour >= 12 ? 'afternoon'
      : hour < 22 && hour >= 17 ? 'evening' : 'late_night';
    const day = date.getDay();
    return {daypart, weekend: day === 0 || day === 6 || (day === 5 && hour >= 18), hour};
  }
  const MOMENT_LABEL = {morning: 'morning', afternoon: 'afternoon', evening: 'evening', late_night: 'late night'};
  const MOMENT_GREETING = {
    morning: 'Morning listening, next to Flow', afternoon: 'Afternoon listening, next to Flow',
    evening: 'Evening listening, next to Flow', late_night: 'Late-night listening, next to Flow',
  };
  function showMoment() {
    const {daypart, weekend} = listeningMoment();
    const eyebrow = document.querySelector('#empty .eyebrow');
    if (eyebrow) eyebrow.textContent = MOMENT_GREETING[daypart] + (weekend ? ' · weekend' : '');
  }

  function discoveryPlayerState() {
    const picks = discovery?.picks || [];
    const {daypart, weekend} = listeningMoment();
    return {...ui.playerSnapshot(), picks: picks.slice(0, 6).map(({id, title, artist}) => ({id, title, artist})),
      moment: {daypart, weekend}};
  }

  async function fetchPicks(track = ui.playerSnapshot().track, themes = [], artists = [], {matchThemes = false, similar = false, limit = 6, timeout = 9000} = {}) {
    // similar: "same vibe / same genre": stay in the playing song's genre instead of pushing discovery.
    const params = new URLSearchParams(similar
      ? {discover: '0', same_genre: '1', limit: String(limit), from_seed: '1', moment: listeningMoment().daypart}
      : {discover: '1', limit: String(limit), from_seed: '1', moment: listeningMoment().daypart});
    if (similar) matchThemes = false;
    const seed = track && trackFields(track).track_id;
    if (seed) params.set('seed', seed);
    for (const theme of themes) params.append('themes', theme);
    for (const artist of artists) params.append('artists', artist);
    const data = await api('/recommendations?' + params, {signal: AbortSignal.timeout(timeout)});
    const requested = new Set(themes.map((theme) => theme.trim().toLowerCase()));
    return data.tracks.map(fromRecommendation).filter((pick) => pick.preview && !played.has(pick.id) &&
      (!matchThemes || pick.reason.themes?.some(({theme}) => requested.has(theme.toLowerCase()))));
  }

  function prefetchPicks(track) {
    const pending = fetchPicks(track);
    prefetched = pending;
    pending.catch(() => { if (prefetched === pending) prefetched = null; });
    if (ui.showingPicks) queueDiscovery({}, pending);
  }

  function trackSelected(track, {prefetch = true} = {}) {
    noteDiscovery(track);
    startListen(track);
    played.add(String(track.id));
    tracksById.set(String(track.id), track);
    selection += 1;
    discovery = null;
    completedDiscovery = null;
    prefetched = null;
    syncPlayer();
    if (prefetch) prefetchPicks(track);
  }

  function advance(themes = [], current = () => true, {prefetch = true, similar = false} = {}) {
    if (advancing?.selection === selection) return advancing.result;
    const original = selection;
    const result = (async () => {
      try {
        const started = performance.now();
        const cached = !similar && !themes.length && (discovery?.ranking || prefetched);
        let picks = await (cached ||
          fetchPicks(undefined, themes, [], {matchThemes: themes.length > 0, similar}));
        if (selection !== original || !current()) return {ok: false, error: 'player_changed'};
        // A small prefetched pool can be exhausted. Refresh once with more candidates,
        // leaving time for playback acknowledgement within the voice tool's ten seconds.
        const elapsed = Math.ceil(performance.now() - started);
        if (cached && !picks.length && elapsed < 3000) {
          picks = await fetchPicks(undefined, themes, [], {limit: 20, timeout: 5000 - elapsed});
          if (selection !== original || !current()) return {ok: false, error: 'player_changed'};
        }
        for (const pick of picks) {
          const result = await playVoicePick(pick, current, {prefetch});
          if (result.ok || result.error === 'player_changed') return result;
        }
        return {ok: false, error: 'no_playable_recommendation'};
      } catch {
        return {ok: false, error: 'recommendations_unavailable'};
      }
    })();
    advancing = {selection: original, result};
    result.finally(() => { if (advancing?.result === result) advancing = null; });
    return result;
  }

  async function playVoicePick(pick, current, options) {
    const original = selection;
    const stillCurrent = () => selection === original && current();
    if (!stillCurrent()) return {ok: false, error: 'player_changed'};
    const started = await ui.playVoiceTrack(pick, stillCurrent);
    if (!stillCurrent()) return {ok: false, error: 'player_changed'};
    if (!started) return {ok: false, error: 'no_playable_recommendation'};
    trackSelected(pick, options);
    return {ok: true, track: ui.playerSnapshot().track};
  }

  function presentDiscovery() {
    if (!discovery || discovery.selection !== selection) return;
    if (discovery.turn) ui.showUnderstood(discovery.turn, discovery.mood, false);
    if (discovery.picks) ui.renderPicks(discovery.picks, false);
    else ui.setPicksLoading(true, false);
  }

  function queueDiscovery(result, ranking, current = () => true) {
    const pending = {...result, selection, ranking};
    discovery = pending;
    if (!result.picks) presentDiscovery();
    function canUseResults() {
      if (discovery !== pending) return false;
      if (current()) return true;
      discovery = completedDiscovery;
      ui.clearDiscovery();
      if (discovery) presentDiscovery();
      else if (ui.showingPicks) ui.renderPicks([], false);
      syncPlayer();
      return false;
    }
    return ranking.then(
      (picks) => {
        if (!canUseResults()) return [];
        pending.picks = picks;
        completedDiscovery = pending;
        syncPlayer();
        presentDiscovery();
        return picks;
      },
      () => {
        if (!canUseResults()) return [];
        pending.picks = [];
        completedDiscovery = pending;
        presentDiscovery();
        return [];
      },
    );
  }

  /* ---------- Loved Tracks on Deezer (Pipe favourites) ---------- */
  const loved = new Set();   // track ids saved to Loved Tracks this session
  let favoriteOps = null;    // add/remove mutations, discovered once from the schema
  const TYPE_REF = 'type { kind name ofType { kind name ofType { kind name ofType { kind name } } } }';
  const typeString = (t) => t.kind === 'NON_NULL' ? typeString(t.ofType) + '!' : t.kind === 'LIST' ? `[${typeString(t.ofType)}]` : t.name;
  const isList = (t) => !!t && (t.kind === 'LIST' || isList(t.ofType));
  const baseType = (t) => t?.ofType ? baseType(t.ofType) : t;
  async function favoriteOp(fields, pattern) {
    const field = fields.find((f) => pattern.test(f.name) && f.args.length);
    if (!field) return null;
    const arg = field.args.find((a) => /track|input/i.test(a.name)) || field.args[0];
    const select = ['SCALAR', 'ENUM'].includes(baseType(field.type)?.kind) ? '' : ' { __typename }';
    const query = `mutation Fav($v: ${typeString(arg.type)}) { ${field.name}(${arg.name}: $v)${select} }`;
    const argBase = baseType(arg.type);
    if (argBase.kind !== 'INPUT_OBJECT') return {query, field: field.name, value: (id) => isList(arg.type) ? [id] : id};
    const info = await pipe(`{ __type(name: "${argBase.name}") { inputFields { name ${TYPE_REF} } } }`);
    const inner = (info.__type?.inputFields || []).find((f) => /track/i.test(f.name));
    if (!inner) return null;
    return {query, field: field.name, value: (id) => ({[inner.name]: isList(inner.type) ? [id] : id})};
  }
  async function findFavoriteOps() {
    if (favoriteOps) return favoriteOps;
    const data = await pipe(`{ __schema { mutationType { fields { name args { name ${TYPE_REF} } ${TYPE_REF} } } } }`);
    const fields = data.__schema?.mutationType?.fields || [];
    const ops = {add: await favoriteOp(fields, /^addTracks?ToFavou?rites?$/i),
      remove: await favoriteOp(fields, /^(removeTracks?FromFavou?rites?|deleteTracks?FromFavou?rites?)$/i)};
    if (!ops.add) throw new Error('pipe_error');
    return (favoriteOps = ops);
  }
  async function setLoved(track, on) {
    const id = trackFields(track).track_id;
    if (!id || !session?.authenticated) return false;
    if (on === loved.has(id)) return true;
    try {
      const op = (await findFavoriteOps())[on ? 'add' : 'remove'];
      if (!op) return false;
      const data = await pipe(op.query, {v: op.value(id)});
      const saved = data?.[op.field];
      const typename = saved?.__typename || '';
      if (!saved || /error|fail/i.test(typename)) return false;
      if (on) loved.add(id); else loved.delete(id);
      return true;
    } catch { return false; }
  }

  const CHECK_ICON = 'M5 12.5l4.5 4.5L19 7.5';
  function confirmToast(title, body, extra = {}) {
    ui.showToast({kind: 'ok', icon: CHECK_ICON, title, body, action: '', ms: 4000, ...extra});
  }
  const isPlaying = (track) => ui.playerSnapshot().track?.id === String(track.id);

  // After a like is recorded (voice or button): remember it, save it to Loved Tracks, say so.
  async function afterLike(track) {
    noteDiscovery(track);
    if (!liked.some((p) => p.id === track.id)) liked.push(track);
    if (isPlaying(track)) ui.setVerdict('like');
    const saved = await setLoved(track, true);
    confirmToast(`Liked “${track.title}”`, saved ? 'Saved to your Loved Tracks on Deezer.' : 'Ragam will remember it.',
      saved ? {action: 'Undo', actionLabel: 'Remove from Deezer Loved Tracks', onAction: () => unlike(track), ms: 5000} : {});
  }
  async function unlike(track) {
    const index = liked.findIndex((p) => p.id === track.id);
    if (index >= 0) liked.splice(index, 1);
    if (isPlaying(track)) ui.setVerdict(null);
    await setLoved(track, false);
  }
  // After a dislike is recorded: forget any like, and say what happened to the music.
  async function afterDislike(track, replacement) {
    await unlike(track);
    if (isPlaying(track)) ui.setVerdict('dislike');
    const next = replacement?.ok ? replacement.track : null;
    confirmToast(next ? `Skipped “${track.title}”` : 'Noted: not for you',
      next ? `Now playing “${next.title}”.` : 'Ragam will steer away from songs like it.', next ? {
        action: 'Replay', ms: 5000, onAction: () => { ui.setTrack(track); trackSelected(track); }} : {});
  }

  // 👍 / 👎 on the song now playing.
  ui.on('heroLike', async (track) => {
    if (liked.some((p) => p.id === track.id)) return unlike(track);  // a second tap undoes the like
    if (listening?.track === track) reportListen();
    ui.setVerdict('like');
    try {
      const saved = await feedback({type: 'accept', ...trackFields(track), resonance_id: discovery?.resonanceId});
      ui.renderProfile(toProfile(saved.profile));
    } catch (error) { ui.setVerdict(null); return fail(error); }
    afterLike(track);
  });
  ui.on('heroDislike', async (track) => {
    if (listening?.track === track) reportListen();
    ui.setVerdict('dislike');
    try {
      const saved = await feedback({type: 'reject', ...trackFields(track)});
      ui.renderProfile(toProfile(saved.profile));
    } catch (error) { ui.setVerdict(null); return fail(error); }
    const replacement = await advance([], () => true, {prefetch: true});
    afterDislike(track, replacement);
  });

  async function reflect(command, current) {
    const heard = tracksById.get(command.track_id) || ui.playerSnapshot().track;
    const previous = tracksById.get(command.previous_id);
    const alternateId = command.pick_id !== command.track_id ? command.pick_id : null;
    const rejected = alternateId && discovery?.picks?.find((pick) => pick.id === alternateId);
    const rejectedPrevious = alternateId && String(previous?.id) === alternateId ? previous : null;
    if (alternateId && !rejected && !rejectedPrevious) {
      return {ok: false, error: 'player_changed'};
    }
    if (command.preferred && (!previous || previous.id === heard.id)) {
      return {ok: false, error: 'reflection_unavailable'};
    }
    const preferred = command.preferred === 'previous' ? previous : rejected || rejectedPrevious || heard;
    const other = command.preferred === 'previous' ? heard : previous;
    const word = command.listener_words;
    const theme = command.theme;
    const resonance = theme ? {
      id: command.id, theme, aspect: command.aspect || 'emotional', scope: command.scope || 'session',
      listener_words: word, track_id: String(preferred.id),
    } : null;
    const intent = command.sentiment === 'dislike' ?
      {themes: [], artists: []} : {themes: command.themes, artists: command.artists || []};
    const mood = Number.isFinite(command.energy) ? {label: moodLabel(command.energy), arousal: command.energy} : null;
    const sentiment = command.sentiment;
    const type = command.preferred ? 'compare' : sentiment === 'like' ? 'accept' :
      sentiment === 'dislike' ? 'reject' : resonance ? 'resonance' : 'refine';
    const original = selection;
    let replacement;
    if (type === 'reject' && !alternateId && !command.keep_playing) {
      ui.setVoiceStatus('Finding the next track…');
      replacement = await advance([], current, {prefetch: false});
      if (replacement.error === 'player_changed') return replacement;
      if (!replacement.ok && selection === original) ui.pausePreview();
    }
    try {
      const saved = await feedback({
        type, ...trackFields(preferred), other_track_id: command.preferred ? String(other.id) : null,
        other_artist_id: command.preferred ? trackFields(other).artist_id : null,
        resonance, intent, mood: mood ? {energy: mood.arousal} : null, note: word,
      });
      ui.renderProfile(toProfile(saved.profile));
    } catch {
      if (replacement?.ok) {
        prefetchPicks(ui.playerSnapshot().track);
        return {...replacement, feedback_saved: false};
      }
      return {ok: false, error: 'reflection_unavailable'};
    }
    // Same follow-up as the 👍/👎 buttons: Loved Tracks, highlighted button, a visible confirmation.
    if (type === 'accept') afterLike(preferred);
    if (type === 'reject') afterDislike(preferred, replacement);
    if (replacement?.ok && ui.playerSnapshot().track?.id === replacement.track.id) {
      prefetchPicks(replacement.track);
      return replacement;
    }
    if (selection !== original || !current()) return {ok: true, reflected: true};
    if (rejected) {
      const visible = discovery.picks.filter((pick) => pick.id !== rejected.id);
      queueDiscovery({...discovery, picks: visible}, fetchPicks(heard));
      presentDiscovery();
      syncPlayer();
      return {ok: true, reflected: true};
    }
    if (rejectedPrevious) return {ok: true, reflected: true};
    const turn = {
      resonance: resonance || {listener_words: word},
      preferences: {sentiment: command.preferred ? 'compare' : sentiment},
      comparison: command.preferred ? `You preferred “${preferred.title}” to “${other.title}”.` : '',
      search: intent,
    };
    queueDiscovery({turn, mood, resonanceId: resonance?.id}, fetchPicks(heard, intent.themes, intent.artists));
    return replacement || {ok: true, reflected: true};
  }

  // Listening together: songs between two or three people's tastes (blend.py), shown as picks
  // with their own "What I understood" card. The current song keeps playing.
  async function listenTogether(command, current) {
    const people = (Array.isArray(command.people) ? command.people : []).slice(0, 3);
    const original = selection;
    const ranking = api('/recommendations/blend?' + new URLSearchParams({people: JSON.stringify(people), limit: '6'}),
      {signal: AbortSignal.timeout(12000)})
      .then((data) => data.tracks.map(fromRecommendation).filter((pick) => pick.preview && !played.has(pick.id)));
    const label = (person) => person.name || 'you';
    const asked = {
      resonance: {theme: 'Listening together · ' + people.map(label).join(' & '), listener_words: command.listener_words || ''},
      preferences: {sentiment: 'neutral'},
      search: {themes: [], artists: people.flatMap((person) => person.artists || [])},
    };
    const picks = await queueDiscovery({turn: asked, mood: null}, ranking, current);
    if (selection !== original || !current()) return {ok: false, error: 'player_changed'};
    if (picks.length) requestPicksReveal();
    return {ok: Boolean(picks.length), tracks: picks.slice(0, 3).map(({id, title, artist}) => ({id, title, artist}))};
  }

  async function musicCommand(command, current) {
    const {action, themes, track_id: trackId} = command;
    const state = ui.playerSnapshot();
    if (!current() || state.track?.id !== trackId) return {ok: false, error: 'player_changed'};
    if (action === 'next') return advance(themes, current, {similar: command.similar === true});
    if (action === 'reflect') return reflect(command, current);
    if (action === 'blend') return listenTogether(command, current);
    if (action === 'end') {
      clearTimeout(endAfterReply);
      endAfterReply = setTimeout(finishSessionByVoice, 8000);  // in case the goodbye never plays
      return {ok: true, ended: true};
    }
    if (action === 'facts') {
      if (!/^\d+$/.test(trackId)) return {ok: false, error: 'catalog_failed'};
      try {
        const facts = await api('/catalog/track/' + trackId + (command.artist ? '?artist=1' : ''),
          {signal: AbortSignal.timeout(6000)});
        return current() ? {ok: true, facts} : {ok: false, error: 'player_changed'};
      } catch { return {ok: false, error: 'catalog_failed'}; }
    }
    if (action === 'play') {
      const catalogueTrack = command.catalogue_track;
      if (!catalogueTrack && (!command.pick_id || command.pick_id === trackId)) {
        const started = state.playback === 'playing' || await ui.replayPreview();
        return started ? {ok: true, track: ui.playerSnapshot().track} : {ok: false, error: 'no_playable_recommendation'};
      }
      const pick = catalogueTrack || discovery?.picks?.find((item) => item.id === command.pick_id);
      if (!pick) return {ok: false, error: 'no_playable_recommendation'};
      return playVoicePick(pick, current);
    }
    // A suggestion is a new turn: its own "What I understood" card (not the previous one), and
    // picks the listener has not been shown yet when there are enough of them.
    const original = selection;
    const shown = new Set((discovery?.picks || []).map((pick) => pick.id));
    const ranking = fetchPicks(undefined, themes, [], {similar: command.similar === true}).then((list) => {
      const fresh = list.filter((pick) => !shown.has(pick.id));
      return fresh.length >= 3 ? fresh : list;
    });
    const asked = {
      resonance: {theme: themes.length ? themes.join(' · ') : `More like “${state.track.title}”`,
        listener_words: command.listener_words || ''},
      preferences: {sentiment: 'neutral'},
      search: {themes, artists: []},
    };
    const picks = await queueDiscovery({turn: asked, mood: null}, ranking, current);
    if (selection !== original || !current()) return {ok: false, error: 'player_changed'};
    if (picks.length) requestPicksReveal();
    return {ok: Boolean(picks.length), tracks: picks.slice(0, 3).map(({id, title, artist}) => ({id, title, artist}))};
  }

  ui.on('track', trackSelected);
  ui.on('replay', startListen);
  ui.on('play', (pick) => {
    ui.setTrack(pick);
    trackSelected(pick);
  });
  ui.on('previewEnded', () => {
    syncPlayer();
    if (discovery) presentDiscovery();
    else queueDiscovery({}, prefetched || fetchPicks());
  });
  async function react(pick, type) {
    if (listening?.track === pick) reportListen();  // the listen first, then the verdict
    await feedback({type, ...trackFields(pick), resonance_id: discovery?.resonanceId});
    if (type === 'accept') afterLike(pick);
    else unlike(pick);
    refreshProfile();
    return queueDiscovery({...discovery}, fetchPicks());
  }
  // On failure, show the remaining cards again rather than leaving the loader up.
  const keepList = (e) => { fail(e); ui.setPicksLoading(false); return null; };
  ui.on('like', (pick) => react(pick, 'accept').catch(keepList));
  ui.on('dislike', (pick) => react(pick, 'reject').catch(keepList));
  ui.on('refresh', () => queueDiscovery({...discovery}, fetchPicks()));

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
    ctx.fillStyle = '#fff'; ctx.font = font(900, 84);
    let y = wrapText(ctx, `“${r.topResonance}”`, P, 400, W - 2 * P, 92, 2);
    if (r.aspectLine) { ctx.fillStyle = 'rgba(255,255,255,.75)'; ctx.font = font(700, 40); ctx.fillText(r.aspectLine, P, y + 10); y += 70; }

    label('My mood', y + 70);
    ctx.fillStyle = '#fff'; ctx.font = font(800, 48); ctx.fillText(r.moods.join('  →  '), P, y + 135);

    const d = r.discovery || {};
    label('Best discovery', y + 205);
    const cover = await loadImage(d.cover);
    const cy = y + 232, size = 140;
    if (cover) {
      ctx.save(); ctx.beginPath(); ctx.roundRect(P, cy, size, size, 28); ctx.clip();
      ctx.drawImage(cover, P, cy, size, size); ctx.restore();
    } else {
      ctx.fillStyle = 'rgba(255,255,255,.12)'; ctx.beginPath(); ctx.roundRect(P, cy, size, size, 28); ctx.fill();
    }
    ctx.fillStyle = '#fff'; ctx.font = font(900, 50);
    wrapText(ctx, d.title || '', P + size + 40, cy + 62, W - P * 2 - size - 40, 54, 1);
    ctx.fillStyle = 'rgba(255,255,255,.7)'; ctx.font = font(700, 32); ctx.fillText(d.note || '', P + size + 40, cy + 118);

    if (r.finds) {
      const tiles = [[r.finds.artists.length, 'new artists'], [r.finds.lesser, 'lesser-known'],
        [r.finds.loved, 'Loved Tracks'], [r.finds.genres, 'new genres']];
      const tw = (W - 2 * P - 3 * 20) / 4, ty = H - 232;
      label('My discoveries', ty - 26);
      tiles.forEach(([n, text], i) => {
        const x = P + i * (tw + 20);
        ctx.fillStyle = i === 0 ? 'rgba(162,56,255,.5)' : 'rgba(255,255,255,.12)';
        ctx.beginPath(); ctx.roundRect(x, ty, tw, 118, 24); ctx.fill();
        ctx.fillStyle = '#fff'; ctx.font = font(900, 52); ctx.fillText(String(n), x + 22, ty + 62);
        ctx.fillStyle = 'rgba(255,255,255,.8)'; ctx.font = font(700, 24); ctx.fillText(text, x + 22, ty + 99);
      });
    }
    ctx.fillStyle = 'rgba(255,255,255,.7)'; ctx.font = font(700, 32);
    ctx.fillText(r.stats.join('  ·  '), P, H - 58);
    return new Promise((resolve) => c.toBlob(resolve, 'image/png'));
  }
  function downloadCard(blob) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = 'ragam-recap.png';
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    ui.showToast({kind: 'silence', title: 'Card saved', body: 'ragam-recap.png is in your downloads.', action: '', ms: 4000});
  }
  const cardFailed = () => ui.showToast({kind: 'down', title: "Couldn't create the card", body: 'Try again.'});
  // Share: the phone or PC share sheet when available, otherwise a download.
  $('recapShare').addEventListener('click', async () => {
    if (!lastRecap) return;
    try {
      const blob = await drawRecapCard(lastRecap);
      const file = new File([blob], 'ragam-recap.png', {type: 'image/png'});
      if (navigator.canShare?.({files: [file]})) {
        await navigator.share({files: [file], title: 'What moves me · Ragam', text: `What moves me: “${lastRecap.topResonance}”`});
        return;
      }
      downloadCard(blob);
    } catch (error) {
      if (error?.name !== 'AbortError') cardFailed();
    }
  });
  // Download: always saves the PNG locally, on PC and mobile.
  $('recapDownload').addEventListener('click', async () => {
    if (!lastRecap) return;
    try { downloadCard(await drawRecapCard(lastRecap)); } catch { cardFailed(); }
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
  let savedPlaylistUrl = null;  // once saved, the button opens the playlist on Deezer
  $('recapPlaylist').addEventListener('click', async () => {
    if (savedPlaylistUrl) { window.open(savedPlaylistUrl, '_blank', 'noopener'); return; }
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
      savedPlaylistUrl = 'https://www.deezer.com/playlist/' + encodeURIComponent(playlistId);
      button.textContent = 'Open on Deezer ↗';
      button.disabled = false;
      button.title = `Saved “${title}” · open it on Deezer`;
      ui.showToast({kind: 'silence', title: `“${title}” is on your Deezer`, body: `${ids.length} track${ids.length > 1 ? 's' : ''} in a private playlist.`,
        action: 'Open', onAction: () => window.open(savedPlaylistUrl, '_blank', 'noopener'), ms: 8000});
      return;
    } catch (error) {
      button.textContent = label; button.disabled = false;
      if (error.message === 'pipe_error') ui.showToast({kind: 'down', title: "Deezer didn't accept the playlist", body: 'Your likes are still saved in Ragam.'});
      else fail(error);
    } finally {
      savingPlaylist = false;
    }
  });

  /* ---------- My discoveries (recap) ---------- */
  // Artists met through a Ragam pick (played or liked), not ones the listener searched or started with.
  const LESSER_KNOWN_FANS = 50000;  // same threshold as learning.py
  const metArtists = new Map();     // artist id -> {name, trackId}
  const ownArtists = new Set();
  const discoveryGenres = new Set();
  function noteDiscovery(track) {
    const id = String(track?.artistId || '');
    if (!id) return;
    if (!track.reason) { ownArtists.add(id); return; }
    if (!metArtists.has(id)) metArtists.set(id, {name: track.artist, trackId: String(track.id)});
    if (track.discovery) for (const genre of track.genres || []) discoveryGenres.add(genre);
  }
  async function discoveriesSummary() {
    const artists = [...metArtists].filter(([id]) => !ownArtists.has(id)).map(([, artist]) => artist);
    // Deezer fan counts decide "lesser-known"; an artist whose count can't be read is simply not counted.
    const facts = await Promise.allSettled(artists.slice(0, 10).map((artist) => /^\d+$/.test(artist.trackId)
      ? api(`/catalog/track/${artist.trackId}?artist=1`, {signal: AbortSignal.timeout(4000)})
      : Promise.reject(new Error('no id'))));
    const lesser = facts.filter((f) => f.status === 'fulfilled' && Number.isFinite(f.value?.artist_catalogue?.fans_on_deezer)
      && f.value.artist_catalogue.fans_on_deezer < LESSER_KNOWN_FANS).length;
    return {artists: artists.map((artist) => artist.name), lesser, loved: loved.size, genres: discoveryGenres.size};
  }

  ui.on('endSession', async () => {
    stopVoice();
    let profile = null;
    try { profile = await api('/profile'); } catch { /* recap from this page only */ }
    const top = (profile?.resonances || []).slice().sort((a, b) => b.weight - a.weight)[0];
    // The mood journey: consecutive repeats collapse ("calm → calm → energetic" reads "calm → energetic").
    const moods = (profile?.mood?.history || []).filter((h) => h.energy != null).map((h) => moodLabel(h.energy))
      .filter((mood, i, all) => i === 0 || mood !== all[i - 1]).slice(-3);
    const best = liked.find((p) => p.discovery) || liked[0];
    const finds = await discoveriesSummary();
    $('toast').replaceChildren();  // earlier action messages must not cover the card; new ones still show
    ui.showRecap(lastRecap = {
      finds,
      minutes: Math.max(1, Math.round((Date.now() - startedAt) / 60000)),
      topResonance: top?.theme || 'still listening',
      aspectLine: ASPECT_LINE[top?.aspect] || '',
      moods: moods.length ? moods : ['curious'],
      discovery: best ? {title: best.title, artist: best.artist, cover: best.cover, note: best.artist + (best.genres[0] ? ' · ' + best.genres[0] : '')}
        : {title: 'No likes yet', note: 'Like a pick to see it here'},
      stats: [`${talkedAbout.size} song${talkedAbout.size === 1 ? '' : 's'} talked about`, `${liked.length} liked`,
        `${played.size} song${played.size === 1 ? '' : 's'} played`],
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
  showMoment();  // only needs the device clock: no waiting for the network
  (async () => {
    try {
      session = await api('/api/session');
      ui.setBanner(!session.authenticated && !session.chatWithoutLogin);
      if (session.liveVoice) {
        try { ({openVoice} = await import('./ragam-voice.js')); } catch { /* music stays available */ }
      }
    } catch (error) { fail(error); }
    loadSuggestions();
    refreshProfile();
  })();
})();
