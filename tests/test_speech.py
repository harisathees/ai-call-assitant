import numpy as np
from receptionist.speech import FRAME, RATE, Segmenter, resample


def frames(sec, amp):
    x = (np.random.default_rng(0).normal(0, 1, int(sec * RATE)) * amp).astype(np.int16)
    return [x[i:i + FRAME] for i in range(0, len(x) - FRAME, FRAME)]


def run(parts):
    s = Segmenter()
    return [u for p in parts for f in p if (u := s.feed(f)) is not None]


def test_one_utterance_per_pause():
    assert len(run([frames(1, 20), frames(1, 2000), frames(1, 20), frames(1, 2000), frames(1, 20)])) == 2


def test_short_gap_does_not_split():
    assert len(run([frames(1, 2000), frames(.3, 20), frames(1, 2000), frames(1, 20)])) == 1


def test_silence_and_clicks_ignored():
    assert run([frames(3, 20), frames(.1, 5000), frames(2, 20)]) == []


def test_resample_keeps_length_and_level():
    x = np.sin(2 * np.pi * 440 * np.arange(22050) / 22050) * 1000
    y = resample(x, 22050)
    assert len(y) == 16000 and abs(np.abs(y).max() - 1000) < 20
