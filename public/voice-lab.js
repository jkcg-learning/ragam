'use strict';
// Mic capture -> 24 kHz mono 16-bit WAV -> POST /voice, then GET /recommendations and POST /speak.
const $ = id => document.getElementById(id);
const TARGET_RATE = 24000;
let csrf = '';
let recorder = null;

async function loadSession() {
  const response = await fetch('/api/session', {credentials: 'same-origin', cache: 'no-store'});
  csrf = (await response.json()).csrf;
}

function downsample(chunks, rate) {
  const input = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
  let offset = 0;
  for (const c of chunks) { input.set(c, offset); offset += c.length; }
  const ratio = rate / TARGET_RATE, out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio), end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0; for (let j = start; j < end; j++) sum += input[j];
    out[i] = sum / Math.max(1, end - start);
  }
  return out;
}

function encodeWav(samples) {
  const buffer = new ArrayBuffer(44 + samples.length * 2), view = new DataView(buffer);
  const text = (pos, s) => { for (let i = 0; i < s.length; i++) view.setUint8(pos + i, s.charCodeAt(i)); };
  text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE'); text(12, 'fmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, TARGET_RATE, true); view.setUint32(28, TARGET_RATE * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); text(36, 'data'); view.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 0x7fff, true));
  return new Blob([buffer], {type: 'audio/wav'});
}

async function startRecording() {
  const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true}});
  const context = new AudioContext();
  const source = context.createMediaStreamSource(stream);
  const node = context.createScriptProcessor(4096, 1, 1);
  const chunks = [];
  node.onaudioprocess = e => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  source.connect(node); node.connect(context.destination);
  recorder = {stream, context, node, source, chunks, started: performance.now()};
}

async function stopRecording() {
  const {stream, context, node, source, chunks} = recorder; recorder = null;
  source.disconnect(); node.disconnect(); stream.getTracks().forEach(t => t.stop());
  const wav = encodeWav(downsample(chunks, context.sampleRate)); await context.close();
  return wav;
}

function showMood(mood) {
  $('mood').textContent = `${mood.label} (arousal ${mood.arousal})`;
  $('mood-details').textContent = JSON.stringify({vector: mood.vector, labels: mood.vector_labels, ...mood.features}, null, 1);
}

$('record').onclick = async () => {
  try {
    if (!recorder) {
      await startRecording();
      $('record').textContent = 'Arrêter et envoyer'; $('voice-status').textContent = 'Enregistrement…';
      return;
    }
    $('record').textContent = 'Appuyer pour parler'; $('record').disabled = true;
    const wav = await stopRecording();
    $('voice-status').textContent = 'Transcription…';
    const t0 = performance.now();
    const response = await fetch('/voice?lang=' + encodeURIComponent($('lang').value), {
      method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'audio/wav', 'X-CSRF-Token': csrf}, body: wav});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'voice_failed');
    $('voice-status').textContent = `Réponse en ${((performance.now() - t0) / 1000).toFixed(1)} s`;
    $('transcript').textContent = data.transcript || '(rien compris)';
    showMood(data.mood);
    if (data.themes.length) $('themes').value = data.themes.join(', ');
  } catch (error) {
    $('voice-status').textContent = 'Erreur : ' + error.message;
  } finally { $('record').disabled = false; }
};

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
  const seed = document.createElement('button');
  seed.type = 'button'; seed.textContent = 'Partir de ce morceau';
  seed.onclick = () => { $('seed').value = track.id; };
  li.append(seed);
  return li;
}

$('recommend').onclick = async () => {
  $('recommend').disabled = true; $('reco-status').textContent = 'Recherche…'; $('tracks').replaceChildren();
  try {
    const params = new URLSearchParams({themes: $('themes').value});
    if ($('seed').value.trim()) params.set('seed', $('seed').value.trim());
    if ($('discover').checked) params.set('discover', '1');
    const t0 = performance.now();
    const response = await fetch('/recommendations?' + params, {credentials: 'same-origin'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'recommendations_failed');
    $('reco-status').textContent = `${data.tracks.length} morceaux en ${((performance.now() - t0) / 1000).toFixed(1)} s · thèmes : ${data.themes.join(', ')}`
      + (data.seed ? ` · départ : ${data.seed.title} (${data.seed.genres.join(', ')})` : '')
      + (data.warnings.length ? ` · avertissements : ${data.warnings.join(', ')}` : '');
    data.tracks.forEach(t => $('tracks').append(trackItem(t)));
  } catch (error) {
    $('reco-status').textContent = 'Erreur : ' + error.message;
  } finally { $('recommend').disabled = false; }
};

$('speak').onclick = async () => {
  $('speak').disabled = true; $('speak-status').textContent = 'Synthèse…';
  try {
    const t0 = performance.now();
    const response = await fetch('/speak', {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: JSON.stringify({text: $('say').value})});
    if (!response.ok) throw new Error((await response.json()).error || 'tts_failed');
    const url = URL.createObjectURL(await response.blob());
    $('speak-status').textContent = `Audio prêt en ${((performance.now() - t0) / 1000).toFixed(1)} s`;
    const audio = new Audio(url); audio.onended = () => URL.revokeObjectURL(url); await audio.play();
  } catch (error) {
    $('speak-status').textContent = 'Erreur : ' + error.message;
  } finally { $('speak').disabled = false; }
};

loadSession().catch(() => { $('voice-status').textContent = 'Session indisponible.'; });
