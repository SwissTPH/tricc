"""Resolver interface (feature/20261217-source-resolvers.md §1–§2)."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar, List, Literal, Mapping, Optional, Sequence, Tuple

#: Project configuration file names (same as ``converters.project_config.CONFIG_FILENAMES``).
PROJECT_FILES = ("tricc.yaml", "tricc.yml")

Kind = Literal["project", "files"]


def default_accepts(paths: Sequence[str], kind: str, extensions: Sequence[str]) -> bool:
    """The default input check: files with ``extensions``, or (``kind="project"``) one project folder.

    ``kind="files"``: at least one path, every path a file ending in one of ``extensions``.
    ``kind="project"``: exactly one folder holding ``tricc.yaml`` / ``tricc.yml``, or files as above.
    """
    paths = list(paths)
    if not paths:
        return False
    if kind == "project" and len(paths) == 1 and os.path.isdir(paths[0]):
        return any(os.path.isfile(os.path.join(paths[0], name)) for name in PROJECT_FILES)
    exts = tuple(e.lower() for e in extensions)
    return all(os.path.isfile(p) and (not exts or p.lower().endswith(exts)) for p in paths)


@dataclass
class ResolveContext:
    """What a resolver needs to know about the caller.

    ``kind`` is ``"project"`` for ``tricc -i`` (a project) and ``"files"`` for a segment entry or a
    ``tests/build.py`` input. ``accepts`` is the input strategy's check on the resolved paths.
    ``extensions`` are the file extensions the input strategy reads (a resolver listing a folder
    keeps only those). ``options`` carries caller settings such as ``proposal``, ``version`` and
    ``api_key``.
    """

    kind: Kind
    dest_dir: str
    project_root: Optional[str] = None
    extensions: Tuple[str, ...] = ()
    accepts: Optional[Callable[[List[str]], bool]] = None
    options: Mapping[str, Any] = field(default_factory=dict)

    def is_accepted(self, paths: List[str]) -> bool:
        """Apply ``accepts``, or ``default_accepts`` with ``extensions`` when none is given."""
        if self.accepts is not None:
            return bool(self.accepts(paths))
        return default_accepts(paths, self.kind, self.extensions)


class ResolverError(Exception):
    """A resolver handles the address but cannot resolve it. The message never holds credentials."""


class ResolverUsageError(ResolverError):
    """The caller's mistake (missing key, bad option): reported at once, no other resolver tried."""


class SourceResolutionError(ValueError):
    """No resolver produced accepted files. ``attempts`` holds ``(resolver name, reason)`` pairs."""

    def __init__(self, address: str, attempts: List[Tuple[str, str]], registered: Sequence[str] = ()):
        self.address = address
        self.attempts = attempts
        self.registered = list(registered)
        if attempts:
            lines = "; ".join(f"{name}: {reason}" for name, reason in attempts)
            message = f"could not resolve {address} ({lines})"
        else:
            message = f"no resolver handles {address} (registered: {', '.join(self.registered) or 'none'})"
        super().__init__(message)

    @property
    def unhandled(self) -> bool:
        """True when no registered resolver recognised the address."""
        return not self.attempts


class SourceResolver(ABC):
    """An input source. Subclass, set ``name`` (and ``priority``), decorate with ``@register_resolver``.

    ``option_names`` lists the ``ResolveContext.options`` the resolver uses; the CLI refuses
    ``--proposal`` / ``--version`` / ``--api-key-file`` for an address no resolver using them handles.
    """

    name: ClassVar[str] = ""
    priority: ClassVar[int] = 100
    option_names: ClassVar[Tuple[str, ...]] = ()

    @abstractmethod
    def handles(self, address: str) -> bool:
        """True when this resolver recognises ``address``."""

    @abstractmethod
    def resolve(self, address: str, ctx: ResolveContext) -> List[str]:
        """Local paths for ``address``; ``[]`` when there is nothing. Raise ``ResolverError`` on failure."""
