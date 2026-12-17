"""
TRICC command-line entry point (``tricc`` console script).

A clinical project lives outside this repository. Put ``tricc.yaml`` next to the
drawings and run from that folder::

    tricc -o ./build

``-i`` defaults to the current working directory. Strategies, interventions, and
image caps come from ``tricc.yaml`` unless ``-I`` / ``-O`` override them.

``python tests/build.py`` remains the debug harness (launch.json matrix).
Google Drive file/folder URLs also belong in ``tricc.yaml`` ``segment:``.

``-i`` may also be a remote address handled by a source resolver
(feature/20261217-source-resolvers.md): a DrawTRICC project (``https://<host>/project/<id>``,
key in ``--api-key-file``, ``TRICC_API_KEY`` or ``auth/drawtricc.json``; ``--proposal`` /
``--version`` pick an open proposal or a tagged version), or what a plugin adds.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from typing import List, Optional

from tricc_oo.plugins import PluginError, describe
from tricc_oo.resolvers import ResolveContext, ResolverUsageError, SourceResolutionError, resolve_source
from tricc_oo.resolvers.registry import handling_resolvers
from tricc_oo.runner import run_project_build
from tricc_oo.strategies.registry import all_input_extensions

logger = logging.getLogger("default")

LEVELS = {
    "d": logging.DEBUG,
    "debug": logging.DEBUG,
    "i": logging.INFO,
    "info": logging.INFO,
    "w": logging.WARNING,
    "warning": logging.WARNING,
}


def _setup_logger(log_file: str, level: int) -> None:
    log = logging.getLogger("default")
    log.setLevel(level)
    formatter = logging.Formatter(
        "[%(asctime)s] {%(pathname)s:%(lineno)d} %(levelname)s - %(message)s"
    )
    file_handler = logging.FileHandler(log_file, mode="w+", encoding="utf-8")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    log.handlers.clear()
    log.addHandler(file_handler)
    log.addHandler(stream_handler)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tricc",
        description=(
            "Convert a TRICC project folder (draw.io + optional tricc.yaml) "
            "into XLSForm, CHT, OpenSRP, or other exports."
        ),
    )
    parser.add_argument(
        "-i",
        "--input",
        default=None,
        help="Project folder or file (default: current directory), or a TRICC platform project "
        "address (https://<host>/project/<id>). Looks for tricc.yaml / tricc.yml here.",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Output directory (default: ./output next to the project).",
    )
    parser.add_argument(
        "-I",
        dest="input_strategy",
        default=None,
        help="Input strategy name (overrides tricc.yaml input_strategy).",
    )
    parser.add_argument(
        "-O",
        dest="output_strategy",
        default=None,
        help="Output strategy name (replaces tricc.yaml output_strategies).",
    )
    parser.add_argument(
        "-T",
        dest="test_strategy",
        default=None,
        help="Optional test strategy (does not change deployable output).",
    )
    parser.add_argument(
        "--app-id",
        dest="app_ids",
        action="append",
        default=None,
        help="OpenSRP app id(s) the package is tagged for (repeat or comma-separate; "
        "overrides tricc.yaml outputs.opensrp.app_id).",
    )
    parser.add_argument(
        "-l",
        dest="log_level",
        default="i",
        help="Log level: d/i/w or debug/info/warning (default: i).",
    )
    parser.add_argument(
        "--proposal",
        default=None,
        help="Platform input: build the guideline with this open proposal merged (its tag).",
    )
    parser.add_argument(
        "--version",
        dest="version",
        default=None,
        help="Platform input: build this tagged version.",
    )
    parser.add_argument(
        "--api-key-file",
        default=None,
        help="Platform input: file holding the API key (default: the TRICC_API_KEY variable).",
    )
    parser.add_argument(
        "--list-plugins",
        action="store_true",
        help="List the registered resolvers and strategies with their origin, then exit.",
    )
    args = parser.parse_args(argv)
    if args.list_plugins:
        return args
    if args.proposal and args.version:
        parser.error("--proposal and --version cannot be used together")
    used = {name for name, value in (("proposal", args.proposal), ("version", args.version),
                                     ("api_key", args.api_key_file)) if value}
    if used and not (args.input and _resolver_uses(args.input, used)):
        parser.error("--proposal, --version and --api-key-file need a DrawTRICC address as -i")
    return args


def _resolver_uses(address: str, options: set) -> bool:
    """True when a resolver handling ``address`` takes every option in ``options``."""
    try:
        return any(options <= set(r.option_names) for r in handling_resolvers(address))
    except PluginError:
        return True  # reported by main


def _is_remote(address: Optional[str]) -> bool:
    """A ``-i`` that is not an existing local path goes through the resolvers."""
    return bool(address) and not os.path.exists(address)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.list_plugins:
        try:
            describe()
        except PluginError as error:
            print(f"tricc: {error}", file=sys.stderr)
            return 1
        return 0
    if _is_remote(args.input):
        return _main_remote(args)
    in_filepath = os.path.abspath(args.input or os.getcwd())
    if args.output:
        out_path = os.path.abspath(args.output)
    elif os.path.isdir(in_filepath):
        out_path = os.path.join(in_filepath, "output")
    else:
        out_path = os.path.join(os.path.dirname(in_filepath), "output")
    os.makedirs(out_path, exist_ok=True)
    _setup_logger(os.path.join(out_path, "debug.log"), _level(args))
    logger.info("Project: %s", in_filepath)
    logger.info("Output: %s", out_path)
    return _build(args, in_filepath, out_path)


def _level(args: argparse.Namespace) -> int:
    return LEVELS.get((args.log_level or "i").lower(), logging.INFO)


def _build(args: argparse.Namespace, in_filepath: str, out_path: str, **extra) -> int:
    return run_project_build(
        in_filepath,
        out_path,
        **extra,
        cli_input_strategy=args.input_strategy,
        cli_output_strategy=args.output_strategy,
        test_strategy_name=args.test_strategy,
        cli_app_ids=args.app_ids,
    )


def _main_remote(args: argparse.Namespace) -> int:
    """Resolve ``-i`` into ``<output>/.tricc-platform-cache/`` and build it (source-resolvers §3)."""
    options = {"proposal": args.proposal, "version": args.version}
    if args.api_key_file:
        try:
            with open(args.api_key_file, encoding="utf-8") as handle:
                options["api_key"] = handle.read().strip()
        except OSError as error:
            print(f"tricc: cannot read --api-key-file: {error.strerror}", file=sys.stderr)
            return 2
    out_path = os.path.abspath(args.output or os.path.join(os.getcwd(), "output"))
    os.makedirs(out_path, exist_ok=True)
    _setup_logger(os.path.join(out_path, "debug.log"), _level(args))
    logger.info("Project: %s", args.input)
    logger.info("Output: %s", out_path)
    ctx = ResolveContext(
        kind="project",
        dest_dir=os.path.join(out_path, ".tricc-platform-cache"),
        project_root=os.getcwd(),
        extensions=all_input_extensions(),
        options={k: v for k, v in options.items() if v},
    )
    try:
        paths = resolve_source(args.input, ctx)
    except ResolverUsageError as error:
        print(f"tricc: {error}", file=sys.stderr)
        return 2
    except (SourceResolutionError, PluginError) as error:
        logger.error("%s", error)
        return 1
    if len(paths) == 1:
        return _build(args, paths[0], out_path)
    # Several files (a Drive folder, a plugin): build them from their folder.
    return _build(args, os.path.dirname(paths[0]), out_path, precollected_files=paths)


if __name__ == "__main__":
    sys.exit(main())
