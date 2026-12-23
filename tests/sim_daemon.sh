#!/bin/bash
# Phone connects -> call auto-answered -> phone disconnects -> receptionist unloads. usage: sim_daemon.sh OUTDIR LINE...
cd "$(dirname "$0")/.." || exit 1
O=$1; shift; export O MESSAGES_FILE="$O/messages.md" PYTHONPATH=. ANSWER_AFTER=2 RING_MS=9000 MOCK_SECONDS=${MOCK_SECONDS:-58}
rm -f "$MESSAGES_FILE"
.venv/bin/python tests/sim_caller.py "$O/ear.wav" "$@" > "$O/sim.txt" 2>&1 &
timeout 100 dbus-run-session -- bash -c '
  .venv/bin/python -u -m receptionist.daemon > "$O/daemon.txt" 2>&1 & D=$!
  sleep 3; python3 poc/mock_phone.py; sleep 12
  echo "receptionist processes after disconnect: $(pgrep -fc "receptionist.live --service")"
  kill $D; wait $D; echo "daemon exit $?"'
cat "$O/daemon.txt"; pkill -f tests/sim_caller.py; echo "--- note"; cat "$MESSAGES_FILE"
