"""Logging and a per-stage run summary.

Brief: "When the API fails or limits you, your pipeline keeps going and logs what happened."
So every stage records counts, and every failure is a line in the log AND a number in the
summary. The summary is also what `gtm verify` checks, so the numbers must balance.
"""
import json
import logging
import sys
from pathlib import Path

LOG = logging.getLogger("gtm")


def setup_logging(log_file=None, level=logging.INFO):
    """Log to the console and, if given, to a file. Safe to call twice."""
    LOG.handlers.clear()
    LOG.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    LOG.addHandler(console)

    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
        handler.setFormatter(fmt)
        LOG.addHandler(handler)
    return LOG


class RunSummary:
    """Counts per stage, written to run_summary.json.

    Deliberately a plain nested dict: a colleague can read the file without reading this class.
    """

    def __init__(self):
        self.data = {}

    def set(self, stage, **counts):
        self.data.setdefault(stage, {}).update(counts)

    def bump(self, stage, key, by=1):
        section = self.data.setdefault(stage, {})
        section[key] = section.get(key, 0) + by

    def get(self, stage, key, default=0):
        return self.data.get(stage, {}).get(key, default)

    def log_stage(self, stage):
        counts = ", ".join(f"{k}={v}" for k, v in self.data.get(stage, {}).items())
        LOG.info("%-10s %s", stage, counts)

    def write(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        return path
