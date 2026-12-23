"""Simulated caller: hears the AI through the fake phone, waits for it to stop, then speaks its next line.
usage: sim_caller.py OUT.wav LINE..."""
import fcntl, json, subprocess, sys, threading, time, wave
import numpy as np
from poc import hfp_probe as hp
from receptionist.speech import Voice
A = "00:00:00:00:00:01"
def st(tool, n, **kw):
    pipe = {"stdout": subprocess.PIPE} if tool == "pw-record" else {"stdin": subprocess.PIPE}
    return subprocess.Popen([tool, "--target", "0", "--raw", "--rate", "16000", "--channels", "1", "--format", "s16", "-P",
                             json.dumps({"node.name": n, "node.autoconnect": False, **kw}), "-"], **pipe)
import os
L = os.environ.get('SIM_LANG', 'ta'); v = Voice(L, speaker=7 if L == 'ta' else None); lines = [v.say(x) for x in sys.argv[2:]]
mouth, ear, mic = st("pw-play", "sim-mouth", **{"api.bluez5.address": A}), st("pw-record", "sim-ear", **{"api.bluez5.address": A}), st("pw-play", "sim-mic")
out = {"m": b""}; stop = False
def feed(p, get):
    fcntl.fcntl(p.stdin, fcntl.F_SETPIPE_SZ, 4096)
    try:
        while not stop: p.stdin.write(get()); p.stdin.flush()
    except OSError: pass
def nxt():
    c, out["m"] = out["m"][:640], out["m"][640:]; return c.ljust(640, b"\0")
hum = (np.sin(2 * np.pi * 1000 * np.arange(320) / 16000) * 3000).astype(np.int16).tobytes()  # a "laptop microphone" that must not reach the caller
threading.Thread(target=feed, args=(mouth, nxt), daemon=True).start(); threading.Thread(target=feed, args=(mic, lambda: hum), daemon=True).start()
hp.link(hp.endpoint("node.name", "sim-mic", "output")[1], hp.endpoint("node.name", "sim-ear", "input")[1])
print("SIM ready", flush=True)
threading.Timer(75, ear.terminate).start()
rec = []; heard = 0; quiet = 0; spoke = 0
while len(b := ear.stdout.read(1024)) == 1024:
    x = np.frombuffer(b, np.int16); rec.append(x); f = np.abs(np.fft.rfft(x)); tone = f[32] > 0.5 * f.sum()
    loud = np.sqrt(np.mean(x.astype(float) ** 2)) > 150 and not tone
    heard, quiet = (heard + 1, 0) if loud else (heard, quiet + 1)
    if heard > 15 and quiet > 45:
        if not lines:
            if quiet > 250: break
            continue
        out["m"] = lines.pop(0).tobytes(); heard = 0; spoke += 1
stop = True
for p in (mouth, ear, mic): p.terminate()
x = np.concatenate(rec); w = wave.open(sys.argv[1], "wb"); w.setparams((1, 2, 16000, 0, "NONE", "")); w.writeframes(x.tobytes()); w.close()
tone = [np.abs(np.fft.rfft(c))[32] for c in rec]; k = [i for i, t in enumerate(tone) if t > 200000]
print(f"SIM spoke {spoke} lines; {len(lines)} unsaid; heard {len(x) / 16000:.0f}s; microphone tone audible in {len(k)} of {len(rec)} frames, last at {(k[-1] * .032 if k else 0):.1f}s")
