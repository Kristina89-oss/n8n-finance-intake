"""Syntax-checks every Code node of every generated workflow with `node --check` (run before deploying)."""
import json, subprocess, sys, tempfile, os
from pathlib import Path

bad = 0
for f in sorted(Path(__file__).parent.glob("0*.json")):
    for n in json.loads(f.read_text(encoding="utf-8"))["nodes"]:
        if n["type"].endswith(".code"):
            tmp = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8")
            tmp.write("async function x(){" + n["parameters"]["jsCode"] + "\n}")
            tmp.close()
            r = subprocess.run(["node", "--check", tmp.name], capture_output=True, text=True)
            os.unlink(tmp.name)
            if r.returncode:
                bad += 1
                print(f"{f.name} / {n['name']}: {r.stderr.strip().splitlines()[-1]}")
print("all Code nodes OK" if not bad else f"{bad} broken Code node(s)")
sys.exit(1 if bad else 0)
