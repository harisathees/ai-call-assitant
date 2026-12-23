#!/usr/bin/python3
"""HFP call proof of concept: phone = Audio Gateway, laptop = Hands-Free.

  hfp_probe.py status            show adapter, phones, calls, audio nodes
  hfp_probe.py watch [--save]    wait for calls; type a=answer h=hangup t=audio test q=quit

Calls are only ever answered when you type 'a'. Audio is measured in memory and
discarded. Results (no phone numbers, no audio) go to poc/results/ on --save.
"""
import argparse, json, math, os, re, subprocess, sys, threading, time
from pathlib import Path

import numpy as np
sys.path.append("/usr/lib/python3/dist-packages")  # find PyGObject from inside the venv too
from gi.repository import Gio, GLib  # noqa: E402

BUS = "org.pipewire.Telephony"
ROOT = "/org/pipewire/Telephony"
CALL = BUS + ".Call1"
AG = BUS + ".AudioGateway1"
TRANSPORT = BUS + ".AudioGatewayTransport1"
RATE = 16000
CODECS = {1: "CVSD (8 kHz)", 2: "mSBC (16 kHz)", 3: "LC3-SWB (32 kHz)"}


def mask(number):
    return "*" * max(0, len(number) - 2) + number[-2:] if number else "(withheld)"


def dbfs(samples):
    if not len(samples):
        return -120.0
    rms = float(np.sqrt(np.mean((samples.astype(np.float64) / 32768) ** 2)))
    return round(20 * math.log10(max(rms, 1e-6)), 1)


# ---------- PipeWire ----------
def pw_dump():
    return json.loads(subprocess.run(["pw-dump"], capture_output=True, check=True, timeout=10).stdout)


def props(obj):
    return (obj.get("info") or {}).get("props") or {}


def nodes_by(dump, key, value):
    return [o for o in dump if o["type"].endswith(":Node") and str(props(o).get(key, "")).lower() == str(value).lower()]


def ports(dump, node_id, direction):
    return [o["id"] for o in dump if o["type"].endswith(":Port") and props(o).get("node.id") == node_id
            and (o.get("info") or {}).get("direction") == direction and not props(o).get("port.monitor")]


def endpoint(key, value, direction, timeout=6):
    """Return (node, port ids); 'output' ports produce audio, 'input' ports consume it."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        dump = pw_dump()
        for n in nodes_by(dump, key, value):
            p = ports(dump, n["id"], direction)
            if p:
                return n, p
        time.sleep(0.15)
    return None, []


def link(outs, ins):
    n = max(len(outs), len(ins))
    for i in range(n):
        subprocess.run(["pw-link", str(outs[min(i, len(outs) - 1)]), str(ins[min(i, len(ins) - 1)])],
                       check=True, capture_output=True, timeout=5)


def stream(tool, name):
    """An unlinked pw-cat stream, so it never touches the default devices."""
    pipe = {"stdout": subprocess.PIPE} if tool == "pw-record" else {"stdin": subprocess.PIPE}
    return subprocess.Popen([tool, "--target", "0", "--raw", "--rate", str(RATE), "--channels", "1", "--format", "s16",
                             "-P", json.dumps({"node.name": name, "node.autoconnect": False}), "-"], **pipe)


def capture(key, value, seconds):
    name = f"probe-rx-{os.getpid()}"
    src, outs = endpoint(key, value, "output")
    if not src:
        return None, None
    p = stream("pw-record", name)
    try:
        _, ins = endpoint("node.name", name, "input")
        link(outs, ins)
        threading.Timer(seconds, p.terminate).start()
        raw = p.stdout.read()
    finally:
        p.terminate(); p.wait(5)
    return props(src).get("node.name"), np.frombuffer(raw[:len(raw) // 2 * 2], np.int16)


def beeps():
    """Three rising beeps, repeated: easy for a caller to confirm by ear."""
    out = []
    for f in (440, 660, 880) * 2:
        t = np.arange(int(RATE * 0.3)) / RATE
        out += [np.sin(2 * np.pi * f * t) * 0.3 * np.minimum(1, np.minimum(t, 0.3 - t) / 0.02), np.zeros(int(RATE * 0.15))]
    return (np.concatenate(out) * 32767).astype(np.int16)


def play(key, value, samples):
    name = f"probe-tx-{os.getpid()}"
    dst, ins = endpoint(key, value, "input")
    if not dst:
        return None
    p = stream("pw-play", name)
    try:
        _, outs = endpoint("node.name", name, "output")
        link(outs, ins)
        p.stdin.write(samples.tobytes()); p.stdin.close()
        p.wait(len(samples) / RATE + 5)
    finally:
        if p.poll() is None:
            p.terminate()
    return props(dst).get("node.name")


# ---------- telephony ----------
class Probe:
    INTERACTIVE = True
    ACTIVE_HINT = "   >> type t + Enter to run the audio test, h to hang up"

    def __init__(self, save=False):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.loop = GLib.MainLoop()
        self.calls, self.ags, self.keys = {}, {}, b""
        self.save, self.t0, self.testing = save, time.monotonic(), False
        self.res = {"started": time.strftime("%F %T"), "events": [], "phone_connected": False, "incoming_detected": False,
                    "answered_via_dbus": False, "call_active": False, "rx_dbfs": None, "rx_ok": None,
                    "tx_node": None, "caller_heard_beeps": None, "call_ended_cleanly": False}

    def log(self, msg):
        line = f"[{time.monotonic() - self.t0:7.2f}s] {msg}"
        self.res["events"].append(line)
        print(line, flush=True)

    def call(self, path, iface, method, args=None):
        return self.bus.call_sync(BUS, path, iface, method, args, None, 0, 5000, None)

    def scan(self):
        for path, ifs in self.call(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects").unpack()[0].items():
            self.added(path, ifs)
            if AG in ifs:  # calls live under a per-phone object manager
                self.scan_calls(path)

    def scan_calls(self, ag):
        try:
            objs = self.call(ag, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects").unpack()[0]
        except GLib.Error as e:
            return self.log(f"could not list calls: {e.message}")
        for path, ifs in objs.items():
            self.added(path, ifs)

    def added(self, path, ifs):
        if AG in ifs and path not in self.ags:
            self.ags[path] = {**ifs[AG], **ifs.get(TRANSPORT, {})}
            self.res["phone_connected"] = True
            self.log(f"PHONE connected (…{self.ags[path].get('Address', '')[-5:]})")
        if CALL in ifs and path not in self.calls:
            self.calls[path] = dict(ifs[CALL])
            self.state(path)

    def state(self, path):
        c = self.calls[path]; s = c.get("State")
        self.log(f"CALL {s} from {mask(c.get('LineIdentification', ''))}")
        if s in ("incoming", "waiting"):
            self.res["incoming_detected"] = True
            if self.INTERACTIVE:
                print("   >> type a + Enter to answer, h to reject", flush=True)
        elif s == "active":
            self.res["call_active"] = True
            if self.INTERACTIVE:
                print(self.ACTIVE_HINT, flush=True)
        elif s == "disconnected":
            self.res["call_ended_cleanly"] = self.res["call_active"]

    def on_signal(self, _b, _s, path, iface, sig, params):
        a = params.unpack()
        if sig == "InterfacesAdded":
            self.added(a[0], a[1])
            if AG in a[1]:
                self.scan_calls(a[0])
        elif sig == "InterfacesRemoved":
            if a[0] in self.calls:
                self.calls.pop(a[0]); self.res["call_ended_cleanly"] = self.res["call_active"]; self.log("CALL ended")
            if AG in a[1]:  # Bluetooth dropped: its calls are gone too, even if nobody says so
                for p in [p for p in self.calls if p.startswith(a[0] + "/")]:
                    self.calls.pop(p); self.log("CALL lost with the phone connection")
            if AG in a[1] and self.ags.pop(a[0], None) is not None:
                self.log("PHONE disconnected")
        elif sig == "PropertiesChanged":
            if a[0] == CALL and path in self.calls:
                old = self.calls[path].get("State"); self.calls[path].update(a[1])
                if self.calls[path].get("State") != old:
                    self.state(path)
            elif a[0] == TRANSPORT and path in self.ags:
                self.ags[path].update(a[1])
                t = self.ags[path]
                self.log(f"AUDIO LINK {t.get('State')} codec={CODECS.get(t.get('Codec'), t.get('Codec'))}")

    def pick(self, *states):
        return next((p for p, c in self.calls.items() if c.get("State") in states), None)

    def answer(self):
        p = self.pick("incoming")
        if not p:
            return self.log("no incoming call to answer")
        t = time.monotonic()
        self.call(p, CALL, "Answer")
        self.res["answered_via_dbus"] = True
        self.log(f"Answer sent ({(time.monotonic() - t) * 1000:.0f} ms)")

    def hangup(self):
        p = self.pick("incoming", "active", "dialing", "alerting", "held", "waiting")
        if p:
            self.call(p, CALL, "Hangup"); self.log("Hangup sent")
        else:
            self.log("no call to hang up")

    def audio_test(self):
        try:
            path = self.pick("active")
            ag = next((v for k, v in self.ags.items() if path and path.startswith(k + "/")), None)
            if not ag:
                return self.log("audio test needs an active call")
            key, addr = "api.bluez5.address", ag["Address"]
            self.log("RX: caller should talk now (8 s)")
            node, x = capture(key, addr, 8)
            if node is None:
                self.res["rx_ok"] = False
                self.log("RX FAIL: no Bluetooth node producing call audio")
            else:
                peak = int(np.abs(x.astype(np.int32)).max()) if len(x) else 0
                self.res.update(rx_dbfs=dbfs(x), rx_ok=dbfs(x) > -55)
                self.log(f"RX {'PASS' if self.res['rx_ok'] else 'FAIL'}: {len(x) / RATE:.1f}s from {node}, rms {dbfs(x)} dBFS, peak {peak}")
            self.log("TX: sending beeps to the caller")
            self.res["tx_node"] = play(key, addr, beeps())
            if self.res["tx_node"]:
                self.log("TX sent. Ask the caller: did you hear rising beeps? type y or n")
            else:
                self.log("TX FAIL: no Bluetooth node accepting call audio")
        except Exception as e:
            self.log(f"audio test error: {e!r}")
        finally:
            self.testing = False

    def on_key(self, *_):
        # Unbuffered read: buffered readline() can hide a second command from the poll loop.
        data = os.read(0, 4096)
        if not data:
            self.loop.quit(); return False
        self.keys += data
        *lines, self.keys = self.keys.split(b"\n")
        return all([self.command(l.decode(errors="ignore").strip().lower()) for l in lines])

    def command(self, k):
        try:
            if k == "q":
                self.loop.quit(); return False
            if k == "a": self.answer()
            elif k == "h": self.hangup()
            elif k == "t" and not self.testing:
                self.testing = True
                threading.Thread(target=self.audio_test, daemon=True).start()
            elif k in ("y", "n"):
                self.res["caller_heard_beeps"] = k == "y"; self.log(f"caller heard beeps: {k}")
        except GLib.Error as e:
            self.log(f"D-Bus error: {e.message}")
        return True

    def watch(self):
        self.bus.signal_subscribe(BUS, None, None, None, None, 0, self.on_signal)
        self.scan()
        self.log("watching; waiting for a call" if self.ags else "watching; no phone connected yet")
        if self.INTERACTIVE:
            GLib.io_add_watch(sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.on_key)
        try:
            self.loop.run()
        except KeyboardInterrupt:
            pass
        if not self.INTERACTIVE:
            return
        summary = {k: v for k, v in self.res.items() if k != "events"}
        print(json.dumps(summary, indent=2))
        if self.save:
            d = Path(__file__).parent / "results"; d.mkdir(exist_ok=True)
            f = d / time.strftime("poc-%Y%m%d-%H%M%S.json"); f.write_text(json.dumps(self.res, indent=2)); print("saved", f)


def status():
    out = subprocess.run(["bluetoothctl", "show"], capture_output=True, text=True, timeout=10).stdout
    for k in ("Powered", "PowerState"):
        m = re.search(rf"{k}: (.*)", out); print(f"adapter {k}: {m[1] if m else '?'}")
    print("hands-free role advertised:", "0000111e" in out)
    p = Probe(); p.scan()
    print("phones:", len(p.ags), "calls:", len(p.calls))
    for o in pw_dump():
        q = props(o)
        if o["type"].endswith(":Node") and q.get("api.bluez5.address"):
            print("bt node:", q.get("node.name"), q.get("media.class"), q.get("api.bluez5.profile"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["status", "watch"]); ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    status() if a.cmd == "status" else Probe(a.save).watch()
