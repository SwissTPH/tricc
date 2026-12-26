#!/usr/bin/env python3
"""Generate the capability statements from the output strategy classes (feature/20261226-statements-from-code.md):
flattened, from each strategy's ``capabilities`` declaration and its registered writers
(feature/20261226-function-registry.md §3), with their package.json.

    python scripts/gen-capabilities.py           # writes capabilities/<dir>/statement.json and package.json,
                                                 # capabilities/statement.schema.json and tricc_oo/data/capabilities/
    python scripts/gen-capabilities.py --check   # fails (exit 1) when a committed file is not up to date

The versions are never generated: bump package.json (it is kept) and the CHANGELOG when a statement
changes (scripts/check-npm-packages.mjs). A plugin strategy generates its own statement the same way:
import the module that registers it and point at the folder for ``<dir>/statement.json``:

    python scripts/gen-capabilities.py --import my_plugin.strategies --root path/to/capabilities --no-builtin-copies

Run with the repository on the Python path (``pip install -e .`` or ``PYTHONPATH=.``).
"""

import argparse
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tricc_oo.strategies  # noqa: E402,F401  (registers the built-in strategies)
from tricc_oo.strategies.output import statements  # noqa: E402
from tricc_oo.strategies.output.capabilities import declared_classes  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail when a generated file is not up to date")
    parser.add_argument("--root", default=statements.CAPABILITIES_DIR, help="folder of <dir>/statement.json")
    parser.add_argument("--import", dest="modules", action="append", default=[],
                        help="a module registering more output strategies (a plugin); repeatable")
    parser.add_argument("--no-builtin-copies", action="store_true",
                        help="do not write the copies tricc_oo ships (tricc_oo/data/capabilities)")
    args = parser.parse_args(argv)
    for module in args.modules:
        importlib.import_module(module)
    builtin = None if args.no_builtin_copies else statements.BUILTIN_DIR
    classes = None  # the built-in strategies (none under another --root)
    if args.modules:  # only the plugin's
        classes = [
            k for k in declared_classes()
            if any(k.__module__ == m or k.__module__.startswith(m + ".") for m in args.modules)
        ]
    if args.check:
        stale = statements.stale(args.root, builtin, classes)
        for path in stale:
            print(f"not up to date: {os.path.relpath(path)} (run scripts/gen-capabilities.py)", file=sys.stderr)
        if not stale:
            print("capabilities: generated statements up to date")
        return 1 if stale else 0
    for path in statements.write(args.root, builtin, classes):
        print(f"wrote {os.path.relpath(path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
