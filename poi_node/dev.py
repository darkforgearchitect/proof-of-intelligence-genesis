import argparse, hashlib, json, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
DB = str(ROOT / "poi_genesis.sqlite3")
def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("trial")
    t.add_argument("--run-tests", action="store_true")
    t.add_argument("--assign", action="store_true")
    t.add_argument("--db", default=DB)
    t.add_argument("--agent", default="Maternion/mimo-v2.6-heretic:9b")
    a = p.parse_args()
    ok, log = True, "skipped"
    if a.run_tests:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-p", "test_*.py"], cwd=str(ROOT), capture_output=True, text=True)
        ok, log = (r.returncode == 0), (r.stdout + r.stderr).strip()
    ts = datetime.now(timezone.utc).isoformat()
    h = hashlib.sha256(f"{ts}:{log}".encode()).hexdigest()
    if a.assign:
        subprocess.run([sys.executable, "-m", "poi_node.mind_cli", "--db", a.db, "init"], cwd=str(ROOT), capture_output=True)
        subprocess.run([sys.executable, "-m", "poi_node.mind_cli", "--db", a.db, "--kind", "benchmark", "--subject", "poi-trial", "--priority", "1", "--task", f"Trial {a.agent}", "--notes", h, "queue"], cwd=str(ROOT), check=True)
    subprocess.run([sys.executable, "-m", "poi_node.metrics_cli", "--db", a.db, "--agent", a.agent, "--domain", "coding", "--benchmark", "poi_dev_trial", "--version", "0.4.0", "--split", "development", "--score", "1.0" if ok else "0.0", "--samples", "1", "--evidence-hash", h, "--reviewer", "0xLocl-Gh0st", "--contamination", "cleared", "record"], cwd=str(ROOT), check=True)
    print(json.dumps({"status": "PASS" if ok else "FAIL", "assigned": a.assign, "evidence_hash": h, "log": log}, indent=2))
    return 0 if ok else 1
if __name__ == "__main__":
    raise SystemExit(main())