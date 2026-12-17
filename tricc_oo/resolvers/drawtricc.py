"""DrawTRICC platform projects (feature/20261217-source-resolvers.md §5).

Wraps ``converters/platform.py`` (feature/20261216-platform-input.md): the address shown in the
browser, a read-only API key, the ``.tricc`` export unzipped into a cache folder.
"""

from __future__ import annotations

import os
from typing import List
from urllib.parse import urlparse

from tricc_oo.converters import platform
from tricc_oo.resolvers.base import ResolveContext, ResolverError, ResolverUsageError, SourceResolver
from tricc_oo.resolvers.credentials import CredentialsError, allowed_for, load_credentials
from tricc_oo.resolvers.registry import register_resolver

AUTH_NAME = "drawtricc"
ENV_KEY = "TRICC_API_KEY"


def api_key_for(address: str, ctx: ResolveContext) -> str:
    """The key to send: ``--api-key-file``, then ``TRICC_API_KEY``, then ``auth/drawtricc.json``.

    A key from the file is sent only to a host listed in its ``base_urls``; this is checked here,
    before any request.
    """
    explicit = (ctx.options.get("api_key") or "").strip() or os.environ.get(ENV_KEY, "").strip()
    if explicit:
        return explicit
    credentials = load_credentials(AUTH_NAME, ctx.project_root)
    if credentials is None:
        raise ResolverUsageError("set TRICC_API_KEY or --api-key-file, or add auth/drawtricc.json")
    path = credentials.get("_path", "auth/drawtricc.json")
    key = credentials.get("api_key")
    if not isinstance(key, str) or not key.strip():
        raise CredentialsError(f"{path} has no api_key")
    if not allowed_for(credentials, address):
        host = urlparse(address).hostname or address
        raise CredentialsError(f"{host} is not in base_urls of {path}")
    return key.strip()


@register_resolver
class DrawTriccResolver(SourceResolver):
    """``https://<host>/project/<uuid>`` (or the export endpoint), with ``--proposal`` / ``--version``."""

    name = "drawtricc"
    priority = 100
    option_names = ("proposal", "version", "api_key")

    def handles(self, address: str) -> bool:
        return platform.is_platform_url(address)

    def resolve(self, address: str, ctx: ResolveContext) -> List[str]:
        if ctx.kind != "project":
            raise ResolverError("a DrawTRICC address is a whole project; use it as -i")
        proposal = ctx.options.get("proposal")
        version = ctx.options.get("version")
        try:
            platform.resolve(address, proposal, version)
        except ValueError as error:
            raise ResolverUsageError(str(error)) from None
        key = api_key_for(address, ctx)
        try:
            folder = platform.fetch_platform_project(address, ctx.dest_dir, key, proposal=proposal, version=version)
        except platform.PlatformInputError as error:
            raise ResolverError(str(error)) from None
        return [folder]
