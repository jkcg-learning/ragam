'use strict';
// Ragam demo page: pick a track -> talk (wav.js -> /voice) -> /chat -> /recommendations, with /speak and /feedback.
// Works without the Deezer player SDK: it plays the 30 s previews the catalogue returns.
const $ = id => document.getElementById(id);
const player = $('player');
let session = null;
let current = null;          // {id, title, artist, artistId, cover, preview}
let seedGenres = [];         // genres of the track being discussed, from /recommendations
let recorder = null;
let busy = false;
let previewOwner = null;     // 'now' or a recommendation id
let lastSearch = null;       // last /chat search, to label corrected names

/* Inline SVG icons (stroke = currentColor), no external assets. */
const ICONS = {
  play: ['M7 4.5v15l12-7.5z'],
  pause: ['M8 5v14', 'M16 5v14'],
  mic: ['M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z', 'M5 11a7 7 0 0 0 14 0', 'M12 18v3'],
  stop: ['M7 7h10v10H7z'],
  send: ['M22 2 11 13', 'M22 2 15 22l-4-9-9-4z'],
  search: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', 'M21 21l-4.35-4.35'],
  up: ['M7 10v11', 'M15 5.9 14 10h5.8a2 2 0 0 1 1.9 2.6l-2.3 8a2 2 0 0 1-1.9 1.4H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.8a2 2 0 0 0 1.8-1.1L12 2a3.1 3.1 0 0 1 3 3.9z'],
  down: ['M17 14V3', 'M9 18.1 10 14H4.2a2 2 0 0 1-1.9-2.6l2.3-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.8a2 2 0 0 0-1.8 1.1L12 22a3.1 3.1 0 0 1-3-3.9z'],
  chat: ['M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.4A8 8 0 1 1 21 12z'],
  dot: ['M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z'],
  ring: ['M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z'],
};
function icon(name, size = 20) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  for (const [k, v] of Object.entries({viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor',
    'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: 'icon'})) svg.setAttribute(k, v);
  for (const d of ICONS[name]) {
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', d);
    svg.append(path);
  }
  if (name === 'play' || name === 'dot') svg.setAttribute('fill', 'currentColor');
  return svg;
}
function iconButton(name, label, text) {
  const button = el('button');
  button.type = 'button';
  button.setAttribute('aria-label', label);
  button.title = label;
  button.append(icon(name, 16));
  if (text) button.append(el('span', '', text));
  return button;
}
function setIcon(node, name, size) { node.replaceChildren(icon(name, size)); }

const MESSAGES = {
  llm_not_configured: 'Conversation is not set up: add LLM_BASE_URL, LLM_API_KEY and LLM_MODEL to .env.',
  llm_failed: 'The companion could not answer. Try again.',
  login_required: 'Sign in to Deezer on the home page, or set DEV_NO_AUTH=1 for local tests.',
  refresh_failed: 'Your Deezer session expired. Sign in again.',
  gradium_not_configured: 'Voice is not set up: add GRADIUM_API_KEY to .env.',
  stt_failed: 'Transcription failed. Try again or type instead.',
  tts_failed: 'The spoken reply failed. The text is still shown.',
  audio_too_short: 'Too short: speak for at least a second.',
  audio_too_long: 'Too long: 60 seconds at most.',
  catalog_failed: 'The Deezer catalogue did not answer. Try again.',
  mic_denied: 'The microphone is blocked: allow it in your browser.',
  stt_empty: 'I did not hear anything. Move closer to the mic.',
  preview_failed: 'This preview cannot be played.',
  forbidden: 'Session expired: reload the page.',
};
const ASPECTS = {lyrical: 'the lyrics', musical: 'the music', emotional: 'the emotion'};
const SCOPES = {lasting: 'lasting taste', session: 'right now'};
const SENTIMENTS = {like: ['you like it', 'like'], dislike: ['not for you', 'dislike'], mixed: ['mixed feelings', '']};
const VOICE_LABELS = {calme: 'calm', neutre: 'neutral', 'énergique': 'energetic'};

function toast(error) {
  const box = $('toast');
  box.textContent = MESSAGES[error?.message] || 'Something went wrong. Try again.';
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { box.hidden = true; }, 5000);
}

async function api(path, {method = 'GET', json, body, type} = {}) {
  const headers = {};
  if (method !== 'GET') headers['X-CSRF-Token'] = session.csrf;
  if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
  if (type) headers['Content-Type'] = type;
  const response = await fetch(path, {method, headers, body, credentials: 'same-origin'});
  const isJson = (response.headers.get('Content-Type') || '').includes('json');
  const data = isJson ? await response.json() : await response.blob();
  if (!response.ok) throw new Error((isJson && data.error) || 'request_failed');
  return data;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/* Session and service status */
async function loadSession() {
  session = await api('/api/session');
  const pills = [
    ['Voice', session.voiceReady],
    ['Conversation', session.llmReady],
    ['Goes-with data', !!session.goesWith],
    [session.authenticated ? 'Deezer connected' : session.chatWithoutLogin ? 'Test mode, no sign-in' : 'Deezer not connected',
      session.authenticated || session.chatWithoutLogin],
  ];
  $('pills').replaceChildren(...pills.map(([label, ok]) => {
    const li = el('li', ok ? 'ok' : 'off');
    li.append(icon(ok ? 'dot' : 'ring', 12), el('span', '', label));
    return li;
  }));
  const problems = [];
  if (!session.llmReady) problems.push(MESSAGES.llm_not_configured);
  if (!session.authenticated && !session.chatWithoutLogin) problems.push(MESSAGES.login_required);
  if (!session.voiceReady) problems.push(MESSAGES.gradium_not_configured);
  $('banner').textContent = problems.join(' ');
  $('banner').hidden = !problems.length;
}

/* Track search and now playing */
$('search-form').addEventListener('submit', async event => {
  event.preventDefault();
  const q = $('search-input').value.trim();
  if (!q) return;
  try {
    const data = await api('/catalog/search?q=' + encodeURIComponent(q));
    $('search-results').replaceChildren(...data.tracks.slice(0, 6).map(track => {
      const li = el('li');
      const button = el('button');
      button.type = 'button';
      const img = el('img'); img.alt = ''; if (track.cover) img.src = track.cover;
      const text = el('span', '', track.title);
      text.append(el('small', '', track.artist));
      button.append(img, text);
      button.onclick = () => { setCurrent(track); $('search-results').replaceChildren(); $('search-input').value = ''; };
      li.append(button);
      return li;
    }));
    if (!data.tracks.length) $('search-results').replaceChildren(el('li', 'placeholder', 'No track found.'));
  } catch (error) { toast(error); }
});

function setCurrent(track) {
  current = track;
  seedGenres = [];
  $('now-empty').hidden = true;
  $('now-track').hidden = false;
  $('now-title').textContent = track.title;
  $('now-artist').textContent = track.artist;
  if (track.cover) $('now-cover').src = track.cover; else $('now-cover').removeAttribute('src');
  $('now-play').disabled = !track.preview;
  stopPreview();
  setMicState('idle');
}

/* Learning: every signal goes to Prathmesh's POST /feedback (learning.py), which also updates
   session.profile, the scores /recommendations reads. Fire-and-forget except for thumbs. */
let previewTrack = null;     // track whose preview is playing, for the implicit play event
function trackFields(track) {
  return {track_id: String(track.id), artist_id: String(track.artistId || ''), track_title: track.title,
    artist: track.artist, source: track.source, discovery: track.discovery || undefined};
}
function feedback(event) {
  const body = Object.fromEntries(Object.entries(event).filter(([, v]) => v !== '' && v !== undefined && v !== null));
  return api('/feedback', {method: 'POST', json: body});
}
function reportPreview() {
  // Implicit reward: a preview stopped before 30 s counts as a skip, a full one as a listen.
  if (!previewTrack || !player.currentTime) return;
  const listened = Math.round(player.currentTime * 1000);
  const duration = Math.round((player.duration || 30) * 1000);
  if (listened >= 1500) feedback({type: 'play', ...trackFields(previewTrack), listened_ms: listened, duration_ms: duration}).catch(() => {});
  previewTrack = null;
}

/* Shared preview player */
function stopPreview() {
  reportPreview();
  player.pause();
  previewOwner = null;
  setIcon($('now-play'), 'play');
  $('now-play').setAttribute('aria-label', 'Play preview');
  $('now-progress').style.width = '0';
  document.querySelectorAll('.pick-actions .playing').forEach(b => {
    b.classList.remove('playing');
    b.replaceChildren(icon('play', 16), el('span', '', 'Preview'));
  });
}

function playPreview(url, owner, button, track) {
  if (previewOwner === owner && !player.paused) { stopPreview(); return; }
  stopPreview();
  player.src = url;
  previewOwner = owner;
  previewTrack = track || null;
  player.play().catch(() => toast(new Error('preview_failed')));
  if (owner === 'now') {
    setIcon($('now-play'), 'pause');
    $('now-play').setAttribute('aria-label', 'Pause preview');
  } else if (button) {
    button.classList.add('playing');
    button.replaceChildren(icon('pause', 16), el('span', '', 'Pause'));
  }
}

$('now-play').onclick = () => current?.preview && playPreview(current.preview, 'now', null, current);
player.addEventListener('timeupdate', () => {
  if (previewOwner === 'now' && player.duration) $('now-progress').style.width = (100 * player.currentTime / player.duration) + '%';
});
player.addEventListener('ended', stopPreview);

/* Mic and composer */
const MIC_STATES = {
  idle: 'Tap and talk about this track.',
  recording: 'Listening… tap again to send.',
  transcribing: 'Transcribing…',
  thinking: 'Thinking…',
  speaking: 'Answering…',
};
function setMicState(state) {
  const mic = $('mic');
  mic.classList.toggle('recording', state === 'recording');
  mic.classList.toggle('busy', ['transcribing', 'thinking', 'speaking'].includes(state));
  setIcon(mic, state === 'recording' ? 'stop' : 'mic', 34);
  busy = !['idle', 'recording'].includes(state);
  const ready = !!current && !busy;
  mic.disabled = !current || busy || !session?.voiceReady;
  mic.setAttribute('aria-label', state === 'recording' ? 'Send' : 'Talk');
  $('text-input').disabled = !ready || state === 'recording';
  $('text-send').disabled = !ready || state === 'recording';
  $('mic-state').textContent = current ? MIC_STATES[state] : 'Pick a track first.';
}

$('mic').onclick = async () => {
  if (!recorder) {
    try { recorder = await WavRecorder.start(); } catch { toast(new Error('mic_denied')); return; }
    stopPreview();
    setMicState('recording');
    recorder.timer = setTimeout(() => $('mic').click(), 15000);
    return;
  }
  const active = recorder;
  recorder = null;
  clearTimeout(active.timer);
  setMicState('transcribing');
  try {
    const wav = await active.stop();
    const lang = encodeURIComponent($('speech-lang').value);
    const data = await api('/voice?lang=' + lang, {method: 'POST', body: wav, type: 'audio/wav'});
    if (!data.transcript) throw new Error('stt_empty');
    await converse(data.transcript, data.mood);
  } catch (error) {
    toast(error);
  } finally { setMicState('idle'); }
};

$('text-form').addEventListener('submit', async event => {
  event.preventDefault();
  const text = $('text-input').value.trim();
  if (!text || busy) return;
  $('text-input').value = '';
  try { await converse(text, null); } catch (error) { toast(error); } finally { setMicState('idle'); }
});

function addBubble(role, text) {
  const thread = $('thread');
  thread.querySelector('.placeholder')?.remove();
  const bubble = el('p', 'bubble ' + role, text);
  thread.append(bubble);
  thread.scrollTop = thread.scrollHeight;
  return bubble;
}

/* One conversation turn */
async function converse(text, mood) {
  addBubble('user', text);
  const thinking = addBubble('assistant thinking', 'Thinking');
  setMicState('thinking');
  const body = {text, track: {id: current.id, title: current.title, artist: current.artist}};
  if (mood && ['calme', 'neutre', 'énergique'].includes(mood.label)) body.voice_mood = mood.label;
  let data;
  try {
    data = await api('/chat', {method: 'POST', json: body});
  } catch (error) {
    thinking.remove();
    throw error;
  }
  thinking.className = 'bubble assistant';
  thinking.textContent = data.reply;
  lastSearch = data.search;
  showUnderstood(data, mood);
  // Teach the long-term profile what resonated, and the voice energy when the turn was spoken.
  if (data.resonance?.id) {
    feedback({type: 'resonance', track_id: current.id, resonance: {...data.resonance, track_id: current.id}}).catch(() => {});
  }
  if (typeof mood?.arousal === 'number') feedback({type: 'mood', mood: {energy: mood.arousal}}).catch(() => {});
  const picks = loadPicks({themes: data.search.themes, artists: data.search.artists});
  if ($('voice-reply').checked) {
    setMicState('speaking');
    await speak(data.reply).catch(toast);
  }
  await picks;
}

async function speak(text) {
  const blob = await api('/speak', {method: 'POST', json: {text: text.slice(0, 1000)}});
  stopPreview();
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  await new Promise(resolve => {
    audio.onended = audio.onerror = resolve;
    audio.play().catch(resolve);
  });
  URL.revokeObjectURL(url);
}

/* "What I understood" */
function showUnderstood(data, mood) {
  $('understood-empty').hidden = true;
  $('understood').hidden = false;
  const res = data.resonance || {};
  $('resonance').textContent = res.theme ? '“' + res.theme + '”' : '';
  $('listener-words').textContent = res.listener_words ? 'Your words: ' + res.listener_words : '';
  const facets = [];
  if (ASPECTS[res.aspect]) facets.push(el('span', 'chip', 'What moves you: ' + ASPECTS[res.aspect]));
  if (SCOPES[res.scope]) facets.push(el('span', 'chip', SCOPES[res.scope]));
  const sentiment = SENTIMENTS[data.preferences?.sentiment];
  if (sentiment) facets.push(el('span', 'chip ' + sentiment[1], sentiment[0]));
  if (data.preferences?.mood) facets.push(el('span', 'chip', 'mood: ' + data.preferences.mood));
  $('facets').replaceChildren(...facets);
  const arousal = mood?.arousal;
  $('energy').style.width = typeof arousal === 'number' ? Math.round(arousal * 100) + '%' : '0';
  $('energy-label').textContent = typeof arousal === 'number' ? (VOICE_LABELS[mood.label] || mood.label) : 'typed message';
  renderTerms(data.search, []);
}

function renderTerms(search, artists) {
  const chips = (search?.themes || []).map(t => el('span', 'chip', t));
  const resolved = new Map(artists.map(a => [a.name, a]));
  for (const name of search?.artists || []) {
    const found = resolved.get(name);
    if (found && !found.track_id) continue;  // Not in the catalogue: never shown as a fact.
    const fixed = found?.resolved && found.resolved.toLowerCase() !== name.toLowerCase();
    chips.push(el('span', fixed ? 'chip fixed' : 'chip', fixed ? `${name} → ${found.resolved}` : name));
  }
  $('themes').replaceChildren(...chips);
}

/* Recommendations */
async function loadPicks({themes, artists} = {}) {
  const params = new URLSearchParams({discover: '1', limit: '6'});
  if (themes?.length) params.set('themes', themes.join(','));
  if (artists?.length) params.set('artists', artists.join(','));
  if (current && /^\d+$/.test(current.id)) params.set('seed', current.id);
  $('picks-state').textContent = 'Searching the catalogue…';
  try {
    const data = await api('/recommendations?' + params);
    seedGenres = data.seed?.genres || [];
    if (lastSearch) renderTerms(lastSearch, data.artists || []);
    $('picks').replaceChildren(...data.tracks.map(pickCard));
    $('picks-empty').hidden = data.tracks.length > 0;
    $('picks-empty').textContent = 'Nothing found for these themes. Try describing what moves you differently.';
    $('picks-state').textContent = data.tracks.length ? data.tracks.length + ' picks, each with its reason' : '';
  } catch (error) {
    $('picks-state').textContent = '';
    if (error.message !== 'no_themes') toast(error);
  }
}

// English version of the server's sourced reason, built from the same structured fields.
function reasonText(track) {
  const parts = [];
  const r = track.reason;
  const near = r.goes_with;
  if (near) {
    parts.push(near.source === 'dataset'
      ? `often in the same playlists as “${near.with}” (${near.count} of the ${near.total} dataset playlists that contain it)`
      : `in Deezer's mix of “${near.with}”`);
  }
  if (r.suggested_artist) {
    const heard = r.suggested_as_heard && r.suggested_as_heard.toLowerCase() !== r.suggested_artist.toLowerCase()
      ? `heard as “${r.suggested_as_heard}”, ` : '';
    parts.push(`artist mentioned in the conversation (${heard}found as ${r.suggested_artist} in the Deezer catalogue)`);
  }
  for (const {theme, playlists} of r.themes || []) {
    const names = [...new Set(playlists.map(p => p.title.trim()))];
    const shown = names.slice(0, 3).map(n => `“${n}”`).join(', ') + (names.length > 3 ? ` and ${names.length - 3} more` : '');
    parts.push(`theme “${theme}”: in ${playlists.length} public playlist${playlists.length > 1 ? 's' : ''} (${shown})`);
  }
  let text = 'Picked because ' + parts.join('; ');
  if (track.discovery && track.genres.length && seedGenres.length) {
    text += `. Genre ${track.genres.join(', ')}, unlike ${seedGenres.join(', ')}`;
  }
  return text + '.';
}

function pickCard(track) {
  const li = el('li', 'pick');
  const img = el('img'); img.alt = ''; if (track.album?.cover) img.src = track.album.cover;
  const body = el('div');
  const title = el('div', 'pick-title', track.title);
  if (track.discovery) title.append(el('span', 'badge', 'discovery'));
  const artist = el('div', 'pick-artist', [track.artist.name, track.genres.join(', ')].filter(Boolean).join(' · '));
  // Short, scannable reasons; the full sourced sentence stays one click away.
  const why = el('div', 'chips why');
  const near = track.reason.goes_with;
  if (near) why.append(el('span', 'chip near', near.source === 'dataset'
    ? `Often with “${near.with}” · ${near.count} playlists` : `In the Deezer mix of “${near.with}”`));
  if (track.reason.suggested_artist) why.append(el('span', 'chip said', 'Mentioned in the conversation'));
  for (const {theme, playlists} of track.reason.themes || []) {
    why.append(el('span', 'chip', `“${theme}” · ${playlists.length} playlist${playlists.length > 1 ? 's' : ''}`));
  }
  const reason = el('details', 'pick-reason');
  reason.append(el('summary', '', 'Why this pick?'), el('p', '', reasonText(track)));
  const actions = el('div', 'pick-actions');
  // Flat shape shared with the search results; source tells /feedback which retrieval found it.
  const flat = {id: track.id, title: track.title, artist: track.artist.name, artistId: track.artist.id,
    cover: track.album?.cover, preview: track.preview, discovery: !!track.discovery,
    source: track.reason.arm || (track.reason.suggested_artist ? 'artist' : 'playlist')};
  if (track.preview) {
    const play = iconButton('play', 'Play preview', 'Preview');
    play.onclick = () => playPreview(track.preview, track.id, play, flat);
    actions.append(play);
  }
  const like = iconButton('up', 'I like it');
  like.onclick = () => react(flat, 'accept', li);
  const dislike = iconButton('down', 'Not for me');
  dislike.onclick = () => react(flat, 'reject', li);
  const talk = iconButton('chat', 'Talk about this track', 'Talk about it');
  talk.onclick = () => {
    setCurrent(flat);
    window.scrollTo({top: 0, behavior: 'smooth'});
  };
  actions.append(like, dislike, talk);
  body.append(title, artist, why, reason, actions);
  li.append(img, body);
  return li;
}

async function react(track, type, card) {
  card.classList.add('leaving');
  try {
    if (previewTrack?.id === track.id) stopPreview();  // Report the listen before the explicit verdict.
    await feedback({type, ...trackFields(track)});
    await new Promise(resolve => setTimeout(resolve, 300));
    // /feedback updated session.profile (scores and exclusions), so the new list reflects it.
    await loadPicks(lastSearch ? {themes: lastSearch.themes, artists: lastSearch.artists} : {});
  } catch (error) {
    card.classList.remove('leaving');
    toast(error);
  }
}

setIcon($('text-send'), 'send', 18);
$('search-button').replaceChildren(icon('search', 18));
setIcon($('now-play'), 'play');
loadSession().then(() => setMicState('idle')).catch(toast);
