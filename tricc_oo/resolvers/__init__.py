"""Source resolvers: turn an input address into local files (feature/20261217-source-resolvers.md).

A resolver recognises the addresses it knows (``handles``), downloads what they point to and
returns local paths (``resolve``). ``resolve_source`` tries the registered resolvers by priority;
the first whose paths the input strategy accepts wins. Plugins add resolvers with
``@register_resolver`` (see ``tricc_oo.plugins``).
"""

from tricc_oo.resolvers.base import (
    ResolveContext,
    ResolverError,
    ResolverUsageError,
    SourceResolutionError,
    SourceResolver,
    default_accepts,
)
from tricc_oo.resolvers.registry import register_resolver, registered_resolvers, resolve_source

__all__ = [
    "ResolveContext",
    "ResolverError",
    "ResolverUsageError",
    "SourceResolutionError",
    "SourceResolver",
    "default_accepts",
    "register_resolver",
    "registered_resolvers",
    "resolve_source",
]
