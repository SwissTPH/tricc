"""
TRICC command-line entry point (``tricc`` console script).

A clinical project lives outside this repository. Put ``tricc.yaml`` next to the
drawings and run from that folder::

    tricc -o ./build

``-i`` defaults to the current working directory. Strategies, interventions, and
image caps come from ``tricc.yaml`` unless ``-I`` / ``-O`` override them.

``python tests/build.py`` remains the debug harness (launch.json matrix).
Google Drive file/folder URLs also belong in ``tricc.yaml`` ``segment:``.

``-i`` may also be a TRICC platform project address (``https://<host>/project/<id>``), with a
read-only API key in ``TRICC_API_KEY`` or ``--api-key-file``; ``--proposal`` / ``--version`` pick
an open proposal or a tagged version (feature/20261216-platform-input.md).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from typing import List, Optional

from tricc_oo.converters.platform import PlatformInputError, fetch_platform_project, is_platform_url, resolve
from tricc_oo.plugins import PluginError, describe
from tricc_oo.runner import run_project_build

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
    if (args.proposal or args.version or args.api_key_file) and not (args.input and is_platform_url(args.input)):
        parser.error("--proposal, --version and --api-key-file need a platform address as -i")
    return args


def _api_key(args: argparse.Namespace) -> str:
    if args.api_key_file:
        with open(args.api_key_file, encoding="utf-8") as handle:
            return handle.read().strip()
    return os.environ.get("TRICC_API_KEY", "").strip()


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.list_plugins:
        try:
            describe()
        except PluginError as error:
            print(f"tricc: {error}", file=sys.stderr)
            return 1
        return 0
    if args.input and is_platform_url(args.input):
        return _main_platform(args)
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


def _build(args: argparse.Namespace, in_filepath: str, out_path: str) -> int:
    return run_project_build(
        in_filepath,
        out_path,
        cli_input_strategy=args.input_strategy,
        cli_output_strategy=args.output_strategy,
        test_strategy_name=args.test_strategy,
        cli_app_ids=args.app_ids,
    )


def _main_platform(args: argparse.Namespace) -> int:
    """Download the platform project into ``<output>/.tricc-platform-cache/`` and build it."""
    try:
        resolve(args.input, args.proposal, args.version)
    except ValueError as error:
        print(f"tricc: {error}", file=sys.stderr)
        return 2
    try:
        api_key = _api_key(args)
    except OSError as error:
        print(f"tricc: cannot read --api-key-file: {error.strerror}", file=sys.stderr)
        return 2
    if not api_key:
        print("tricc: set TRICC_API_KEY or --api-key-file", file=sys.stderr)
        return 2
    out_path = os.path.abspath(args.output or os.path.join(os.getcwd(), "output"))
    os.makedirs(out_path, exist_ok=True)
    _setup_logger(os.path.join(out_path, "debug.log"), _level(args))
    logger.info("Project: %s", args.input)
    logger.info("Output: %s", out_path)
    try:
        in_filepath = fetch_platform_project(
            args.input,
            os.path.join(out_path, ".tricc-platform-cache"),
            api_key,
            proposal=args.proposal,
            version=args.version,
        )
    except PlatformInputError as error:
        logger.error("Platform: %s", error)
        return 1
    return _build(args, in_filepath, out_path)


if __name__ == "__main__":
    sys.exit(main())
