"""Runs every file in tests/ and records each check it reports.    .venv/bin/python -m eval.code_tests"""
import subprocess, sys
from eval import record

ROOT = record.PATH.parent.parent


def run():
    rows = []
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        p = subprocess.run([sys.executable, "-m", f"tests.{f.stem}"], cwd=ROOT, capture_output=True, text=True, timeout=600)
        area = f.stem[5:].replace("_", " ").capitalize()
        passed = [l[3:] for l in p.stdout.splitlines() if l.startswith("ok ")]
        rows += [{"area": area, "case": c, "ok": True} for c in passed]
        if p.returncode: rows.append({"area": area, "case": "This test file stopped with an error", "ok": False, "actual": (p.stderr.strip().splitlines() or ["unknown"])[-1][:300]})
        elif not passed: rows.append({"area": area, "case": "All checks in this file", "ok": True})
    record.save("Code tests", rows, "no model: rules and code only")
    print(f"{sum(r['ok'] for r in rows)}/{len(rows)} code checks passed")


if __name__ == "__main__": run()
