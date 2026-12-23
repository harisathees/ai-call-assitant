"""Waits for the phone. Phone connected -> run the receptionist with auto-answer; phone gone -> stop it and free the memory.
Settings come from the environment (config/receptionist.env): VOICE, ANSWER_AFTER, CALL_LANG."""
import os, signal, subprocess, sys, time

from poc import hfp_probe as hp  # first: makes PyGObject importable
from gi.repository import Gio, GLib

bus = Gio.bus_get_sync(Gio.BusType.SESSION); stop = False


def phone():
    try:
        r = bus.call_sync(hp.BUS, hp.ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None, None, 0, 3000, None)
        return any(hp.AG in i for i in r.unpack()[0].values())
    except GLib.Error:
        return False


def finish(p):
    if p and p.poll() is None:
        p.terminate()  # it hangs up and saves the note first
        try:
            p.wait(40)
        except subprocess.TimeoutExpired:
            p.kill()


def main():
    global stop
    def on_term(*_):
        global stop; stop = True
    signal.signal(signal.SIGTERM, on_term); signal.signal(signal.SIGINT, on_term)
    env = os.environ.get; child, gone, retry = None, 0, 0.0
    cmd = [sys.executable, "-u", "-m", "receptionist.live", "--service", "--auto", env("ANSWER_AFTER", "8"), "--voice", env("VOICE", "1"), "--lang", env("CALL_LANG", "ta")]
    print("waiting for the phone", flush=True)
    while not stop:
        here = phone(); gone = 0 if here else gone + 1
        if here and (child is None or child.poll() is not None) and time.monotonic() >= retry:
            print("phone connected: starting the receptionist" if child is None else "receptionist stopped: restarting it", flush=True)
            child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL); retry = time.monotonic() + 20
        elif gone >= 3 and child:  # about 6 s, so a brief Bluetooth hiccup does not reload everything
            print("phone disconnected: stopping the receptionist", flush=True); finish(child); child, retry = None, 0.0
        time.sleep(2)
    finish(child)


main()
