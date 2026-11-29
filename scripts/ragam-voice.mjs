import {PipecatClient} from '@pipecat-ai/client-js';
import {SmallWebRTCTransport} from '@pipecat-ai/small-webrtc-transport';

const QUIET = 0.006;
const PLAYOUT_TAIL_MS = 400;
const FALLBACK_TAIL_MS = 1800;

// SmallWebRTC owns the peer, codecs, and media. The local mic needs only a
// browser MediaStreamTrack, so it can run without Daily's hosted device bundle.
function microphone() {
  let input;
  let opening;
  let stopped = false;
  const initialize = () => opening ??= navigator.mediaDevices.getUserMedia({
    audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true},
  }).then((stream) => {
    if (stopped) stream.getTracks().forEach((track) => track.stop());
    else input = stream.getAudioTracks()[0];
  });
  return {
    supportsScreenShare: false,
    mediaSupport: {mic: true, cam: false, screenShare: false},
    isCamEnabled: false,
    get isMicEnabled() { return input?.readyState === 'live' && input.enabled; },
    setClientOptions() {},
    initialize,
    connect: initialize,
    tracks: () => ({local: {audio: input}}),
    disconnect() { stopped = true; input?.stop(); },
  };
}

export function openVoice({csrf, lang, state, onEvent}) {
  const attempt = crypto.randomUUID();
  const endpoint = '/api/voice/webrtc';
  const audio = new AudioContext();
  const unlocked = audio.resume();
  const playout = new Audio();
  playout.autoplay = true;
  const analyser = audio.createAnalyser();
  analyser.fftSize = 1024;
  const samples = new Float32Array(analyser.fftSize);
  const monitor = audio.createGain();
  monitor.gain.value = 0;
  analyser.connect(monitor);
  monitor.connect(audio.destination);
  let source;
  let closed = false;
  let connecting = false;
  let ready = false;
  let sentState;
  let tailTimer;
  let phase = 'waiting';
  let lastSound;
  let playoutStarted;

  function emit(type, detail) {
    if (!closed) onEvent(type, detail);
  }

  function sync(force = false) {
    if (!ready || closed) return;
    const snapshot = state();
    const encoded = JSON.stringify(snapshot);
    if (!force && encoded === sentState) return;
    client.sendUIEvent('ragam-player', snapshot);
    sentState = encoded;
  }

  function watchPlayout() {
    clearTimeout(tailTimer);
    function check() {
      if (closed || (phase !== 'bot' && phase !== 'tail')) return;
      const now = performance.now();
      analyser.getFloatTimeDomainData(samples);
      const rms = Math.sqrt(samples.reduce((total, sample) => total + sample * sample, 0) / samples.length);
      if (rms > QUIET) lastSound = now;
      const quietFor = now - (lastSound ?? playoutStarted);
      const finished = phase === 'tail' ? quietFor >= PLAYOUT_TAIL_MS :
        lastSound !== undefined ? quietFor >= FALLBACK_TAIL_MS : now - playoutStarted >= 15000;
      if (finished) {
        phase = 'waiting';
        emit('drained');
      } else {
        tailTimer = setTimeout(check, 25);
      }
    }
    check();
  }

  const mic = microphone();
  const client = new PipecatClient({
    transport: new SmallWebRTCTransport({iceServers: [], waitForICEGathering: true, mediaManager: mic}),
    enableMic: true,
    enableCam: false,
    callbacks: {
      onTrackStarted(track, participant) {
        if (closed || track.kind !== 'audio' || participant?.local || track === mic.tracks().local.audio) return;
        const stream = new MediaStream([track]);
        playout.srcObject = stream;
        source?.disconnect();
        source = audio.createMediaStreamSource(stream);
        source.connect(analyser);
        playout.play().catch(() => emit('error'));
      },
      onBotReady() {
        ready = true;
        sync(true);
        emit('ready', analyser);
      },
      onUserStartedSpeaking() {
        // The service starts a turn only on real words (3 to interrupt Ragam), so a noise never
        // mutes the reply here; a real interruption stops the audio on the server side.
        clearTimeout(tailTimer);
        phase = 'user';
        emit('listening');
      },
      onUserStoppedSpeaking() {
        if (phase !== 'user') return;
        phase = 'thinking';
        emit('thinking');
      },
      onUserTranscript(data) {
        // Interim words show live what Ragam is hearing; the final text is the turn.
        emit(data.final ? 'transcript' : 'partial', data.text);
      },
      onBotStartedSpeaking() {
        phase = 'bot';
        lastSound = undefined;
        playoutStarted = performance.now();
        emit('speaking', analyser);
        playout.muted = false;
        watchPlayout();
      },
      onBotLlmText(data) {
        if (phase !== 'user') emit('reply', data.text);
      },
      onBotStoppedSpeaking() {
        if (phase !== 'bot') return;
        phase = 'tail';
        lastSound = performance.now();
        watchPlayout();
      },
      onDisconnected() { emit('disconnected'); },
      onBotDisconnected() { emit('disconnected'); },
      onServerMessage(data) {
        if (data?.type === 'voice-error') emit('error');
      },
      onUICommand({command, payload}) {
        if (command === 'ragam-music' && typeof payload?.id === 'string' &&
            ['next', 'suggest', 'play', 'facts', 'reflect', 'end', 'blend'].includes(payload.action) && Array.isArray(payload.themes)) {
          emit('music-command', payload);
        }
      },
    },
  });

  return {
    sync,
    musicResult(id, result) {
      if (!ready || closed) return;
      sync();
      client.sendUIEvent('ragam-music-result', {id, ...result, state: state()});
    },
    async start() {
      await unlocked;
      if (closed) return;
      connecting = true;
      await client.connect({
        webrtcRequestParams: {
          endpoint,
          headers: new Headers({'X-CSRF-Token': csrf}),
          requestData: {lang, state: state(), attempt, music_protocol: 2},
          timeout: 8000,
        },
      });
    },
    async close() {
      if (closed) return;
      closed = true;
      clearTimeout(tailTimer);
      playout.muted = true;
      mic.disconnect();
      playout.pause();
      playout.srcObject = null;
      source?.disconnect();
      const release = connecting && fetch(endpoint, {
        method: 'DELETE', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
        body: JSON.stringify({attempt}), keepalive: true,
      });
      await Promise.allSettled([audio.close(), client.disconnect(), release]);
    },
  };
}
