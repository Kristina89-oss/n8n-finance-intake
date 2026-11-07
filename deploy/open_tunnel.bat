@echo off
rem Opens http://localhost:5679 -> demo n8n on the server (not exposed to the internet).
rem Keep this window open while you work; close it to disconnect.
echo Tunnel to demo n8n: open http://localhost:5679 in your browser. Ctrl+C to stop.
"C:\Program Files\Git\usr\bin\ssh.exe" -N -L 5679:127.0.0.1:5679 -i "%USERPROFILE%\.ssh\id_ed25519_n8n" -o UserKnownHostsFile="%USERPROFILE%\.ssh\known_hosts" -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 ksu@YOUR_SERVER_IP
