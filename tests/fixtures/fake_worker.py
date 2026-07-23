"""Small worker process used by supervisor end-to-end tests."""

from __future__ import annotations

import argparse
import sys
import time


parser = argparse.ArgumentParser()
parser.add_argument("--sleep", type=float, default=0)
parser.add_argument("--exit-code", type=int, default=0)
parser.add_argument("--stdout", default="")
parser.add_argument("--stderr", default="")
args = parser.parse_args()

if args.stdout:
    print(args.stdout, flush=True)
if args.stderr:
    print(args.stderr, file=sys.stderr, flush=True)
time.sleep(args.sleep)
raise SystemExit(args.exit_code)
