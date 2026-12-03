#!/usr/bin/env python3
"""Location-independent publishing launcher for Terminal, launchd and cron."""
import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parent / "data")
    args, remaining = parser.parse_known_args()
    # storage resolves its root at import time: set both names before importing it.
    os.environ["CLIPFARM_DATA"] = str(args.data.expanduser().resolve())
    os.environ["FRAMEFOLD_DATA"] = os.environ["CLIPFARM_DATA"]
    os.umask(0o077)
    from framefold.publisher import main as dispatch
    return dispatch(remaining)


if __name__ == "__main__":
    raise SystemExit(main())
