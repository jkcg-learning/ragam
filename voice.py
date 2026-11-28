"""Voice input and output: WAV decoding, a prosody-based mood vector, Gradium STT and TTS.

Gradium returns text only, no emotion. The mood vector is computed here from the
raw audio (loudness, pitch, speaking rate, pauses). It estimates arousal (calm vs.
energetic), not valence (happy vs. sad).
"""
import asyncio
import io
import os
import wave

import numpy as np

STT_RATE = 24000
LANGUAGES = {'fr', 'en', 'de', 'es', 'pt', 'any'}
DEFAULT_VOICE_ID = 'HvE1EoQDBLHnT7wd'  # Célestin: warm, calm French storytelling voice.
MAX_SECONDS = 60
MAX_TTS_CHARS = 1000


class VoiceError(Exception):
    pass


def decode_wav(data):
    """16-bit PCM WAV bytes -> (mono float32 in [-1, 1], sample rate)."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if width != 2 or channels not in (1, 2) or not 8000 <= rate <= 48000:
                raise VoiceError('unsupported_audio')
            # Streamed WAVs (Gradium's included) put a placeholder frame count in the header,
            # so the duration check uses the frames actually read.
            limit = rate * MAX_SECONDS
            raw = w.readframes(min(frames, limit + 1))
            if len(raw) > limit * width * channels:
                raise VoiceError('audio_too_long')
    except VoiceError:
        raise
    except Exception:
        raise VoiceError('invalid_audio') from None
    samples = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
    if channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1)
    if samples.size < rate // 4:
        raise VoiceError('audio_too_short')
    return samples, rate


def resample(samples, rate, target=STT_RATE):
    if rate == target:
        return samples
    n = int(round(samples.size * target / rate))
    return np.interp(np.linspace(0, samples.size - 1, n), np.arange(samples.size), samples).astype(np.float32)


def _frames(x, size, hop):
    count = 1 + max(0, (x.size - size) // hop)
    idx = np.arange(size)[None, :] + hop * np.arange(count)[:, None]
    return x[idx]


def _pitch(frame, rate, fmin=70, fmax=400):
    frame = frame - frame.mean()
    spec = np.fft.rfft(frame, 2 * frame.size)
    ac = np.fft.irfft(spec * np.conj(spec))[:frame.size]
    if ac[0] <= 0:
        return None
    lo, hi = int(rate / fmax), min(int(rate / fmin), frame.size - 1)
    lag = lo + int(np.argmax(ac[lo:hi]))
    return rate / lag if ac[lag] / ac[0] > 0.3 else None


def _clip01(value):
    return float(min(1.0, max(0.0, value)))


def mood_features(samples, rate, word_count=None):
    """Prosody features and a small arousal vector. Heuristic, mic-dependent."""
    hop, size = int(rate * 0.010), int(rate * 0.030)
    frames = _frames(samples, size, hop)
    db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)
    floor, peak = np.percentile(db, 10), np.percentile(db, 95)
    voiced = db > max(floor + 0.35 * (peak - floor), -55.0)
    if voiced.sum() < 10:
        return {'label': 'silence', 'arousal': 0.0, 'vector': [0.0] * 5, 'features': {}}
    first, last = np.flatnonzero(voiced)[[0, -1]]
    span = voiced[first:last + 1]
    speech_s = float(voiced.sum() * hop / rate)
    pause_ratio = float(1 - span.mean())

    pitch_frames = _frames(samples, int(rate * 0.040), hop)[:voiced.size]
    f0 = [p for p in (_pitch(f, rate) for f in pitch_frames[voiced[:len(pitch_frames)]]) if p]
    f0_median = float(np.median(f0)) if f0 else None
    f0_spread = float(np.std(12 * np.log2(np.array(f0) / f0_median))) if len(f0) > 5 else 0.0
    loudness = float(np.mean(db[voiced]))
    rate_wps = word_count / speech_s if word_count and speech_s > 0 else None

    energy_n = _clip01((loudness + 40) / 25)
    pitch_n = _clip01((f0_spread - 1) / 4)
    rate_n = _clip01((rate_wps - 1.5) / 2.5) if rate_wps is not None else 0.5
    flow_n = 1 - _clip01(pause_ratio / 0.6)
    arousal = round(0.35 * energy_n + 0.25 * pitch_n + 0.25 * rate_n + 0.15 * flow_n, 3)
    label = 'calme' if arousal < 0.38 else 'énergique' if arousal > 0.62 else 'neutre'
    return {
        'label': label, 'arousal': arousal,
        'vector': [arousal, round(energy_n, 3), round(pitch_n, 3), round(rate_n, 3), round(flow_n, 3)],
        'vector_labels': ['arousal', 'energy', 'pitch_variation', 'speech_rate', 'flow'],
        'features': {
            'duration_s': round(samples.size / rate, 2), 'speech_s': round(speech_s, 2),
            'loudness_db': round(loudness, 1), 'pitch_hz': round(f0_median, 1) if f0_median else None,
            'pitch_spread_semitones': round(f0_spread, 2), 'pause_ratio': round(pause_ratio, 3),
            'words_per_second': round(rate_wps, 2) if rate_wps is not None else None,
        },
    }


def _client():
    import gradium
    if not os.environ.get('GRADIUM_API_KEY'):
        raise VoiceError('gradium_not_configured')
    return gradium.client.GradiumClient()


def gradium_transcribe(samples_24k, language):
    async def run():
        pcm = np.clip(samples_24k * 32768, -32768, 32767).astype(np.int16)
        result = await _client().stt({'input_format': 'pcm', 'json_config': {'language': language}},
                                     pcm, sample_rate=STT_RATE)
        return result.text.strip(), [
            {'text': s.text, 'start_s': s.start_s, 'stop_s': s.stop_s} for s in result.text_with_timestamps]
    try:
        return asyncio.run(run())
    except VoiceError:
        raise
    except Exception:
        raise VoiceError('stt_failed') from None


def gradium_speak(text, voice_id=None):
    async def run():
        setup = {'voice_id': voice_id or os.environ.get('GRADIUM_VOICE_ID') or DEFAULT_VOICE_ID,
                 'output_format': 'wav'}
        return (await _client().tts(setup, text)).raw_data
    try:
        return asyncio.run(run())
    except VoiceError:
        raise
    except Exception:
        raise VoiceError('tts_failed') from None


def analyse(data, language='fr', transcribe=gradium_transcribe):
    """WAV bytes -> transcript, segments and mood. Used by POST /voice."""
    if language not in LANGUAGES:
        raise VoiceError('unsupported_language')
    samples, rate = decode_wav(data)
    samples_24k = resample(samples, rate)
    text, segments = transcribe(samples_24k, language)
    mood = mood_features(samples_24k, STT_RATE, word_count=len(text.split()) or None)
    return {'transcript': text, 'segments': segments, 'mood': mood}
