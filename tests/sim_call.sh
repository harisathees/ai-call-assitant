#!/bin/bash
# Full spoken call against a fake phone on a private D-Bus. usage: [QUIT_AT=SECONDS] sim_call.sh OUTDIR LINE...
cd "$(dirname "$0")/.." || exit 1
O=$1; shift; export MESSAGES_FILE="$O/messages.md"; export MOCK_SECONDS=${MOCK_SECONDS:-88} RING_MS=6000 PYTHONPATH=.
.venv/bin/python tests/sim_caller.py "$O/ear.wav" "$@" > "$O/sim.txt" 2>&1 & SIM=$!
export SIM O SIM_LANG
timeout 95 dbus-run-session -- bash -c '
  python3 poc/mock_phone.py & M=$!; sleep 0.5
  (while kill -0 $SIM 2>/dev/null; do echo || exit; [ -n "$QUIT_AT" ] && [ $SECONDS -ge $QUIT_AT ] && break; sleep 0.5; done; [ -n "$QUIT_AT" ] || sleep 2; echo q; [ -n "$QUIT_AT" ] && sleep 12) | timeout 90 .venv/bin/python -m receptionist.live --auto 1 --lang "${SIM_LANG:-ta}" > "$O/live.txt" 2>&1
  kill $M; sleep 3; kill $SIM 2>/dev/null'
wait $SIM; cat "$O/live.txt" "$O/sim.txt"
