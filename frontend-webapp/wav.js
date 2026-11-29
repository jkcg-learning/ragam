'use strict';
// Shared mic recorder: 24 kHz mono 16-bit WAV, the format POST /voice accepts.
// Usage: const rec = await WavRecorder.start(); ... const blob = await rec.stop();
window.WavRecorder = (() => {
  const TARGET_RATE = 24000;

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

  function encode(samples) {
    const buffer = new ArrayBuffer(44 + samples.length * 2), view = new DataView(buffer);
    const text = (pos, s) => { for (let i = 0; i < s.length; i++) view.setUint8(pos + i, s.charCodeAt(i)); };
    text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE'); text(12, 'fmt ');
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, TARGET_RATE, true); view.setUint32(28, TARGET_RATE * 2, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); text(36, 'data'); view.setUint32(40, samples.length * 2, true);
    samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 0x7fff, true));
    return new Blob([buffer], {type: 'audio/wav'});
  }

  const TAIL_MS = 400;  // Keep recording briefly after the click so the last word is not cut.

  async function start() {
    // Music playing in the page leaks into the mic and garbles the transcript.
    document.querySelectorAll('audio, video').forEach(media => media.pause());
    const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true}});
    const context = new AudioContext();
    const source = context.createMediaStreamSource(stream);
    const node = context.createScriptProcessor(4096, 1, 1);
    const chunks = [];
    node.onaudioprocess = e => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    source.connect(node); node.connect(context.destination);
    // Live level for visuals (the companion orb). Read-only tap: it does not change the recording.
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0.6;
    source.connect(analyser);
    let stopped = null;
    return {
      analyser,
      stop() {
        if (!stopped) {
          stopped = new Promise(resolve => setTimeout(resolve, TAIL_MS)).then(() => {
            source.disconnect(); node.disconnect(); stream.getTracks().forEach(t => t.stop());
            const blob = encode(downsample(chunks, context.sampleRate));
            return context.close().then(() => blob);
          });
        }
        return stopped;
      },
    };
  }

  return {start, _internals: {downsample, encode}};  // _internals: for tests only.
})();
