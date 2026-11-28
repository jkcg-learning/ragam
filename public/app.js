'use strict';
// This UI is shared by the Python and TypeScript samples.
const $ = id => document.getElementById(id);
const originalFetch = window.fetch.bind(window);
let session, player, selectedTrack, sdkLoading, preparing = false;
const messages = {
  login_required: 'Connectez-vous à Deezer pour continuer.',
  refresh_failed: 'La session a expiré. Reconnectez-vous à Deezer.',
  configure_client_id: 'Renseignez DEEZER_CLIENT_ID dans .env, puis redémarrez.',
  graphql_failed: 'La requête Pipe a été refusée. Vérifiez scope=all et les droits du compte.',
  sdk_missing: 'Installez le SDK : npm run sdk:install, puis rechargez la page.',
  app_id_missing: 'Renseignez DEEZER_APP_ID dans .env, puis redémarrez.',
  playback_failed: 'Lecture indisponible. Vérifiez Premium, les droits du titre et votre connexion.',
  llm_not_configured: 'Renseignez LLM_BASE_URL, LLM_API_KEY et LLM_MODEL dans .env, puis redémarrez.',
  llm_failed: 'La conversation a échoué. Réessayez.',
  stt_unavailable: 'La transcription vocale n’est pas encore branchée. Écrivez votre retour.',
  stt_failed: 'La transcription a échoué. Réessayez ou écrivez votre retour.',
  stt_empty: 'Rien n’a été entendu. Rapprochez-vous du micro et réessayez.',
  mic_denied: 'Le micro est inaccessible. Autorisez-le dans le navigateur.',
  gradium_not_configured: 'Renseignez GRADIUM_API_KEY dans .env, puis redémarrez.',
  audio_too_short: 'Message trop court. Parlez au moins une seconde.',
  catalog_failed: 'Le catalogue Deezer n’a pas répondu. Réessayez.',
  no_themes: 'Pas encore de thème à chercher. Dites ce qui vous touche dans ce titre.',
};
function fail(error) {
  // Upstream/SDK errors can contain credentials: only display known fixed messages.
  $('message').textContent = messages[error?.message] || 'La demande a échoué. Vérifiez votre connexion et réessayez.';
}
async function post(path, payload = {}) {
  const response = await originalFetch(path, {method: 'POST', credentials: 'same-origin',
    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf}, body: JSON.stringify(payload)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'request_failed');
  return data;
}
async function gql(query, variables = {}) {
  const result = await post('/api/pipe', {query, variables});
  if (result.errors?.length || !result.data) throw new Error('graphql_failed');
  return result.data;
}
// The published SDK has a fixed Pipe URL. Relay only that exact endpoint.
// Signed MP3 files use a second, strictly restricted local relay.
window.fetch = async (input, init) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  if (url === 'https://pipe.deezer.com/api') {
    const body = init?.body ?? (input instanceof Request ? await input.clone().text() : '{}');
    const parsed = JSON.parse(body);
    return originalFetch('/api/pipe', {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf}, body: JSON.stringify({query: parsed.query, variables: parsed.variables || {}})});
  }
  if (url.startsWith('https://cdnt-stream.dzcdn.net/media/')) {
    const headers = new Headers(init?.headers || (input instanceof Request ? input.headers : {}));
    return originalFetch('/api/media', {method: 'POST', credentials: 'same-origin',
      signal: init?.signal || (input instanceof Request ? input.signal : undefined),
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf},
      body: JSON.stringify({url, range: headers.get('Range') || ''})});
  }
  return originalFetch(input, init);
};
async function loadSession() {
  const response = await originalFetch('/api/session');
  if (!response.ok) throw new Error('request_failed');
  session = await response.json(); $('csrf').value = session.csrf;
  $('login').disabled = !session.configured;
  for (const id of ['refresh', 'logout', 'search']) $(id).disabled = !session.authenticated;
  $('session-status').textContent = !session.configured ? messages.configure_client_id : session.authenticated ? 'Compte connecté · prêt à explorer.' : 'Connectez votre compte Deezer pour commencer.';
  syncChat();
  $('sdk-status').textContent = !session.sdkAvailable ? messages.sdk_missing : !session.appId ? messages.app_id_missing : 'SDK disponible · choisissez un titre pour préparer le lecteur.';
}
function loadSdk() {
  if (!session.sdkAvailable) return Promise.reject(new Error('sdk_missing'));
  if (!session.appId) return Promise.reject(new Error('app_id_missing'));
  sdkLoading ||= new Promise((resolve, reject) => {
    const script = document.createElement('script'); script.src = '/sdk-player.js';
    script.onload = resolve; script.onerror = () => {sdkLoading = null; reject(new Error('sdk_missing'));}; document.head.append(script);
  });
  return sdkLoading;
}
async function ensurePlayer() {
  if (player) return player;
  await loadSdk();
  const permissions = await gql('query Access { permissions { access { hasLimitedPermissions } } }');
  if (permissions.permissions?.access?.hasLimitedPermissions !== false) throw new Error('playback_failed');
  const instance = new DeezerPlayer();
  instance.subscribeOnPlaybackStateChanged(state => {$('playback-status').textContent = String(state.playerState || 'Prêt'); if (String(state.playerState) === 'Playing') $('message').textContent = '';});
  instance.subscribeOnPlaybackProgress(({position, duration}) => {
    $('progress').max = Math.max(1, duration || 1); $('progress').value = position || 0;
  });
  instance.subscribeOnPlayerError(() => fail(new Error('playback_failed')));
  await instance.init({
    app: {id: session.appId, name: 'Unaite Deezer Sample', version: '1.0.1'}, debug: false,
    userProvider: async () => {
      const data = await gql('query PlayerUser { me { user { id } } tokens { mediaServiceLicenseToken { token expirationDate } liveToken { token expirationDate } recToken { token expirationDate } } }');
      return {id: data.me.user.id, licenseToken: data.tokens.mediaServiceLicenseToken, liveToken: data.tokens.liveToken, authToken: data.tokens.recToken};
    },
    getToken: async () => (await post('/api/token')).access_token,
    trackMediaRequestProvider: async trackId => {
      const data = await gql('query TrackMedia($trackId: String!) { track(trackId: $trackId) { media { id gain version token { payload expiresAt } } } }', {trackId});
      const media = data.track?.media;
      if (!media?.token?.payload) throw new Error('playback_failed');
      return {externalUrl: '', gain: media.gain || undefined, mediaId: media.id, mediaVersion: media.version || '0',
        trackToken: {expirationDateSec: new Date(media.token.expiresAt).getTime(), value: media.token.payload}};
    },
    adsMediaProvider: {fetchAds: async () => {throw new Error('playback_failed');}},
    adsMediaRenderer: {playAds: () => {instance.pause(); fail(new Error('playback_failed'));}},
    defaultAudioQuality: DeezerAudioQualities.MP3_128,
  });
  instance.setVolume(Number($('volume').value)); player = instance; return player;
}
async function selectTrack(track) {
  if (preparing) return;
  preparing = true;
  $('playback-status').textContent = 'Préparation du lecteur…';
  $('message').textContent = ''; $('play').disabled = true; $('pause').disabled = true;
  try {
    if (player) player.pause();
    const p = await ensurePlayer(); selectedTrack = track;
    p.queueList.setQueue([Playable.withDefault(new PlayableIdentifier(PlayableType.TRACK, track.id), new StreamContext(track.id, PlayableType.TRACK.name), ListenType.MOD)]);
    $('track-title').textContent = track.title; $('playback-status').textContent = 'Titre prêt. Cliquez sur Lire pour démarrer.';
    $('play').disabled = false; $('pause').disabled = false;
  } catch (error) {fail(error);} finally {preparing = false; syncChat();}
}
$('search-form').addEventListener('submit', async event => {
  event.preventDefault(); $('message').textContent = ''; $('search').disabled = true;
  try {
    const term = $('query').value.trim(); if (!term) return;
    const data = await gql(`query Search { search(query: ${JSON.stringify(term)}) { results { tracks(first: 8) { edges { node { id title duration contributors(first: 1) { edges { node { ... on Artist { name } } } } media { rights { sub { available } } } } } } } } }`);
    $('tracks').replaceChildren(); const tracks = data.search?.results?.tracks?.edges || [];
    for (const {node: track} of tracks) {
      const row = document.createElement('li'), text = document.createElement('span'), button = document.createElement('button');
      track.artistName = track.contributors?.edges?.map(edge => edge.node?.name).find(Boolean) || '';
      text.textContent = track.title + (track.artistName ? ' · ' + track.artistName : '') + ' · ' + Math.round(track.duration) + ' s';
      button.textContent = 'Choisir'; button.disabled = !track.media?.rights?.sub?.available;
      if (button.disabled) button.textContent = 'Indisponible';
      button.onclick = () => selectTrack(track); row.append(text, button); $('tracks').append(row);
    }
    if (!tracks.length) $('tracks').textContent = 'Aucun titre trouvé.';
  } catch (error) {fail(error);} finally {$('search').disabled = !session.authenticated;}
});
$('play').onclick = () => {try {if (player && selectedTrack) player.play();} catch {fail(new Error('playback_failed'));}};
$('pause').onclick = () => {if (player) player.pause();};
$('volume').oninput = () => {if (player) player.setVolume(Number($('volume').value));};
$('refresh').onclick = async () => {try {await post('/api/refresh'); await loadSession(); $('message').textContent = 'Session renouvelée.';} catch (error) {fail(error); await loadSession();}};
$('logout').onclick = async () => {try {if (player) player.pause(); await post('/logout'); window.location.assign('/');} catch (error) {fail(error);}};
let talking = false;
function trackPayload() {
  if (!selectedTrack) return null;
  return {id: String(selectedTrack.id), title: String(selectedTrack.title || 'Titre'), artist: String(selectedTrack.artistName || '')};
}
function syncChat() {
  const ready = !!(session?.authenticated && selectedTrack) && !talking;
  $('chat-send').disabled = !ready;
  $('chat-talk').disabled = !ready && !recording;
  $('chat-status').textContent = !session?.authenticated
    ? 'Connectez-vous pour réagir à la musique.'
    : !selectedTrack
      ? 'Choisissez un titre, puis dites ce que vous en pensez.'
      : 'La conversation suit toute la session. Titre en cours : ' + selectedTrack.title + '.';
}
function renderChat(turns, preferences) {
  const log = $('chat-log');
  log.replaceChildren();
  for (const turn of turns || []) {
    const line = document.createElement('p');
    line.className = turn.role === 'user' ? 'user' : 'assistant';
    line.textContent = (turn.role === 'user' ? 'Vous. ' : 'Réponse. ') + turn.text;
    log.append(line);
  }
  const artists = Array.isArray(preferences?.artists) ? preferences.artists.join(', ') : '';
  const themes = Array.isArray(preferences?.searchThemes) ? preferences.searchThemes.join(', ') : '';
  $('chat-prefs').textContent = preferences
    ? ['Préférences', preferences.sentiment, preferences.mood, artists, themes, preferences.notes].filter(Boolean).join(' · ')
    : '';
}
const VOICE_MOODS = ['calme', 'neutre', 'énergique'];
async function sendChat(text, voiceMood) {
  const track = trackPayload();
  if (!track || !text.trim()) return;
  $('message').textContent = '';
  $('chat-send').disabled = true;
  $('chat-talk').disabled = true;
  try {
    const payload = {text: text.trim(), track};
    if (VOICE_MOODS.includes(voiceMood)) payload.voice_mood = voiceMood;
    const data = await post('/chat', payload);
    $('chat-text').value = '';
    renderChat(data.turns, data.preferences && {...data.preferences, searchThemes: data.search?.themes});
    await loadRecommendations(data.search, track.id);
  } catch (error) {fail(error);} finally {syncChat();}
}
function recommendationItem(track) {
  const li = document.createElement('li');
  const head = document.createElement('strong');
  head.textContent = track.title + ' · ' + track.artist.name;
  const meta = document.createElement('p');
  meta.className = 'hint';
  meta.textContent = [track.genres.join(', '), track.discovery ? 'découverte hors du genre de départ' : ''].filter(Boolean).join(' · ');
  const reason = document.createElement('p');
  reason.textContent = track.reason.text;
  li.append(head, meta, reason);
  if (track.preview) {
    const audio = document.createElement('audio');
    audio.controls = true; audio.preload = 'none'; audio.src = track.preview;
    li.append(audio);
  }
  const choose = document.createElement('button');
  choose.type = 'button'; choose.className = 'secondary'; choose.textContent = 'Écouter en entier';
  choose.onclick = () => selectTrack({id: track.id, title: track.title, artistName: track.artist.name});
  li.append(choose);
  return li;
}
async function loadRecommendations(search, seedId) {
  const params = new URLSearchParams({discover: '1', limit: '6'});
  if (search?.themes?.length) params.set('themes', search.themes.join(','));
  if (search?.artists?.length) params.set('artists', search.artists.join(','));
  if (/^\d+$/.test(seedId)) params.set('seed', seedId);
  $('reco-status').textContent = 'Recherche dans le catalogue Deezer…';
  try {
    const response = await originalFetch('/recommendations?' + params, {credentials: 'same-origin'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'catalog_failed');
    $('recos').replaceChildren(...data.tracks.map(recommendationItem));
    $('reco-status').textContent = data.tracks.length
      ? 'Thèmes cherchés : ' + data.themes.join(', ') + '. Chaque raison cite les playlists Deezer qui la justifient.'
      : 'Aucun morceau trouvé pour ces thèmes. Précisez ce qui vous touche.';
  } catch (error) {
    $('reco-status').textContent = messages[error.message] || messages.catalog_failed;
  }
}
$('chat-form').addEventListener('submit', event => {event.preventDefault(); sendChat($('chat-text').value);});
let recording = null;
$('chat-talk').onclick = async () => {
  if (!recording) {
    if (talking || !trackPayload()) return;
    if (player) player.pause();  // The music would leak into the mic.
    try {recording = await WavRecorder.start();} catch {fail(new Error('mic_denied')); return;}
    $('chat-talk').textContent = 'Envoyer la voix';
    $('chat-send').disabled = true;
    $('chat-status').textContent = 'Écoute… cliquez sur « Envoyer la voix » quand vous avez fini (15 s maximum).';
    recording.timer = setTimeout(() => $('chat-talk').click(), 15000);
    return;
  }
  const current = recording;
  recording = null;
  clearTimeout(current.timer);
  $('chat-talk').textContent = 'Parler';
  talking = true;
  syncChat();
  $('chat-status').textContent = 'Transcription…';
  try {
    const blob = await current.stop();
    const response = await originalFetch('/voice?lang=fr', {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'audio/wav', 'X-CSRF-Token': session.csrf}, body: blob});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'stt_failed');
    if (!data.transcript) throw new Error('stt_empty');
    $('chat-text').value = data.transcript;
    await sendChat(data.transcript, data.mood?.label);
  } catch (error) {fail(error);} finally {
    talking = false;
    syncChat();
  }
};
window.addEventListener('unhandledrejection', () => fail(new Error('playback_failed')));
loadSession().catch(fail);
