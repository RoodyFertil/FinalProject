"""Command line: python -m ingredient_runway <demo|serve|backtest|tick>"""
from __future__ import annotations

import argparse
import os
import sys


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ingredient_runway", description="Ingredient Runway prototype")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the web app")
    s.add_argument("--db", default="runway.db")
    s.add_argument("--demo", action="store_true", help="seed demo data if the database is empty")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=5000)
    b = sub.add_parser("backtest", help="run the synthetic backtest")
    b.add_argument("--seed", type=int, default=7)
    b.add_argument("--out", default=None, help="write the markdown report here")
    d = sub.add_parser("demo", help="print the demo board in the terminal")
    args = p.parse_args(argv)

    if args.cmd == "backtest":
        from . import backtest
        text = backtest.render(backtest.run(seed=args.seed))
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text)
        print(text)
        return 0
    if args.cmd == "demo":
        from . import demo
        from .services import RunwayService
        svc = RunwayService()
        demo.seed(svc)
        mgr = svc.store.user_by_email("manager@demo.test")
        for r in svc.board(mgr):
            print(f"{r['name']:<16} {r['tier'] or r['status']:<20} runway={r['runway']} days_to_delivery={r['days']} "
                  f"conf={r['confidence']} reasons={r['reasons']}")
        return 0
    if args.cmd == "serve":
        from .web.app import create_app
        app = create_app(db_path=args.db, demo=args.demo, start_ticker=True)
        app.run(host=args.host, port=args.port)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
