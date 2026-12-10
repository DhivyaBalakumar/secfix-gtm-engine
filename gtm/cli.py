"""One command per task, as the brief requires.

    python -m gtm task1                 build the BDR account and contact lists
    python -m gtm task1 --companies next_week.csv   merge a new file into what we know
    python -m gtm verify                check the output files against the brief's rules
"""
import argparse
from pathlib import Path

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

    task2 = sub.add_parser("task2", help="write the follow-up email and one-pager for a call")
    task2.add_argument("--transcript", default="starter_kit/call_transcript.md")
    task2.add_argument("--company", default=None,
                       help="domain or name, if the transcript does not make it obvious")
    task2.add_argument("--out", default="outputs/task2")
    task2.add_argument("--state-db", default=None)

    app = sub.add_parser("app", help="open the AE's review screen in a browser")
    app.add_argument("--port", default="8501")

    verify = sub.add_parser("verify", help="check the output files against the brief's rules")
    verify.add_argument("--task", choices=("1", "2", "all"), default="all")
    verify.add_argument("--out", default=DEFAULTS["out"])
    verify.add_argument("--task2-out", default="outputs/task2")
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

    if args.command == "task2":
        if config.LLM_PROVIDER == "gemini":
            has_key, key_var = bool(config.GEMINI_API_KEY), "GEMINI_API_KEY"
        else:
            has_key, key_var = bool(config.ANTHROPIC_API_KEY), "ANTHROPIC_API_KEY"
        if not has_key:
            parser.error(f"{key_var} is not set. Put it in .env. "
                         "(The tests run without one; the real tool needs it.)")
        from gtm.task2 import pipeline as task2_pipeline
        result = task2_pipeline.run(args.transcript, args.out, company_hint=args.company,
                                    state_db=args.state_db)
        blocking = [p for p in result["problems"] if p["level"] == "blocking"]
        for item in result["problems"]:
            print(f"  {item['level'].upper():8s} {item['code']}: {item['message']}")
        print(f"\nemail:     {result['paths']['email']}")
        print(f"one-pager: {result['paths']['onepager_pdf']}")
        print(f"review:    {result['paths']['review']}")
        print("\nNothing has been sent. Open the review screen with `python -m gtm app`.")
        return 1 if blocking else 0

    if args.command == "app":
        import subprocess
        import sys
        script = str(config.ROOT / "gtm" / "task2" / "app.py")
        return subprocess.call([sys.executable, "-m", "streamlit", "run", script,
                                "--server.port", str(args.port)])

    from gtm.verify import task2_checks
    from gtm.verify.report import run_all

    code = 0
    if args.task in ("1", "all"):
        code |= run_all(args.out, args.customers, args.competitors)
    if args.task in ("2", "all"):
        if args.task in ("2",) or Path(args.task2_out).exists():
            print()
            code |= task2_checks.run_all(args.task2_out)
    return code
