#!/usr/bin/env bash
# Runs the scenario harness ON the server (talks to the demo n8n on 127.0.0.1:5679, no tunnel needed).
#   bash harness/run_on_server.sh [run_scenarios.py args, e.g. --only S01,S02]
set -euo pipefail
cd "$(dirname "$0")/.."
SSHK="/c/Program Files/Git/usr/bin/ssh.exe"
OPTS=(-i "$USERPROFILE/.ssh/id_ed25519_n8n" -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3
      -o UserKnownHostsFile="$USERPROFILE/.ssh/known_hosts" -o StrictHostKeyChecking=yes)
HOST=ksu@YOUR_SERVER_IP
python -I generator/gen_docs.py >/dev/null
tar cf - generator/out harness/run_scenarios.py deploy/.harness_token | timeout 120 "$SSHK" "${OPTS[@]}" "$HOST" \
  "rm -rf /opt/n8n-demo/harness && mkdir -p /opt/n8n-demo/harness && tar xf - -C /opt/n8n-demo/harness && chmod 600 /opt/n8n-demo/harness/deploy/.harness_token"
timeout 1500 "$SSHK" -n "${OPTS[@]}" "$HOST" \
  "cd /opt/n8n-demo/harness && HARNESS_BASE=http://127.0.0.1:5679/webhook python3 harness/run_scenarios.py $*"
