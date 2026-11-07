#!/usr/bin/env bash
# Prints the current result tables from the demo n8n (runs on the server, no tunnel needed).
SSHK="/c/Program Files/Git/usr/bin/ssh.exe"
timeout 120 "$SSHK" -n -i "$USERPROFILE/.ssh/id_ed25519_n8n" -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3 \
  -o UserKnownHostsFile="$USERPROFILE/.ssh/known_hosts" -o StrictHostKeyChecking=yes ksu@YOUR_SERVER_IP \
  'cd /opt/n8n-demo/harness; T=$(cat deploy/.harness_token); curl -s -m 30 -H "X-Harness-Token: $T" http://127.0.0.1:5679/webhook/harness-report | python3 -c "
import sys,json
d=json.load(sys.stdin); d=d[0] if isinstance(d,list) else d
for k in (\"processed_messages\",\"exceptions\",\"audit_logs\",\"processed_files\"):
    print(\"==\",k,len(d[k]))
    for r in d[k][:60]: print({a:(str(b)[:230]) for a,b in r.items() if a not in (\"id\",\"createdAt\",\"updatedAt\",\"execution_id\",\"ts\",\"message_id\",\"received_at\")})
"'
