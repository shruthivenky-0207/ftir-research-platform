#!/bin/zsh
# Run one SQL statement on the Serverless Starter Warehouse and print rows. Usage: dbsql.sh "<SQL>"
export DATABRICKS_CONFIG_PROFILE=${DATABRICKS_CONFIG_PROFILE:-HOUSE_OF_MINDS_FREE}
WH=cf173e33d1a9762c
python3 - "$1" "$WH" <<'PY'
import json, subprocess, sys, time
sql, wh = sys.argv[1], sys.argv[2]
def api(method, path, body=None):
    cmd = ["databricks", "api", method, path] + (["--json", json.dumps(body)] if body else [])
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)
r = api("post", "/api/2.0/sql/statements", {"warehouse_id": wh, "statement": sql, "wait_timeout": "50s"})
while r["status"]["state"] in ("PENDING", "RUNNING"):
    time.sleep(5); r = api("get", f"/api/2.0/sql/statements/{r['statement_id']}")
st = r["status"]
if st["state"] != "SUCCEEDED":
    print("ERROR:", st.get("error", st)); sys.exit(1)
cols = [c["name"] for c in r.get("manifest", {}).get("schema", {}).get("columns", [])]
if not cols:
    print("OK (no result set)"); sys.exit(0)
for row in r.get("result", {}).get("data_array", []) or []:
    print(dict(zip(cols, row)))
PY
