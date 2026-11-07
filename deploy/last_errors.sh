#!/usr/bin/env bash
# Prints the most recent failed executions (workflow, failing node, error) from the demo n8n.
# Needs deploy/.n8n_api_key (create a short-lived key in Settings -> n8n API).
set -euo pipefail
cd "$(dirname "$0")/.."
K=$(tr -d '\r\n' < deploy/.n8n_api_key)
printf 'header = "X-N8N-API-KEY: %s"\nurl = "http://127.0.0.1:5679/api/v1/executions?status=error&includeData=true&limit=%s"\n' "$K" "${1:-6}" | \
timeout 120 "/c/Program Files/Git/usr/bin/ssh.exe" -i "$USERPROFILE/.ssh/id_ed25519_n8n" -o BatchMode=yes -o ConnectTimeout=15 \
  -o ServerAliveInterval=10 -o ServerAliveCountMax=3 -o UserKnownHostsFile="$USERPROFILE/.ssh/known_hosts" -o StrictHostKeyChecking=yes \
  ksu@YOUR_SERVER_IP 'curl -s -m 30 -K - | python3 -c "
import sys,json
d=json.load(sys.stdin)
for e in d.get(\"data\",[]):
    rd=(e.get(\"data\") or {}).get(\"resultData\") or {}
    err=rd.get(\"error\") or {}
    print(\"EXEC\",e[\"id\"],e.get(\"workflowId\"),\"last=\",rd.get(\"lastNodeExecuted\"),\"|\",str(err.get(\"message\"))[:400],\"|\",str(err.get(\"description\"))[:300])
"'
