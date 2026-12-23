# Progress (updated 2026-12-23)

- [x] 1 Audit environment
- [x] 2 Verify compatibility (software side; radio and phone untested)
- [x] 3 Back up settings (`backups/`)
- [ ] 4 Install dependencies: needs sudo (python3-venv, espeak-ng)
- [ ] 5 Configure Bluetooth: radio soft-blocked, phone not paired
- [ ] 6 Call-audio proof of concept: `poc/hfp_probe.py` passes against a mock phone; NOT yet run on a real call
- [ ] 7-15 Not started; gated on step 6

## Audited facts
| Item | Expected | Actual |
|---|---|---|
| Laptop | Dell Latitude 5320 | Acer One Z14-55M, Ryzen 3 7320U (4c/8t, AVX2, no AVX-512/VNNI) |
| OS | Debian 13 | Debian forky/sid with trixie repos also enabled, kernel 7.3.9 |
| Desktop | XFCE | GNOME on Wayland |
| RAM / disk | - | 7.1 GiB (about 1.1 available, 5.9 GiB swap used) / 2.8 GB free |
| Bluetooth | - | Realtek 0bda:c821 (combo with RTL8821CE Wi-Fi), soft-blocked |
| Audio | - | BlueZ 5.88, PipeWire 1.6.12, WirePlumber 0.5.21 |
| HFP | - | Hands-Free role registered, `org.pipewire.Telephony` live; no config change needed so far |
| Python / Node | - | 3.14.11 (no pip/venv) / 24.24.0 |
| AI engine | Claude CLI | **Codex CLI 0.177.4** (user decision 2026-12-23), logged in with ChatGPT |

## AI engine: Codex (replaces Claude everywhere in the spec)
Measured 2026-12-23, `codex exec`, low reasoning effort, one run each: English 6.2 s, Tamil 6.8 s (whole process, no speech).
Flags: `--ignore-user-config --ignore-rules --ephemeral --skip-git-repo-check -s read-only`, web search off, and `--disable` for
shell_tool, unified_exec, code_mode_host, apps, plugins, remote_plugin, browser_*, in_app_browser, computer_use, image_generation,
view_image, multi_agent, hooks, tool_suggest, goals, sleep_tool, shell_snapshot, skill_mcp_dependency_install.
Canary file: normal Codex read it; locked-down Codex did not (2 attempts).
TODO before live use:
- [ ] Sub-agent tools (`collaboration.spawn_agent`) were still listed despite `multi_agent` off: remove or prove harmless
- [ ] Add OS-level sandbox hiding the home directory; fail closed if any tool event appears
- [ ] Cut latency (persistent process, streaming, faster model)

## Update 2026-12-23 (phone paired)
- [x] Step 4: python3-venv, espeak-ng, `.venv` (requirements.lock), Whisper base + small in `models/`
- [x] Step 5: Realme 9 5G paired, trusted, connected; PipeWire lists it as an HFP Audio Gateway
- [x] Step 6: real call PASSED (poc/results/poc-20261223-004847.json): detected, answered over D-Bus, RX -32.7 dBFS, beeps heard, mSBC 16 kHz. Laptop-side hang-up not yet proven live
- STT at simulated phone quality, 4 FLEURS clips per language, 4 threads, laptop under normal desktop load:
  base English 2.5 s per 8.7 s clip, CER 12%; small English 7.0 s, CER 10%; base Tamil 18.5 s per 11.9 s clip, CER 66% (unusable).
  small Tamil: default settings did not finish within the 200 s limit; see bench/tamil_quick.py for retries-off timing.

## Update 2026-12-23: Tamil voice agent works in simulation, NOT yet on a real call
Run: `.venv/bin/python -m receptionist.live` (`--lang en` for English, `--auto N` to answer every call after N s)
- [x] Codex `app-server` in bwrap (sees only its login file); any tool event ends the AI session (unit tested)
- [x] Tamil STT: IndicConformer int8, CER 3-5% on 4 FLEURS clips at simulated phone quality, 1.4-2.3 s per 11-14 s
      (public clips; may be easier than real callers). Replaces Whisper for Tamil; Whisper base kept for English
- [x] Tamil TTS: Piper ta_IN-google-medium
- [x] Simulated Tamil calls: replies start 2.6-4.8 s after the caller stops (includes the 0.7 s pause detector)
- [x] Laptop mic cut from AI calls (simulation: audible only before pickup)
- [x] Notes in data/messages.md (0600, git-ignored); no audio or transcript saved unless the AI summary fails
- User decision: greeting gives a notice and asks for the message, instead of a yes/no consent question; refusals end the call
- [ ] Real call test, laptop-side hang-up on the real phone
- [ ] Caller interrupting the AI, English/Tamil auto-switching
- [ ] Backend, dashboard, auto-answer rules, Telegram, service, install/rollback scripts, README

## Update 2026-12-23: real Tamil call
- [x] Real call test: user reports it works; a real note was saved
- [x] Younger voices: `--voice 1..5` (default 1), `old` = previous voice; samples in voice-samples/. User has not picked one yet

## Update 2026-12-23: automatic mode (user asked for it; enabled)
- [x] `./ai on|off|status|messages|log|voice N|delay S`; systemd user service `ai-receptionist`, enabled at startup
- [x] Loads only while the phone is connected; auto-answers after ANSWER_AFTER (8 s); no conversation text in the journal
- [x] Simulated: connect -> auto-answer -> note -> disconnect. Unit tests: Bluetooth loss mid-call, call already answered by the user
- [ ] Not yet seen on the real phone: automatic answer, reconnect after reboot
- [ ] VIP exclusions and working hours

## Update 2026-12-23: voice A and silent headphones
- [x] Default Tamil voice is A (indic-tiny-tts, models/tiny-tamil); user picked it. `./ai voice 1` goes back
- [x] AI calls are cut from the laptop's headphones/speakers as well as its microphone (tests/check_isolation.py, real PipeWire)
- [ ] Ringing, and up to about 1 s if the system relinks mid-call, can still be heard; not yet checked on a real call
- [x] Real call answered automatically with voice A (3 replies, caller waited 3.2-3.7 s)
