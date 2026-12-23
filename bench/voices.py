"""Rank the Tamil speakers by pitch and phone-line clarity, and write samples to voice-samples/."""
import subprocess, time, wave
import numpy as np
from receptionist.speech import RATE, TamilEars, Voice
exec("import re, unicodedata\n" + open("bench/stt_bench.py").read().split("def norm(s):")[1].join(["def norm(s):", ""]).split("\nd = sys.argv[1]")[0])
TEXT = "வணக்கம், நான் ஹரியின் உதவியாளர். ஹரி இப்போது பிஸியாக இருக்கிறார். உங்கள் செய்தியை சொல்லுங்கள், நான் அவரிடம் சொல்கிறேன்."
def f0(x):
    out = []
    for i in range(0, len(x) - 1024, 512):
        w = x[i:i + 1024].astype(float); w -= w.mean()
        if np.sqrt(np.mean(w ** 2)) < 500: continue
        a = np.fft.irfft(np.abs(np.fft.rfft(w * np.hanning(1024), 2048)) ** 2); k = 40 + np.argmax(a[40:200])  # 80-400 Hz
        if a[k] > 0.4 * a[0]: out.append(RATE / k)
    return float(np.median(out)) if out else 0
def phone(x):
    r = subprocess.run("ffmpeg -v error -f s16le -ar 16000 -ac 1 -i - -af highpass=300,lowpass=3400 -f s16le -ar 16000 -".split(), input=x.tobytes(), capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.int16)
v = Voice("ta"); ears = TamilEars(); rows = []
for s in range(40):
    v.cfg.speaker_id = s; x = v.say(TEXT); rows.append((f0(x), s, cer(TEXT, ears.hear(phone(x)))))
rows.sort(reverse=True); print("top speakers (F0 Hz, id, CER):", [(round(a), b, f"{c:.0%}") for a, b, c in rows[:14]]); print("default speaker 0:", [(round(a), f"{c:.0%}") for a, b, c in rows if b == 0])
from receptionist.speech import VOICES
for name, preset in VOICES.items():
    y = Voice("ta", *preset); t = time.time(); x = y.say(TEXT); el = time.time() - t
    with wave.open(f"voice-samples/{name}.wav", "wb") as w: w.setparams((1, 2, RATE, 0, "NONE", "")); w.writeframes(x.tobytes())
    print(f"voice {name}: {preset} F0 {f0(x):.0f} Hz CER {cer(TEXT, ears.hear(phone(x))):.0%} {len(x) / RATE:.1f}s made in {el:.1f}s", flush=True)
