"""Conversation paths with fake audio, speech and AI: no phone, network or models."""
import queue
import numpy as np
import pytest
from receptionist import live
from receptionist.brain import Brain, BrainError
from receptionist.live import Conversation, Ended


class Audio:
    def __init__(self): self.rx = queue.Queue()
    def say(self, pcm): pass
    def speaking(self): return False
    def flush_rx(self): pass


class Voice:
    def say(self, text): return np.zeros(10, np.int16)


class FakeBrain:
    def __init__(self, replies): self.replies, self.got = list(replies), []
    def reply(self, text):
        self.got.append(text); r = self.replies.pop(0)
        if isinstance(r, Exception): raise r
        yield from r


def talk(caller, replies=(), alive=lambda: True):
    said = []; b = FakeBrain(replies)
    c = Conversation(Audio(), None, Voice(), b, lambda who, t: said.append(t) if who == "AI" else None, alive)
    lines = list(caller); c.wait_spoken = lambda: None; c.t_end = c.t_stt = 0
    c.listen = lambda: lines.pop(0) if lines else None
    c.run()
    return said, b


T = live.LINES["ta"]


@pytest.mark.parametrize("no", ["வேண்டாம்", "எனக்கு வேணாம்", "No, I don't want this"])
def test_refusal_never_reaches_ai(no):
    said, b = talk([no])
    assert said == [T["greet"], T["declined"]] and b.got == []


def test_message_containing_no_is_not_a_refusal():
    m = "நாளைக்கு மீட்டிங்கிற்கு வர வேண்டாம் என்று ஹரியிடம் சொல்லுங்கள் ப்ளீஸ்"
    _, b = talk([m], [["சரி. [END]"]])
    assert b.got == [m]


def test_message_and_end_marker_not_spoken():
    said, b = talk(["Tell him I called"], [["I will.", "Goodbye. [END]"]])
    assert said[-1] == "Goodbye." and b.got == ["Tell him I called"]


@pytest.mark.parametrize("err", ["timeout", "usage limit reached"])
def test_ai_failure_gives_fallback(err):
    assert talk(["Hello"], [BrainError(err)])[0][-1] == T["fallback"]


def test_silence_ends_politely():
    said, _ = talk([]); assert said == [T["greet"], T["still"], T["bye"]]


def test_caller_hangup_stops_immediately():
    with pytest.raises(Ended):
        talk(["Yes"], alive=lambda: False)


def brain(events):
    b = Brain.__new__(Brain); b.tainted, b.n, b.thread, b.timeout, b.effort = False, 0, "t", 0.3, "low"
    b.q = queue.Queue(); b.closed = False; b._send = lambda m: None
    b.p = type("P", (), {"poll": lambda s: None})(); b.close = lambda: setattr(b, "closed", True)
    b._request = lambda *a, **k: {"turn": {"id": "x"}}
    for e in events: b.q.put(e)
    return b


@pytest.mark.parametrize("ev", [{"method": "item/started", "params": {"turnId": "x", "item": {"type": t}}} for t in ("commandExecution", "mcpToolCall", "collabAgentToolCall")]
                         + [{"id": 5, "method": "item/commandExecution/requestApproval", "params": {}}])
def test_any_tool_activity_kills_the_brain(ev):
    b = brain([ev])
    with pytest.raises(BrainError, match="tool activity"): list(b.reply("hi"))
    assert b.tainted and b.closed
    with pytest.raises(BrainError): list(b.reply("again"))


def test_brain_timeout():
    with pytest.raises(BrainError, match="timeout"): list(brain([]).reply("hi"))


def test_note_is_saved_privately(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path); (tmp_path / "data").mkdir()
    app = live.App.__new__(live.App); app.save = False
    conv = type("C", (), {"heard": ["hello"]})()
    app.brain = FakeBrain([["Ravi called.", "[END]"]]); app.summary(conv, "+910000000042")
    app.brain = FakeBrain([BrainError("usage limit")]); app.summary(conv, "")
    f = tmp_path / "data/messages.md"; t = f.read_text()
    assert f.stat().st_mode & 0o777 == 0o600
    assert "+910000000042\nRavi called." in t and "unknown number" in t and "Caller said: hello" in t


def app(service=True, **calls):
    a = live.App.__new__(live.App); a.calls = {k: {"State": v} for k, v in calls.items()}; a.ags = {"/ag1": {}}
    a.INTERACTIVE, a.worker, a.sent = not service, None, []
    a.command = a.sent.append; a.log = lambda m: None
    return a


@pytest.mark.parametrize("state,want", [("incoming", ["a"]), ("active", []), ("disconnected", [])])
def test_auto_answer_only_if_still_ringing(state, want):
    a = app(c=state); assert a.auto_answer("c") is False and a.sent == want


def test_auto_answer_skips_ended_call_and_busy_ai():
    a = app(c="incoming"); a.auto_answer("gone"); a.worker = object(); a.auto_answer("c"); assert a.sent == []


def test_bluetooth_loss_ends_its_calls():
    a = app(); a.calls = {"/ag1/call1": {"State": "active"}}
    params = type("P", (), {"unpack": lambda s: ("/ag1", [live.hp.AG])})()
    a.on_signal(None, None, "/", None, "InterfacesRemoved", params)
    assert a.calls == {} and a.ags == {}


def test_service_never_logs_conversations(capsys):
    a = app(); [a.say_log(w, "secret") for w in ("AI", "CALLER", "MESSAGE FOR HARI")]; a.say_log("CALL", "fine")
    out = capsys.readouterr().out; assert "secret" not in out and "fine" in out
