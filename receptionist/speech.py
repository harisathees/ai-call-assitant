"""Local speech: Piper voice out, Whisper in, and an energy-based end-of-speech detector."""
import re
import numpy as np

RATE, FRAME = 16000, 512  # 32 ms


def resample(x, src, dst=RATE):
    if src == dst:
        return x
    n = int(len(x) * dst / src); f = np.fft.rfft(x)[: n // 2 + 1]
    return np.fft.irfft(f, n) * (n / len(x))


# Tamil voice presets: (speaker, pitch, speed). Youthful female voices, picked with bench/voices.py
VOICES = {"1": (10, 1.12, 1.08), "2": (10, 1.2, 1.1), "3": (20, 1.15, 1.08), "4": (12, 1.15, 1.08), "5": (21, 1.12, 1.08), "old": (None, 1.0, 1.0)}


class Voice:
    FILES = {"en": "models/piper/en_US-lessac-medium.onnx", "ta": "models/piper/ta_IN-google-medium.onnx"}

    def __init__(self, lang="en", speaker=None, pitch=1.0, speed=1.0):
        from piper import PiperVoice, SynthesisConfig
        self.v = PiperVoice.load(self.FILES[lang]); self.pitch = pitch
        # pitch > 1 sounds younger: synthesise slower, then play back faster (raises pitch and formants, keeps the pace)
        self.cfg = SynthesisConfig(speaker_id=speaker, length_scale=pitch / speed)

    def say(self, text):
        parts = [resample(np.frombuffer(c.audio_int16_bytes, np.int16).astype(np.float64), int(c.sample_rate * self.pitch)) for c in self.v.synthesize(text, self.cfg)]
        x = np.concatenate(parts) if parts else np.zeros(0)
        return np.clip(x * 0.8, -32768, 32767).astype(np.int16)


class TinyVoice:
    """Voice A: indic-tiny-tts Tamil, female (CC-BY-4.0, trained on AI4Bharat Rasa), with its released default settings."""
    def __init__(self, path="models/tiny-tamil"):
        import sys
        if path not in sys.path:
            sys.path.append(path)
        from indic_tiny_tts import TinyTTSOnnx
        self.t = TinyTTSOnnx(path, threads=4)

    def say(self, text):
        x = resample(self.t.synthesize(text, voice="female").astype(np.float64), self.t.sample_rate)
        peak = np.abs(x).max() if len(x) else 0
        return (x * (0.8 * 32767 / peak)).astype(np.int16) if peak > 0 else np.zeros(0, np.int16)


def make_voice(lang, name):
    if lang != "ta":
        return Voice(lang)
    return TinyVoice() if name == "A" else Voice("ta", *VOICES[name])


class Ears:
    def __init__(self, path="models/whisper-base", lang="en"):
        from faster_whisper import WhisperModel
        self.lang = lang
        self.m = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=4)
        self.hear(np.zeros(RATE, np.int16))

    def hear(self, pcm):
        segs, _ = self.m.transcribe(pcm.astype(np.float32) / 32768, language=self.lang, beam_size=1, temperature=0, max_new_tokens=120,
                                    vad_filter=True, condition_on_previous_text=False, without_timestamps=True)
        return " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.8).strip()


class TamilEars:
    """AI4Bharat IndicConformer: one pass per utterance, far faster and more accurate for Tamil than Whisper here."""
    def __init__(self, path="models/tamil-indicconformer"):
        import onnx_asr
        import onnxruntime as ort
        o = ort.SessionOptions(); o.intra_op_num_threads = 4
        self.m = onnx_asr.load_model("nemo-conformer-ctc", path, quantization="int8", sess_options=o, providers=["CPUExecutionProvider"])
        self.hear(np.zeros(RATE, np.int16))

    def hear(self, pcm):
        return self.m.recognize(pcm.astype(np.float32) / 32768, sample_rate=RATE).strip()


class Segmenter:
    """Feed 32 ms frames; returns the utterance once the caller has paused."""
    def __init__(self, pause=0.7, min_speech=0.2, max_len=20):
        self.pause, self.min, self.max = int(pause * RATE / FRAME), int(min_speech * RATE / FRAME), int(max_len * RATE / FRAME)
        self.floor = 60.0; self.reset()

    def reset(self):
        self.buf, self.loud, self.quiet, self.talking = [], 0, 0, False

    def feed(self, frame):
        rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
        speech = rms > max(150.0, self.floor * 3)
        if not speech:
            self.floor = 0.95 * self.floor + 0.05 * max(rms, 5.0)
        self.buf.append(frame)
        if speech:
            self.loud += 1; self.quiet = 0
            self.talking = self.talking or self.loud >= self.min
        else:
            self.quiet += 1
            if not self.talking:
                self.loud = max(0, self.loud - 1) if self.quiet > 3 else self.loud
                self.buf = self.buf[-15:]
        if self.talking and (self.quiet >= self.pause or len(self.buf) >= self.max):
            out = np.concatenate(self.buf); self.reset()
            return out
        return None


REFUSE = re.compile(r"வேண்டாம்|வேணாம்|விருப்பம் ?இல்லை|சம்மதம் ?இல்லை|\b(no|don'?t|do not|not okay|not ok|stop)\b", re.I)


def refuses(text):
    """A short first answer that rejects the AI. Longer sentences are messages that merely contain such words."""
    return len(text.split()) <= 6 and bool(REFUSE.search(text))
