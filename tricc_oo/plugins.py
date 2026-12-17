"""TRICC plugins: resolvers and strategies added without changing tricc
(feature/20261217-source-resolvers.md §1).

A plugin is a Python module that registers with the usual decorators
(``register_input_strategy``, ``register_output_strategy``, ``register_test_strategy``,
``register_resolver``). It is loaded from:

- the entry point group ``tricc_oo.plugins`` of an installed package::

      [project.entry-points."tricc_oo.plugins"]
      my_org = "my_org.tricc_plugin"

- ``TRICC_PLUGINS``: module names or paths to ``.py`` files, separated by ``os.pathsep``.

Plugins load once, before the first strategy lookup or resolution. A plugin that fails to import
stops the run with ``PluginError``.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
from importlib import metadata
from typing import Callable, Dict, List, Optional

logger = logging.getLogger("default")

ENTRY_POINT_GROUP = "tricc_oo.plugins"
ENV_VAR = "TRICC_PLUGINS"

_loaded = False
#: ("resolver" | "input" | "output" | "test", registered name) -> origin of the registration
ORIGINS: Dict[tuple, str] = {}


class PluginError(Exception):
    """A plugin could not be loaded."""


def _registered() -> Dict[tuple, object]:
    from tricc_oo.resolvers.registry import RESOLVERS
    from tricc_oo.strategies.registry import INPUT_STRATEGIES, OUTPUT_STRATEGIES, TEST_STRATEGIES

    snapshot: Dict[tuple, object] = {}
    for kind, table in (("input", INPUT_STRATEGIES), ("output", OUTPUT_STRATEGIES), ("test", TEST_STRATEGIES)):
        for name, cls in table.items():
            snapshot[(kind, name)] = cls
    for name, (_seq, resolver) in RESOLVERS.items():
        snapshot[("resolver", name)] = type(resolver)
    return snapshot


def _import_path(path: str):
    stem = os.path.splitext(os.path.basename(path))[0]
    module_name = f"tricc_plugin_{stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    return module


def _sources() -> List[tuple]:
    """(label, loader) pairs: entry points first, then ``TRICC_PLUGINS`` in order."""
    sources: List[tuple] = []
    try:
        entry_points = metadata.entry_points(group=ENTRY_POINT_GROUP)
    except TypeError:  # very old importlib.metadata
        entry_points = metadata.entry_points().get(ENTRY_POINT_GROUP, [])  # type: ignore[attr-defined]
    for entry_point in entry_points:
        sources.append((f"entry point {entry_point.name} ({entry_point.value})", entry_point.load))
    for item in (os.environ.get(ENV_VAR) or "").split(os.pathsep):
        item = item.strip()
        if not item:
            continue
        if item.endswith(".py") or os.path.isfile(item):
            path = os.path.abspath(item)
            sources.append((path, lambda path=path: _import_path(path)))
        else:
            sources.append((item, lambda item=item: importlib.import_module(item)))
    return sources


def load_plugins(force: bool = False) -> List[str]:
    """Load the plugins once. Returns the loaded labels. ``force`` reloads (tests)."""
    global _loaded
    if _loaded and not force:
        return []
    _loaded = True
    import tricc_oo.strategies  # noqa: F401 — built-in strategies register first
    from tricc_oo.resolvers import registry as resolver_registry

    resolver_registry._ensure_builtins()
    before = _registered()
    for key in before:
        ORIGINS.setdefault(key, "built-in")
    loaded: List[str] = []
    for label, loader in _sources():
        try:
            loader()
        except Exception as error:
            _loaded = False
            raise PluginError(f"cannot load TRICC plugin {label}: {type(error).__name__}: {error}") from error
        after = _registered()
        for key, cls in after.items():
            if before.get(key) is not cls:
                ORIGINS[key] = label
        before = after
        loaded.append(label)
        logger.info("Loaded TRICC plugin %s", label)
    return loaded


def describe(write: Callable[[str], None] = print, origins: Optional[Dict[tuple, str]] = None) -> None:
    """Print the registered resolvers and strategies with their origin (``tricc --list-plugins``)."""
    from tricc_oo.resolvers.registry import registered_resolvers
    from tricc_oo.strategies.registry import INPUT_STRATEGIES, OUTPUT_STRATEGIES, TEST_STRATEGIES

    load_plugins()
    origins = origins if origins is not None else ORIGINS
    write("Resolvers (tried in this order):")
    for resolver in registered_resolvers():
        origin = origins.get(("resolver", resolver.name), "built-in")
        write(f"  {resolver.name}  priority {resolver.priority}  [{origin}]")
    for kind, table in (("Input", INPUT_STRATEGIES), ("Output", OUTPUT_STRATEGIES), ("Test", TEST_STRATEGIES)):
        write(f"{kind} strategies:")
        for name, cls in table.items():
            if name == cls.__name__ and any(n != name and c is cls for n, c in table.items()):
                continue  # the class-name alias of a registered name
            write(f"  {name}  [{origins.get((kind.lower(), name), 'built-in')}]")
