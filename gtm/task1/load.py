"""Read the three input CSVs.

companies.csv is SEMICOLON-separated (the starter kit README says so, and the first line
confirms it). utf-8-sig handles a byte-order mark if a colleague re-saves the file from Excel.
"""
import csv
from pathlib import Path

from gtm.common.log import LOG


def _read(path, delimiter):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"input file not found: {path}")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=delimiter))
    LOG.info("read %s rows from %s", len(rows), path.name)
    return rows


def read_companies(path):
    return _read(path, ";")


def read_customers(path):
    """customers.csv: Customer, Domain, Customer since, Product (comma-separated)."""
    return _read(path, ",")


def read_competitors(path):
    """competitors.csv: Competitor, Domain (comma-separated)."""
    return _read(path, ",")
