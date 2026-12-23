"""Keeps every test case and what actually happened in eval/results.json, which the Evals page shows."""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PATH = Path(__file__).resolve().parent / "results.json"


def save(suite, rows, model):
    data = json.loads(PATH.read_text()) if PATH.exists() else {}
    data[suite] = {"run": f"{datetime.now(ZoneInfo('Asia/Kolkata')):%d %b %Y, %H:%M} IST", "model": model, "cases": rows}
    PATH.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
