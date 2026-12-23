"""STT benchmark at phone quality. usage: stt_bench.py CLIPDIR (needs <lang>N.wav + <lang>.txt.json)"""
import json, re, resource, subprocess, sys, time, unicodedata
import numpy as np
from faster_whisper import WhisperModel

def load(path):  # squeeze through 300-3400 Hz / 8 kHz like a narrowband call
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-af", "highpass=300,lowpass=3400,aresample=8000,aresample=16000",
                          "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768

def norm(s):
    return re.sub(r"\s+", " ", "".join(c for c in s.lower() if unicodedata.category(c)[0] in "LMNZ")).strip()

def cer(ref, hyp):
    ref, hyp = norm(ref), norm(hyp); row = list(range(len(hyp) + 1))
    for i, a in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, b in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (a != b))
    return row[-1] / max(1, len(ref))

d = sys.argv[1]
for name in ("base", "small"):
    t = time.time(); m = WhisperModel(f"models/whisper-{name}", device="cpu", compute_type="int8", cpu_threads=4)
    print(f"\n## {name}: load {time.time() - t:.1f}s")
    for lang in ("en_us", "ta_in"):
        refs = json.load(open(f"{d}/{lang}.txt.json")); tot = aud = 0; cs = []; det = []
        for i, ref in enumerate(refs):
            x = load(f"{d}/{lang}{i}.wav"); t = time.time()
            seg, info = m.transcribe(x, beam_size=1, vad_filter=True, condition_on_previous_text=False)
            hyp = " ".join(s.text for s in seg); el = time.time() - t
            tot += el; aud += len(x) / 16000; cs.append(cer(ref, hyp)); det.append(info.language)
            if i == 0: print("   ref:", ref[:110], "\n   hyp:", hyp.strip()[:110])
        print(f"{lang}: {tot / len(refs):.1f}s per {aud / len(refs):.1f}s clip (x{tot / aud:.2f} realtime) CER {np.mean(cs):.0%} {[f'{c:.0%}' for c in cs]} detected {det}", flush=True)
    print(f"peak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB")
