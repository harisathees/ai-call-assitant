"""Live AI receptionist (Tamil by default). Run:  .venv/bin/python -m receptionist.live [--lang en] [--auto SECONDS]

Default: when a call rings, type a + Enter to let the AI answer it. h = hang up, q = quit.
--auto N: answer EVERY incoming call after N seconds for as long as this runs.
No audio or transcript is written to disk. A short note per call is shown here and added to data/messages.md.
"""
import argparse, fcntl, os, queue, re, signal, subprocess, sys, threading, time

import numpy as np


from poc import hfp_probe as hp  # first: it makes PyGObject importable from the venv
from gi.repository import GLib
from receptionist.brain import Brain, BrainError
from receptionist.speech import FRAME, Ears, Segmenter, VOICES, TamilEars, make_voice, refuses

LINES = {
    "ta": {
        "greet": "வணக்கம்! நான் ஹரியின் ஏ ஐ உதவியாளர். உங்கள் அழைப்பை நான் எடுத்திருக்கிறேன். ஹரி இப்போது பிஸியாக இருக்கிறார். "
                 "நீங்கள் சொல்வதை ஒரு ஏ ஐ சேவை மூலம் குறித்துக்கொண்டு, ஹரியிடம் சொல்கிறேன். உங்கள் செய்தியைச் சொல்லுங்கள்.",
        "declined": "சரி, பரவாயில்லை. எதையும் குறித்துக்கொள்ளவில்லை. பிறகு ஹரியை மீண்டும் அழையுங்கள். நன்றி, வணக்கம்.",
        "still": "நீங்கள் இணைப்பில் இருக்கிறீர்களா? உங்கள் செய்தியைச் சொல்லுங்கள்.",
        "fallback": "மன்னிக்கவும், இப்போது ஒரு சிறிய பிரச்சனை. நீங்கள் அழைத்ததை ஹரியிடம் சொல்கிறேன். வணக்கம்.",
        "bye": "சரி, ஹரியிடம் சொல்கிறேன். நன்றி, வணக்கம்.",
    },
    "en": {
        "greet": "Hello! I am Hari's AI assistant, and I am attending your call. Hari is busy right now. I will note down what you say "
                 "using an online AI service, and pass it on to Hari. Please tell me your message.",
        "declined": "That is fine. I have not noted anything. Please call Hari again later. Goodbye.",
        "still": "Are you still there? Please tell me your message.",
        "fallback": "Sorry, I am having trouble right now. I will let Hari know that you called. Goodbye.",
        "bye": "Okay, I will tell Hari. Thank you, goodbye.",
    },
}
MAX_CALL, SILENCE = 240, 10


class Ended(Exception):
    pass


class PhoneAudio:
    """Private audio path to the phone. The laptop microphone is kept off the call."""
    def __init__(self, addr, name=None):
        name = name or f"rx-{os.getpid()}"
        self.key, self.addr, self.alive = "api.bluez5.address", addr, True
        self.rx, self.out, self.pending, self.lock = queue.Queue(), b"", 0, threading.Lock()
        src_node, src = hp.endpoint(self.key, addr, "output"); dst_node, dst = hp.endpoint(self.key, addr, "input")
        if not src or not dst:
            raise Ended("no Bluetooth call audio")
        self.src_id, self.dst_id, self.rxname, self.txname = src_node["id"], dst_node["id"], f"ai-in-{name}", f"ai-{name}"
        self.guard()
        self.rec, self.ply = hp.stream("pw-record", f"ai-in-{name}"), hp.stream("pw-play", self.txname)
        fcntl.fcntl(self.ply.stdin, fcntl.F_SETPIPE_SZ, 4096)  # keep queued audio short
        for f in (self._read, self._write):
            threading.Thread(target=f, daemon=True).start()
        hp.link(src, hp.endpoint("node.name", f"ai-in-{name}", "input")[1])
        hp.link(hp.endpoint("node.name", self.txname, "output")[1], dst)
        threading.Thread(target=self._guard_loop, daemon=True).start()

    def guard(self):
        """Only the AI may talk to or hear the caller: unlink the laptop microphone and the headphones/speakers from the call."""
        dump = hp.pw_dump(); names = {o["id"]: hp.props(o).get("node.name") for o in dump if o["type"].endswith(":Node")}; cut = 0
        for o in dump:
            i = o.get("info") or {}
            if not o["type"].endswith(":Link"):
                continue
            mic = i.get("input-node-id") == self.dst_id and names.get(i.get("output-node-id")) != self.txname
            speaker = i.get("output-node-id") == self.src_id and names.get(i.get("input-node-id")) != self.rxname
            if mic or speaker:
                subprocess.run(["pw-link", "-d", str(o["id"])], capture_output=True, timeout=5); cut += 1
        return cut

    def _guard_loop(self):
        while self.alive:
            try:
                self.guard()
            except Exception:
                pass
            time.sleep(1)

    def _read(self):
        while self.alive and len(b := self.rec.stdout.read(FRAME * 2)) == FRAME * 2:
            self.rx.put(np.frombuffer(b, np.int16))

    def _write(self):  # continuous stream: speech when there is some, silence otherwise
        n = 640
        try:
            while self.alive:
                with self.lock:
                    chunk, self.out = self.out[:n], self.out[n:]
                self.ply.stdin.write(chunk.ljust(n, b"\0")); self.ply.stdin.flush()
        except (OSError, ValueError):
            pass

    def say(self, pcm):
        with self.lock:
            self.out += pcm.tobytes()

    def speaking(self):
        return bool(self.out)

    def flush_rx(self):
        while not self.rx.empty():
            self.rx.get_nowait()

    def close(self):
        self.alive = False
        for p in (self.rec, self.ply):
            p.terminate()
        try:
            self.ply.stdin.close()
        except (OSError, ValueError):
            pass


class Conversation:
    def __init__(self, audio, ears, voice, brain, log, is_active, lines=LINES["ta"]):
        self.lines = lines
        self.a, self.ears, self.voice, self.brain, self.log, self.active = audio, ears, voice, brain, log, is_active
        self.t0, self.lat, self.heard = time.monotonic(), [], []

    def check(self):
        if not self.active():
            raise Ended("caller hung up")

    def wait_spoken(self):
        while self.a.speaking():
            self.check(); time.sleep(0.03)
        end = time.monotonic() + 0.5  # let the pipe drain and any echo die away
        while time.monotonic() < end:
            self.check(); time.sleep(0.03)
        self.a.flush_rx()

    def say(self, text):
        self.check(); self.log("AI", text); self.a.say(self.voice.say(text))

    def listen(self):
        """One caller utterance as text, or None after a long silence."""
        self.wait_spoken(); seg = Segmenter(); start = time.monotonic()
        while True:
            self.check()
            try:
                u = seg.feed(self.a.rx.get(timeout=0.2))
            except queue.Empty:
                u = None
            if u is not None:
                self.t_end = time.monotonic(); text = self.ears.hear(u); self.t_stt = time.monotonic()
                if text:
                    self.log("CALLER", text)
                    return text
                seg.reset(); self.a.flush_rx()
            if not seg.talking and time.monotonic() - start > SILENCE:
                return None

    def ask(self):
        return self.listen() or (self.say(self.lines["still"]), self.listen())[1]

    def run(self):
        self.say(self.lines["greet"])
        try:
            while time.monotonic() - self.t0 < MAX_CALL:
                t = self.ask()
                if t is None:
                    break
                if not self.heard and refuses(t):  # said no to the AI: nothing goes online
                    return self.finish(self.lines["declined"])
                self.heard.append(t)
                if self.respond(t):
                    return self.finish(None)
        except BrainError as e:
            self.log("ERROR", f"AI unavailable: {e}")
            return self.finish(self.lines["fallback"])
        self.finish(self.lines["bye"])

    def respond(self, text):
        first, end = None, False
        for s in self.brain.reply(text):
            t_llm = time.monotonic(); end = end or "[END]" in s; s = re.sub(r"\[END\]|[*_#`]", "", s).strip()
            if s:
                self.say(s)
                if first is None:
                    first = time.monotonic()
                    self.lat.append((self.t_stt - self.t_end, t_llm - self.t_stt, first - t_llm, first - self.t_end + 0.7))
                    self.log("TIMING", "speech-to-text %.1fs, AI %.1fs, voice %.1fs; caller waited %.1fs" % self.lat[-1])
        return end

    def finish(self, text):
        if text:
            self.say(text)
        self.wait_spoken()


MESSAGES = os.environ.get("MESSAGES_FILE", "data/messages.md")


class NoBrain:
    """Stands in when Codex cannot start, so the caller still hears the apology instead of a dead line."""
    tainted = True
    def reply(self, text):
        raise BrainError("Codex is not available")
        yield
    def close(self): pass


class App(hp.Probe):
    ACTIVE_HINT = "   >> type h + Enter to hang up"

    def __init__(self, auto=None, lang="ta", voice="1", service=False):
        super().__init__(); self.INTERACTIVE = not service; self.auto, self.worker, self.lang = auto, None, lang
        self.say_log("SETUP", "loading speech models and Codex...")
        self.ears, self.voice, self.brain = TamilEars() if lang == "ta" else Ears(), make_voice(lang, voice), None
        self.voice.say(LINES[lang]["bye"]); self.brain = Brain("gpt-6.2-sol", lang=lang)
        self.say_log("SETUP", "ready. " + (f"AUTO-ANSWER IS ON: every call after {auto}s" if auto is not None else "type a to let the AI answer a ringing call"))

    def say_log(self, who, text):
        if not self.INTERACTIVE and who in ("AI", "CALLER", "MESSAGE FOR HARI"):
            return  # service output goes to the system journal: never put conversations there
        print(f"[{time.strftime('%T')}] {who}: {text}", flush=True)

    def state(self, path):
        super().state(path); s = self.calls[path].get("State")
        if s == "incoming" and self.auto is not None:
            GLib.timeout_add(int(self.auto * 1000), self.auto_answer, path)
        if s == "active" and getattr(self, "ai_call", None) == path and not self.worker:
            self.worker = threading.Thread(target=self.handle, args=(path,), daemon=True); self.worker.start()

    def auto_answer(self, path):
        if self.calls.get(path, {}).get("State") == "incoming" and not self.worker:  # still ringing: nobody else took it
            self.command("a")
        return False

    def command(self, k):  # the probe's audio-test keys would talk over the AI
        if k == "q" and self.worker:  # finish the call and save the note before leaving
            self.say_log("CALL", "ending the call and saving the note...")
            super().command("h")
            GLib.timeout_add(200, lambda: True if self.worker else (self.loop.quit(), False)[1])
            return True
        return True if k in ("t", "y", "n") else super().command(k)

    def answer(self):
        self.ai_call = self.pick("incoming")  # the AI only joins calls it was told to answer
        super().answer()

    def handle(self, path):
        audio = conv = None
        number = self.calls.get(path, {}).get("LineIdentification", "")
        active = lambda: self.calls.get(path, {}).get("State") == "active"  # noqa: E731
        try:
            try:
                if self.brain.tainted or self.brain.p.poll() is not None:
                    raise BrainError("restart needed")
                self.brain.new_call()
            except BrainError:
                self.brain.close()
                try:
                    self.brain = Brain("gpt-6.2-sol", lang=self.lang)
                except BrainError as e:
                    self.say_log("ERROR", f"Codex did not start: {e}"); self.brain = NoBrain()
            audio = PhoneAudio(next(v["Address"] for k, v in self.ags.items() if path.startswith(k + "/")))
            conv = Conversation(audio, self.ears, self.voice, self.brain, self.say_log, active, LINES[self.lang])
            conv.run()
        except Ended as e:
            self.say_log("CALL", str(e))
        except Exception as e:
            self.say_log("ERROR", repr(e))
        finally:
            if active():
                try:
                    self.call(path, hp.CALL, "Hangup"); self.say_log("CALL", "AI hung up")
                except GLib.Error as e:
                    self.say_log("ERROR", f"hang-up failed: {e.message}")
            if audio:
                audio.close()
            try:
                if conv and conv.heard:
                    self.summary(conv, number)
                else:
                    self.save_note("Called, but left no message.", number)
            except Exception as e:
                self.say_log("ERROR", f"could not save the note: {e!r}")
            self.worker = self.ai_call = None

    def summary(self, conv, number):
        try:
            text = " ".join(self.brain.reply("[CALL OVER. Not the caller speaking.] For this reply only, write in English, not Tamil. Write Hari a note of at most 3 short lines: who called, the full message, "
                                             ""
                                             "urgent or not, call back or not. Say 'unknown' for anything the caller did not say."))
        except BrainError as e:
            text = f"(no AI summary: {e}) Caller said: " + " / ".join(conv.heard)
        text = text.replace("[END]", "").strip()
        self.save_note(text, number)

    def save_note(self, text, number):
        self.say_log("MESSAGE FOR HARI", text)
        with open(os.open(MESSAGES, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
            f.write(f"## {time.strftime('%F %R')} from {number or 'unknown number'}\n{text}\n\n")
        if not self.INTERACTIVE:  # no content: notifications can show on the lock screen
            subprocess.run(["notify-send", "-a", "AI receptionist", "AI answered a call", "Read the note with: ./ai messages"], capture_output=True, timeout=5)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--auto", type=float, metavar="SECONDS")
    ap.add_argument("--lang", choices=["ta", "en"], default="ta")
    ap.add_argument("--voice", choices=["A", *VOICES], default="A", help="Tamil voice; listen to voice-samples/")
    ap.add_argument("--service", action="store_true", help="no keyboard; conversations are not logged")
    args = ap.parse_args(); os.makedirs("data", mode=0o700, exist_ok=True)
    lock = open(os.path.join(os.path.dirname(MESSAGES) or ".", ".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("The receptionist is already running (check ./ai status).")
    app = App(args.auto, args.lang, args.voice, args.service)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.command("q"), True)[1])
    try:
        app.watch()
    finally:
        app.brain.close()
