"""Real PipeWire check, no phone needed: during an AI call the headphones must not get the caller, but the AI must.
Run: .venv/bin/python -m tests.check_isolation"""
import json, subprocess, threading, time

import numpy as np

from poc import hfp_probe as hp
from receptionist.live import PhoneAudio

ADDR = "00:00:00:00:00:02"


def stream(tool, name, **extra):
    pipe = {"stdout": subprocess.PIPE} if tool == "pw-record" else {"stdin": subprocess.PIPE}
    return subprocess.Popen([tool, "--target", "0", "--raw", "--rate", "16000", "--channels", "1", "--format", "s16", "-P",
                             json.dumps({"node.name": name, "node.autoconnect": False, **extra}), "-"], **pipe)


def level(frames):
    return hp.dbfs(np.concatenate(frames)) if frames else -120.0


caller = stream("pw-play", "iso-caller", **{"api.bluez5.address": ADDR})
ear = stream("pw-record", "iso-ear", **{"api.bluez5.address": ADDR})
phones = stream("pw-record", "iso-headphones")
heard, audio, on = [], None, True
tone = (np.sin(2 * np.pi * 300 * np.arange(16000) / 16000) * 6000).astype(np.int16).tobytes()


def talk():
    try:
        while on:
            caller.stdin.write(tone)
    except OSError:
        pass


def listen():
    while len(b := phones.stdout.read(1024)) == 1024:
        heard.append(np.frombuffer(b, np.int16))


def connect_headphones():
    hp.link(hp.endpoint("node.name", "iso-caller", "output")[1], hp.endpoint("node.name", "iso-headphones", "input")[1])


try:
    for f in (talk, listen):
        threading.Thread(target=f, daemon=True).start()
    connect_headphones(); time.sleep(1.5)
    before = level(heard[-20:])
    audio = PhoneAudio(ADDR, "iso"); time.sleep(1.5)
    heard.clear(); audio.flush_rx(); time.sleep(1)
    during, ai = level(heard), level(list(audio.rx.queue))
    connect_headphones(); time.sleep(2)  # as if the system reconnected them mid-call
    heard.clear(); time.sleep(1)
    again = level(heard)
    print(f"headphones before AI call: {before} dBFS | during: {during} | after a forced reconnect: {again} | AI hears caller: {ai}")
    ok = before > -40 and during < -90 and again < -90 and ai > -40
    print("PASS" if ok else "FAIL")
finally:
    on = False
    if audio:
        audio.close()
    for p in (caller, ear, phones):
        p.terminate()
raise SystemExit(0 if ok else 1)
