from __future__ import annotations

import argparse
import sys

from peakfuel.config import DB_PATH

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="peakfuel", description="Peakfuel QuickShelf pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("crawl", help="Fetch QuickShelf into SQLite (resumable)")
    c.add_argument("--reset", action="store_true", help="Wipe jobs/pages and start over")

    sub.add_parser("check", help="Run data-quality checks on the current DB")
    sub.add_parser("eval", help="Run ask-box tool tests (no LLM required)")

    s = sub.add_parser("serve", help="Morning page + ask-box")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)

    args = p.parse_args(argv)

    if args.cmd == "crawl":
        from peakfuel.checks import run_checks
        from peakfuel.crawler import crawl, reset_crawl
        from peakfuel.db import connect

        storage = connect()
        if args.reset:
            reset_crawl(storage)
            print("reset", DB_PATH)
        result = crawl(storage)
        findings = run_checks(storage)
        print("quality findings:", len(findings))
        for f in findings:
            print(f"  [{f['severity']}] {f['code']}: {f['message']}")
        print("db:", DB_PATH)
        print(result)
        storage.close()
        return

    if args.cmd == "check":
        from peakfuel.checks import run_checks
        from peakfuel.db import connect

        storage = connect()
        findings = run_checks(storage)
        for f in findings:
            print(f"[{f['severity']}] {f['code']}: {f['message']}")
        storage.close()
        return

    if args.cmd == "eval":
        from peakfuel.eval_askbox import run_eval

        raise SystemExit(run_eval())

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("peakfuel.app:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
