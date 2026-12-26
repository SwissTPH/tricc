#!/usr/bin/env python3
"""Generate the files of ``@tricc/lang`` that come from code (feature/20261226-function-registry.md §3).

    python scripts/gen-lang.py           # writes tricc_oo/lang/functions.json (and the texts)
    python scripts/gen-lang.py --check   # fails (exit 1) when a committed file is not up to date

Run with the repository on the Python path (``pip install -e .`` or ``PYTHONPATH=.``).
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tricc_oo.lang import generate  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail when a generated file is not up to date")
    args = parser.parse_args(argv)
    if args.check:
        stale = generate.stale()
        for path in stale:
            print(f"not up to date: {os.path.relpath(path)} (run scripts/gen-lang.py)", file=sys.stderr)
        if not stale:
            print("lang: generated files up to date")
        return 1 if stale else 0
    for path in generate.write():
        print(f"wrote {os.path.relpath(path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
