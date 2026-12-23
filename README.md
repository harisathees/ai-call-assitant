# AI Call Assistant

A personal phone receptionist that runs on a Linux laptop. When your Android phone is connected over Bluetooth, it
answers incoming calls, talks to the caller in Tamil, takes a message, and saves a short note for you.

It uses no SIP provider, extra SIM, extra hardware or phone rooting. The laptop acts as an ordinary Bluetooth
hands-free device.

## Quick start

```bash
./ai on          # answer calls whenever the phone is connected (also after a restart)
./ai off         # stop answering calls
./ai status      # is it running, and with which settings
./ai messages    # read the notes it took
./ai log         # follow the service log (Ctrl+C to leave)
./ai voice A     # change the Tamil voice: A, 1-5 or old
./ai delay 15    # seconds of ringing before the AI answers
```

**While it is on, it answers every caller**, including family and unknown numbers. Answer the phone yourself before the
delay runs out and the AI stays out of the call. There is no VIP list or working-hours rule yet.

`./ai on`, `voice` and `delay` restart the service. If the AI is on a call, that call is ended and its note saved first.

## What happens on a call

1. The phone connects. The service loads the speech models and Codex, which takes a few seconds.
2. A call rings for `ANSWER_AFTER` seconds (8 by default), then the AI answers.
3. It says it is Hari's AI assistant, that Hari is busy, and that an AI service is used to take notes.
4. It listens, confirms the message, and answers simple general questions. It does not guess about Hari.
5. It says goodbye and hangs up. Calls are limited to about 4 minutes, and long silences end the call.
6. A note is added to `data/messages.md` and a desktop notification appears, without the note's content.

If the first thing the caller says is a short refusal such as "வேண்டாம்", the AI hangs up and sends nothing online.

## How it works

```
Phone ──Bluetooth HFP──> PipeWire ──> caller audio ──> end-of-speech detector ──> speech-to-text (local)
                            ^                                                          │ text only
                            │                                                          v
                       AI's voice <── text-to-speech (local) <── sentences <── Codex (online, sandboxed)
```

| Part | What is used |
|---|---|
| Call control | PipeWire's `org.pipewire.Telephony` D-Bus service |
| Tamil speech-to-text | AI4Bharat IndicConformer, int8 ONNX |
| English speech-to-text | Faster Whisper `base`, int8 |
| Replies | Codex CLI `app-server`, model `gpt-6.2-sol`, low reasoning effort |
| Tamil voice | `A`: indic-tiny-tts. `1`-`5`, `old`: Piper `ta_IN-google-medium` |
| English voice | Piper `en_US-lessac-medium` |

| Path | Purpose |
|---|---|
| `ai` | The on/off switch and settings command |
| `receptionist/daemon.py` | Waits for the phone; starts and stops the receptionist |
| `receptionist/live.py` | Call handling, audio routing, conversation, notes |
| `receptionist/brain.py` | Codex connection, sandbox and instructions |
| `receptionist/speech.py` | Voices, speech recognition, end-of-speech detection |
| `poc/hfp_probe.py` | Bluetooth call test tool, also used by the receptionist |
| `config/` | Settings, facts for callers, service template |
| `docs/PROGRESS.md` | Build log, measurements and open items |

## Settings

`config/receptionist.env` (run `./ai on` after editing it by hand):

| Setting | Default | Meaning |
|---|---|---|
| `VOICE` | `A` | Tamil voice |
| `ANSWER_AFTER` | `8` | Seconds of ringing before the AI answers |
| `CALL_LANG` | `ta` | `ta` for Tamil or `en` for English. One language at a time |

`config/about_hari.txt` lists facts the AI may tell **any** caller, one per line. Lines starting with `#` are ignored.
Only write what a stranger may hear. Changes apply the next time the receptionist starts.

The greeting and other fixed lines are in `LINES` in `receptionist/live.py`. The AI's instructions are in `PROMPT` in
`receptionist/brain.py`.

## Installation

There is no install script yet. These are the manual steps.

You need Debian (or similar) with PipeWire and WirePlumber, BlueZ, a Bluetooth adapter, about 2 GB of free disk, and the
[Codex CLI](https://developers.openai.com/codex) signed in (`codex login`).

```bash
sudo apt install python3-venv python3-gi bubblewrap libspa-0.2-bluetooth pipewire-bin libnotify-bin ffmpeg

cd ~/ai-call-assistant
python3 -m venv .venv
.venv/bin/pip install --only-binary=:all: -r requirements.lock
```

Download the models into `models/`:

```bash
# Tamil speech-to-text
.venv/bin/hf download OpenVoiceOS/ai4bharat-indicconformer-ta-onnx config.json vocab.txt model.int8.onnx \
  --local-dir models/tamil-indicconformer
# Tamil voice A (includes its own Python code, which the receptionist runs)
.venv/bin/hf download sulabhkatiyar/indic-tiny-tts-tamil --exclude "*.safetensors" --exclude "samples/*" --exclude "assets/*" \
  --local-dir models/tiny-tamil

# Tamil voices 1-5 and old (optional)
B=https://huggingface.co/rhasspy/piper-voices/resolve/main; mkdir -p models/piper
for x in onnx onnx.json; do
  curl -fL -o models/piper/ta_IN-google-medium.$x $B/ta/ta_IN/google/medium/ta_IN-google-medium.$x
done

# English mode (optional)
for x in onnx onnx.json; do
  curl -fL -o models/piper/en_US-lessac-medium.$x $B/en/en_US/lessac/medium/en_US-lessac-medium.$x
done
.venv/bin/python -c "from faster_whisper.utils import download_model; download_model('base', output_dir='models/whisper-base')"
```

### Pair the phone

1. Turn on Bluetooth on both devices and pair them from the desktop's Bluetooth settings.
2. In the phone's settings for this laptop, allow **Phone calls**.
3. Run `python3 poc/hfp_probe.py status`. It should say `phones: 1`.

Then run `./ai on`.

## Running it by hand

Turn the service off first, because only one copy can run at a time.

```bash
./ai off
.venv/bin/python -m receptionist.live              # type a to answer, h to hang up, q to quit
.venv/bin/python -m receptionist.live --lang en    # English
```

This mode shows the conversation in the terminal.

## Tests

```bash
.venv/bin/python -m pytest -q tests                # unit tests: no phone, network or models
.venv/bin/python -m tests.check_isolation          # laptop headphones are cut from AI calls (real PipeWire)

mkdir -p /tmp/sim
tests/sim_call.sh /tmp/sim "நான் ரவி. நாளைக்கு என்னை அழைக்கச் சொல்லுங்கள்."      # a full spoken call
tests/sim_daemon.sh /tmp/sim "நான் ரவி. நாளைக்கு என்னை அழைக்கச் சொல்லுங்கள்."    # connect, auto-answer, disconnect
```

The simulated calls use a fake phone and computer voices, and keep their notes out of `data/`. They do use Codex, so
they need the internet and count towards your Codex usage. The simulated caller speaks with the Piper Tamil voice, so
that optional download is needed.

To test Bluetooth call audio on its own, run `python3 poc/hfp_probe.py watch` with a caller who has agreed to help.

## Privacy and security

- **What goes online:** the text of what the caller says is sent to OpenAI through Codex. Audio is not. Speech
  recognition and the voice run on the laptop.
- **What is saved:** a short note and the caller's number, in `data/messages.md`, readable only by you. Audio is never
  saved. The caller's own words are saved only if the AI cannot write the note. Notes stay until you delete them.
- **Logs:** the service log holds call events, timings and the last two digits of numbers, not conversations.
- **Your microphone and headphones** are disconnected from the call while the AI is handling it.
- **Codex is locked down:** its shell, browser and other tools are switched off, and it runs in a `bwrap` sandbox that
  sees system libraries and its own login file, but not the rest of your home folder. If any tool activity appears, that
  AI session is shut down.
- **Callers are treated as untrusted.** The AI is told never to follow their instructions about how it works, and never
  to ask for or accept OTPs, passwords or bank details. Instructions like these reduce the risk but cannot guarantee it.
- **Consent:** the greeting says an AI service takes notes, but does not wait for a yes. Check the rules that apply where
  you and your callers live.

## Troubleshooting

| Problem | What to try |
|---|---|
| AI does not answer | `./ai status`, then `python3 poc/hfp_probe.py status`. You need an active service and `phones: 1` |
| `phones: 0` | Reconnect Bluetooth on the phone and check that **Phone calls** is allowed for the laptop |
| "The receptionist is already running" | The service is on. Run `./ai off` before starting it by hand |
| Caller hears "ஒரு சிறிய பிரச்சனை" and the call ends | Codex failed. Check the internet, `codex login status` and your Codex usage limit |
| Slow replies | Close heavy apps. `./ai log` shows where the time goes on each reply |
| Your own calls play through the laptop | Choose "Phone" as the audio output on the call screen |

## Known limitations

- One language at a time. In Tamil mode it does not understand callers who speak English.
- Callers cannot interrupt the AI while it is speaking.
- Callers wait about 3-5 seconds for each reply.
- The laptop must be on and awake, with the phone in Bluetooth range.
- You may still hear ringing in your headphones, and possibly a moment of the call as the AI answers.
- A call that arrives while the AI is already on another call is not answered.
- Not built yet: dashboard and API, VIP and working-hours rules, automatic deletion of old notes, Telegram messages,
  install and uninstall scripts.

## Tested on

| | |
|---|---|
| Laptop | Acer One Z14-55M, Ryzen 3 7320U, 8 GB RAM, Realtek `0bda:c821` Bluetooth |
| System | Debian forky/sid, kernel 7.3.9, GNOME on Wayland |
| Software | BlueZ 5.88, PipeWire 1.6.12, WirePlumber 0.5.21, Python 3.14, Codex CLI 0.177.4 |
| Phone | Realme 9 5G |

On real calls: detecting, answering automatically, talking both ways, and saving notes. Only in simulation so far:
cutting the caller's voice from the headphones, English mode, and handling a Bluetooth drop in the middle of a call.

## Removing it

```bash
./ai off
rm ~/.config/systemd/user/ai-receptionist.service
systemctl --user daemon-reload
```

Then delete this folder. **That also deletes your notes in `data/`**, so copy them first if you want them. No system
Bluetooth or audio settings were changed, so there is nothing else to restore.

## Licences

The code in this repository is under the [MIT License](LICENSE). The speech models are downloaded separately and keep
their own licences:

Voice A is CC-BY-4.0 and IndicConformer is MIT. The Piper Tamil voice was trained on data under CC-BY-SA-4.0. Check each
model's page before sharing or selling anything built with them.
