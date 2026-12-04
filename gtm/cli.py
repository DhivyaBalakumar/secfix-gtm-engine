"""One command per task, as the brief requires.

    python -m gtm task1                 build the BDR account and contact lists
    python -m gtm task1 --companies next_week.csv   merge a new file into what we know
    python -m gtm verify                check the output files against the brief's rules
"""
import argparse

from gtm import config

DEFAULTS = {
    "companies": "starter_kit/companies.csv",
    "customers": "starter_kit/customers.csv",
    "competitors": "starter_kit/competitors.csv",
    "out": "outputs/task1",
}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="gtm", description="Secfix GTM engine")
    sub = parser.add_subparsers(dest="command", required=True)

    task1 = sub.add_parser("task1", help="build the account and contact lists for the BDRs")
    task1.add_argument("--companies", default=DEFAULTS["companies"])
    task1.add_argument("--customers", default=DEFAULTS["customers"])
    task1.add_argument("--competitors", default=DEFAULTS["competitors"])
    task1.add_argument("--out", default=DEFAULTS["out"])
    task1.add_argument("--week", default=None,
                       help="ISO week to assign, e.g. 2026-W11. Defaults to the week of TODAY.")
    task1.add_argument("--state-db", default=None,
                       help="override the SQLite state file (tests and dry runs)")

    verify = sub.add_parser("verify", help="check the output files against the brief's rules")
    verify.add_argument("--out", default=DEFAULTS["out"])
    verify.add_argument("--customers", default=DEFAULTS["customers"])
    verify.add_argument("--competitors", default=DEFAULTS["competitors"])

    args = parser.parse_args(argv)

    if args.command == "task1":
        if not config.API_KEY:
            parser.error("DATANEST_API_KEY is not set. Copy .env.example to .env and fill it in, "
                         "or export the variable.")
        from gtm.task1 import pipeline
        pipeline.run(args.companies, args.customers, args.competitors, args.out,
                     week=args.week, state_db=args.state_db)
        return 0

    from gtm.verify.report import run_all
    return run_all(args.out, args.customers, args.competitors)
