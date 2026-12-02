"""Add every NSE trading day missing from the stored history, then exit.

Cheap to run often: it only downloads days after the stored history ends
(plus a short overlap), so it suits a daily scheduled task.

Usage (from the backend folder):
    .venv\\Scripts\\python scripts\\update_nse_history.py
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import nse_data  # noqa: E402
from app.services.universe import INSTRUMENTS  # noqa: E402


def main() -> int:
    stocks = [s for s, meta in INSTRUMENTS.items() if meta["kind"] != "index"]
    before = nse_data.status()["last_date"]
    result = nse_data.update_recent(stocks)
    after = nse_data.status()["last_date"]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    if result.get("error"):
        print(f"[{stamp}] update failed: {result['error']} (history still ends {before})", flush=True)
        return 1
    print(f"[{stamp}] {result.get('rows_added', 0)} rows added; history {before} -> {after}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
