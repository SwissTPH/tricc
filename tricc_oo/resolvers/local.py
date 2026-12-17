"""Local paths and one-level globs (feature/20261217-source-resolvers.md §1). Tried last."""

from __future__ import annotations

import glob
import os
from typing import List

from tricc_oo.resolvers.base import ResolveContext, ResolverError, SourceResolver
from tricc_oo.resolvers.registry import register_resolver


@register_resolver
class LocalResolver(SourceResolver):
    """A path or a one-level glob (``*`` does not cross ``/``), relative to the project root."""

    name = "local"
    priority = 1000

    def handles(self, address: str) -> bool:
        return bool(address) and "://" not in address

    def resolve(self, address: str, ctx: ResolveContext) -> List[str]:
        pattern = address.strip().replace("\\", "/")
        if os.path.isabs(pattern):
            full = os.path.normpath(pattern)
        else:
            full = os.path.join(ctx.project_root or os.getcwd(), *pattern.split("/"))
        if ctx.kind == "project":
            if not os.path.exists(full):
                raise ResolverError(f"no such file or folder: {full}")
            return [os.path.abspath(full)]
        exts = tuple(e.lower() for e in ctx.extensions)
        hits = glob.glob(full)
        if not hits and os.path.isfile(full):
            hits = [full]
        return [
            os.path.abspath(hit)
            for hit in hits
            if os.path.isfile(hit) and (not exts or hit.lower().endswith(exts))
        ]
