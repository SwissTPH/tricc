"""Resolver registry and the resolution chain (feature/20261217-source-resolvers.md §1)."""

from __future__ import annotations

import importlib
import itertools
import logging
from typing import Dict, List, Tuple, Type

from tricc_oo.resolvers.base import (
    ResolveContext,
    ResolverError,
    ResolverUsageError,
    SourceResolutionError,
    SourceResolver,
)

logger = logging.getLogger("default")

#: name -> (registration sequence, resolver instance)
RESOLVERS: Dict[str, Tuple[int, SourceResolver]] = {}
_sequence = itertools.count()
_BUILTIN_MODULES = ("tricc_oo.resolvers.local", "tricc_oo.resolvers.google_drive", "tricc_oo.resolvers.drawtricc")
_builtins_loaded = False


def register_resolver(cls: Type[SourceResolver]) -> Type[SourceResolver]:
    """Class decorator: register one instance of ``cls`` under ``cls.name``.

    A later registration under the same name replaces the earlier one (a plugin overriding a
    built-in), logged at info level.
    """
    if not isinstance(cls, type) or not issubclass(cls, SourceResolver):
        raise TypeError(f"resolver {cls!r} must be a SourceResolver subclass")
    if not cls.name:
        raise TypeError(f"resolver {cls.__name__} has no name")
    previous = RESOLVERS.get(cls.name)
    if previous is not None and type(previous[1]) is not cls:
        logger.info("Resolver %r: %s replaces %s", cls.name, cls.__qualname__, type(previous[1]).__qualname__)
    RESOLVERS[cls.name] = (next(_sequence), cls())
    return cls


def _ensure_builtins() -> None:
    """Import the built-in resolvers (once)."""
    global _builtins_loaded
    if not _builtins_loaded:
        _builtins_loaded = True
        for module in _BUILTIN_MODULES:
            importlib.import_module(module)


def _ensure_loaded() -> None:
    """The built-in resolvers, then the plugins."""
    _ensure_builtins()
    from tricc_oo.plugins import load_plugins

    load_plugins()


def registered_resolvers() -> List[SourceResolver]:
    """Every registered resolver, by priority then registration order (built-ins first)."""
    _ensure_loaded()
    ordered = sorted(RESOLVERS.values(), key=lambda entry: (entry[1].priority, entry[0]))
    return [resolver for _seq, resolver in ordered]


def handling_resolvers(address: str) -> List[SourceResolver]:
    """The resolvers that recognise ``address``, in the order they are tried."""
    return [r for r in registered_resolvers() if _handles(r, address)]


def _handles(resolver: SourceResolver, address: str) -> bool:
    try:
        return bool(resolver.handles(address))
    except Exception as error:  # a plugin bug must not hide the other resolvers
        logger.warning("Resolver %r failed to check %s: %s", resolver.name, address, error)
        return False


def resolve_source(address: str, ctx: ResolveContext) -> List[str]:
    """Local paths for ``address``: the first handling resolver whose result ``ctx`` accepts.

    A resolver that raises ``ResolverError`` or returns refused paths is recorded and the next is
    tried; ``ResolverUsageError`` stops at once. Nothing accepted → ``SourceResolutionError``.
    """
    resolvers = registered_resolvers()
    attempts: List[Tuple[str, str]] = []
    for resolver in resolvers:
        if not _handles(resolver, address):
            continue
        try:
            paths = list(resolver.resolve(address, ctx) or [])
        except ResolverUsageError:
            raise
        except ResolverError as error:
            attempts.append((resolver.name, str(error)))
            logger.debug("Resolver %r: %s", resolver.name, error)
            continue
        if ctx.is_accepted(paths):
            logger.debug("Resolver %r resolved %s to %d path(s)", resolver.name, address, len(paths))
            return paths
        reason = "nothing found" if not paths else "the input strategy does not accept what it found"
        if ctx.extensions and not paths:
            reason += f" (expected extensions {', '.join(ctx.extensions)})"
        attempts.append((resolver.name, reason))
    raise SourceResolutionError(address, attempts, [r.name for r in resolvers])
