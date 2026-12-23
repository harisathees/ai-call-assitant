"""Tamil latency with Whisper's retry loop off. usage: tamil_quick.py CLIPDIR"""
import json, sys, time
src = open("bench/stt_bench.py").read().split("\nd = sys.argv[1]")[0]; exec(src)
d = sys.argv[1]; refs = json.load(open(f"{d}/ta_in.txt.json")); start = time.time()
m = WhisperModel("models/whisper-small", device="cpu", compute_type="int8", cpu_threads=4)
for i, ref in enumerate(refs):
    if time.time() - start > 45: print("time budget reached after", i, "clips"); break
    x = load(f"{d}/ta_in{i}.wav"); t = time.time()
    seg, info = m.transcribe(x, language="ta", beam_size=1, temperature=0, max_new_tokens=200, vad_filter=True, condition_on_previous_text=False)
    hyp = " ".join(s.text for s in seg)
    print(f"clip {i}: {len(x) / 16000:.1f}s audio in {time.time() - t:.1f}s, CER {cer(ref, hyp):.0%}", flush=True)
