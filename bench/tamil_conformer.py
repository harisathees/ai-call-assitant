"""IndicConformer Tamil at simulated phone quality. usage: tamil_conformer.py CLIPDIR int8|none"""
import json, resource, sys, time
exec(open("bench/stt_bench.py").read().split("\nd = sys.argv[1]")[0])
import onnx_asr, onnxruntime as ort
d, q = sys.argv[1], sys.argv[2]
o = ort.SessionOptions(); o.intra_op_num_threads = 4
t = time.time(); m = onnx_asr.load_model("nemo-conformer-ctc", "models/tamil-indicconformer", quantization=None if q == "none" else q, sess_options=o, providers=["CPUExecutionProvider"])
print(f"## {q}: load {time.time() - t:.1f}s")
for i, ref in enumerate(json.load(open(f"{d}/ta_in.txt.json"))):
    x = load(f"{d}/ta_in{i}.wav")
    for part in (x, x[:16000 * 3]):
        t = time.time(); hyp = m.recognize(part, sample_rate=16000); el = time.time() - t
        print(f"clip {i}: {len(part) / 16000:.1f}s audio in {el:.2f}s" + (f", CER {cer(ref, hyp):.0%}\n   ref {ref[:90]}\n   hyp {hyp[:90]}" if part is x else ""), flush=True)
print(f"peak RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB")
