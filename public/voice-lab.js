'use strict';
// Full loop without the Deezer player: track -> voice (wav.js) -> /voice -> /chat -> /recommendations -> /speak.
const $ = id => document.getElementById(id);
let csrf = '';
let recorder = null;
let current = null;  // {id, title, artist, preview}
let lastMood = null;

async function loadSession() {
  const response = await fetch('/api/session', {credentials: 'same-origin', cache: 'no-store'});
  csrf = (await response.json()).csrf;
}

async function call(path, options = {}) {
  const response = await fetch(path, {credentials: 'same-origin', ...options});
  const type = response.headers.get('Content-Type') || '';
  const data = type.includes('json') ? await response.json() : await response.blob();
  if (!response.ok) throw new Error(data.error || path + '_failed');
  return data;
}

const postJson = (path, body) => call(path, {method: 'POST',
  headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: JSON.stringify(body)});
const seconds = t0 => ((performance.now() - t0) / 1000).toFixed(1) + ' s';

function setCurrent(track) {
  current = track;
  $('current').textContent = `${track.title} — ${track.artist} (id ${track.id})`;
  const audio = $('current-audio');
  audio.hidden = !track.preview;
  if (track.preview) audio.src = track.preview;
}

$('track-form').addEventListener('submit', async event => {
  event.preventDefault();
  $('track-results').replaceChildren();
  try {
    const data = await call('/catalog/search?q=' + encodeURIComponent($('track-query').value));
    for (const track of data.tracks) {
      const li = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = `${track.title} — ${track.artist} `;
      const choose = document.createElement('button');
      choose.type = 'button'; choose.textContent = 'Choisir';
      choose.onclick = () => { setCurrent(track); $('track-results').replaceChildren(); };
      li.append(label, choose);
      $('track-results').append(li);
    }
    if (!data.tracks.length) $('track-results').textContent = 'Aucun titre trouvé.';
  } catch (error) { $('track-results').textContent = 'Erreur : ' + error.message; }
});

function showMood(mood) {
  lastMood = mood.label;
  $('mood').textContent = `${mood.label} (arousal ${mood.arousal})`;
  $('mood-details').textContent = JSON.stringify({vector: mood.vector, labels: mood.vector_labels, ...mood.features}, null, 1);
}

// Let the tester hear exactly what /voice received, with a hint when the level is too low.
let sentUrl = null;
function showSent(wav, features) {
  if (sentUrl) URL.revokeObjectURL(sentUrl);
  sentUrl = URL.createObjectURL(wav);
  $('sent').src = sentUrl;
  $('sent-wrap').hidden = false;
  const db = features?.loudness_db;
  $('level').textContent = db === undefined ? 'Aucune voix détectée : vérifiez le micro choisi par le navigateur.'
    : db < -38 ? `Voix faible (${db} dB) : rapprochez-vous du micro.`
    : `Niveau ${db} dB, ${features.duration_s} s enregistrées.`;
}

function renderChat(data) {
  $('chat-log').replaceChildren(...data.turns.map(turn => {
    const p = document.createElement('p');
    p.textContent = (turn.role === 'user' ? 'Vous : ' : 'Compagnon : ') + turn.text;
    return p;
  }));
  const prefs = data.preferences, res = data.resonance;
  $('chat-prefs').textContent = [
    'Préférence : ' + prefs.sentiment, prefs.mood && 'humeur ' + prefs.mood, prefs.notes,
    res && `résonance « ${res.theme} » (${res.aspect}, ${res.scope === 'lasting' ? 'goût durable' : 'envie du moment'})`,
  ].filter(Boolean).join(' · ');
}

async function speak(text) {
  const t0 = performance.now();
  const blob = await postJson('/speak', {text: text.slice(0, 1000)});
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  audio.onended = () => URL.revokeObjectURL(url);
  $('chat-status').textContent += ` · voix en ${seconds(t0)}`;
  await audio.play();
}

async function chat(text, voiceMood) {
  if (!current) { $('chat-status').textContent = 'Choisissez d’abord un morceau (étape 1).'; return; }
  $('chat-status').textContent = 'Le compagnon réfléchit…';
  const t0 = performance.now();
  try {
    const body = {text, track: {id: current.id, title: current.title, artist: current.artist}};
    if (voiceMood && voiceMood !== 'silence') body.voice_mood = voiceMood;
    const data = await postJson('/chat', body);
    $('chat-status').textContent = `Réponse en ${seconds(t0)}`;
    renderChat(data);
    $('themes').value = data.search.themes.join(', ');
    $('artists').value = data.search.artists.join(', ');
    const tasks = [recommend()];
    if ($('speak-reply').checked) tasks.push(speak(data.reply).catch(e => { $('chat-status').textContent += ' · voix : ' + e.message; }));
    await Promise.all(tasks);
  } catch (error) {
    $('chat-status').textContent = 'Erreur /chat : ' + error.message
      + (error.message === 'login_required' ? ' (mettez DEV_NO_AUTH=1 dans .env et redémarrez)' : '');
  }
}

$('record').onclick = async () => {
  try {
    if (!recorder) {
      recorder = await WavRecorder.start();
      $('record').textContent = 'Arrêter et envoyer'; $('voice-status').textContent = 'Enregistrement…';
      return;
    }
    $('record').textContent = 'Appuyer pour parler'; $('record').disabled = true;
    const wav = await recorder.stop(); recorder = null;
    $('voice-status').textContent = 'Transcription…';
    const t0 = performance.now();
    const data = await call('/voice?lang=' + encodeURIComponent($('lang').value), {method: 'POST',
      headers: {'Content-Type': 'audio/wav', 'X-CSRF-Token': csrf}, body: wav});
    $('voice-status').textContent = `Transcription en ${seconds(t0)}`;
    $('transcript').textContent = data.transcript || '(rien compris)';
    showMood(data.mood);
    showSent(wav, data.mood.features);
    if (data.transcript) await chat(data.transcript, data.mood.label);
  } catch (error) {
    $('voice-status').textContent = 'Erreur : ' + error.message;
  } finally { $('record').disabled = false; }
};

$('text-form').addEventListener('submit', async event => {
  event.preventDefault();
  const text = $('text').value.trim();
  if (text) { $('text').value = ''; await chat(text, null); }
});

function trackItem(track) {
  const li = document.createElement('li');
  const head = document.createElement('strong');
  head.textContent = `${track.title} — ${track.artist.name}`;
  const meta = document.createElement('div');
  meta.textContent = `${track.genres.join(', ') || 'genre inconnu'} · score ${track.score}` + (track.discovery ? ' · découverte' : '');
  const reason = document.createElement('div');
  reason.textContent = track.reason.text;
  li.append(head, meta, reason);
  if (track.preview) {
    const audio = document.createElement('audio');
    audio.controls = true; audio.preload = 'none'; audio.src = track.preview;
    li.append(audio);
  }
  const next = document.createElement('button');
  next.type = 'button'; next.textContent = 'En faire le morceau en cours';
  next.onclick = () => { setCurrent({id: track.id, title: track.title, artist: track.artist.name, preview: track.preview}); window.scrollTo(0, 0); };
  li.append(next);
  return li;
}

async function recommend() {
  $('reco-status').textContent = 'Recherche dans le catalogue…'; $('tracks').replaceChildren();
  try {
    const params = new URLSearchParams();
    if ($('themes').value.trim()) params.set('themes', $('themes').value);
    if ($('artists').value.trim()) params.set('artists', $('artists').value);
    if (current) params.set('seed', current.id);
    if ($('discover').checked) params.set('discover', '1');
    params.set('limit', '8');
    const t0 = performance.now();
    const data = await call('/recommendations?' + params);
    const missing = data.artists.filter(a => !a.track_id).map(a => a.name);
    const fixed = data.artists.filter(a => a.resolved && a.resolved.toLowerCase() !== a.name.toLowerCase())
      .map(a => `${a.name} → ${a.resolved}`);
    $('reco-status').textContent = `${data.tracks.length} morceaux en ${seconds(t0)} · thèmes : ${data.themes.join(', ')}`
      + (data.seed ? ` · départ : ${data.seed.title} (${data.seed.genres.join(', ')})` : '')
      + (fixed.length ? ` · noms corrigés : ${fixed.join(', ')}` : '')
      + (missing.length ? ` · artistes introuvables, écartés : ${missing.join(', ')}` : '');
    data.tracks.forEach(t => $('tracks').append(trackItem(t)));
  } catch (error) {
    $('reco-status').textContent = 'Erreur : ' + error.message;
  }
}
$('recommend').onclick = recommend;

loadSession().catch(() => { $('voice-status').textContent = 'Session indisponible.'; });
