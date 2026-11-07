#!/usr/bin/env bash
# Rebuild the workflow JSON, import it into the demo n8n on the server, publish the test-facing
# workflows and start ONLY the demo n8n container again (the clinic stack is never touched).
# n8n is stopped while the CLI runs: importing into a live SQLite database was flaky.
#   bash deploy/push_workflows.sh
set -euo pipefail
cd "$(dirname "$0")/.."
SSHK="/c/Program Files/Git/usr/bin/ssh.exe"
KEY="$USERPROFILE/.ssh/id_ed25519_n8n"
OPTS=(-i "$KEY" -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3
      -o UserKnownHostsFile="$USERPROFILE/.ssh/known_hosts" -o StrictHostKeyChecking=yes)
HOST=ksu@YOUR_SERVER_IP
RUN="cd /opt/n8n-demo; sudo docker compose run --rm -T --no-deps --entrypoint sh demo-n8n -c"
srv_n()  { timeout 240 "$SSHK" -n "${OPTS[@]}" "$HOST" "$1"; }          # no stdin
srv_in() { timeout 240 "$SSHK" "${OPTS[@]}" "$HOST" "$1" < "$2"; }       # stdin from file

python -I workflows/build_workflows.py >/dev/null 2>&1
python -I workflows/check_js.py
srv_n "cd /opt/n8n-demo; sudo docker compose stop demo-n8n >/dev/null 2>&1; echo n8n stopped"
for f in 04_error 03_file 02_message 01_intake 01b_harness 06_control 07_form 05_metrics; do
  out=$(srv_in "$RUN 'cat > /tmp/wf.json && n8n import:workflow --input=/tmp/wf.json 2>&1'" workflows/$f.json | grep -v license || true)
  echo "$f: $(echo "$out" | grep -E 'Successfully|rror' | tail -1)"
done
# 05 (schedule) is published by hand once Slack is confirmed; 01 (IMAP) is live
for id in wfError000000001 wfFile0000000001 wfMessage0000001 wfHarness0000001 wfControl00000001 wfForm00000000001 wfIntake00000001; do
  srv_n "$RUN 'n8n publish:workflow --id=$id 2>&1'" | grep -E "Publishing|rror" || true
done
srv_n "cd /opt/n8n-demo; sudo docker compose up -d demo-n8n >/dev/null 2>&1; for i in \$(seq 1 40); do curl -fsS http://127.0.0.1:5679/healthz >/dev/null 2>&1 && echo n8n-demo up && break; sleep 2; done"
