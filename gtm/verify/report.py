"""`python -m gtm verify --out outputs/task1` -> PASS, or exactly what is wrong.

Exit code 0 means every check passed, 1 means at least one failed, so this can sit in CI.
"""
import csv
import json
from pathlib import Path

from gtm.task1 import load
from gtm.verify.checks import ALL_CHECKS

MAX_SHOWN = 10


def _read_csv(path):
    path = Path(path)
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def collect(out_dir, customers_path, competitors_path):
    out = Path(out_dir)
    summary_path = out / "run_summary.json"
    return {
        "accounts": _read_csv(out / "accounts.csv"),
        "contacts": _read_csv(out / "contacts.csv"),
        "excluded": _read_csv(out / "excluded.csv"),
        "review": _read_csv(out / "review.csv"),
        "summary": json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {},
        "customers": load.read_customers(customers_path),
        "competitors": load.read_competitors(competitors_path),
    }


def run_all(out_dir, customers_path, competitors_path, printer=print):
    data = collect(out_dir, customers_path, competitors_path)
    if not data["accounts"]:
        printer(f"FAIL  no accounts.csv in {out_dir} -- run `python -m gtm task1` first")
        return 1

    failures = 0
    printer(f"verifying {out_dir}: {len(data['accounts'])} accounts, "
            f"{len(data['contacts'])} contacts\n")
    for check in ALL_CHECKS:
        problems = check(data)
        name = check.__name__.replace("check_", "").replace("_", " ")
        if problems:
            failures += 1
            printer(f"  FAIL  {name} ({len(problems)} problems)")
            for problem in problems[:MAX_SHOWN]:
                printer(f"          - {problem}")
            if len(problems) > MAX_SHOWN:
                printer(f"          ... and {len(problems) - MAX_SHOWN} more")
        else:
            printer(f"  ok    {name}")

    printer("")
    if failures:
        printer(f"FAILED: {failures} of {len(ALL_CHECKS)} checks")
        return 1
    printer(f"PASSED: all {len(ALL_CHECKS)} checks")
    return 0
