"""Google Drive files and folders (feature/20261217-source-resolvers.md §1)."""

from __future__ import annotations

from typing import List

from tricc_oo.converters import google_drive as drive
from tricc_oo.resolvers.base import ResolveContext, ResolverError, SourceResolver
from tricc_oo.resolvers.registry import register_resolver


def _download(url: str, dest_dir: str, valid_exts, project_root) -> List[str]:
    # Looked up on ``converters.project_config`` at call time: tests written before the registry
    # patch ``project_config.resolve_google_drive_source``.
    from tricc_oo.converters import project_config

    return project_config.resolve_google_drive_source(url, dest_dir, valid_exts=valid_exts, project_root=project_root)


@register_resolver
class GoogleDriveResolver(SourceResolver):
    """A Drive file or folder URL; credentials in ``auth/google.json`` (or ``TRICC_GOOGLE_AUTH``)."""

    name = "google-drive"
    priority = 100

    def handles(self, address: str) -> bool:
        return drive.is_google_drive_source(address)

    def resolve(self, address: str, ctx: ResolveContext) -> List[str]:
        exts = ctx.extensions or (".drawio",)
        try:
            return list(_download(address, ctx.dest_dir, exts, ctx.project_root))
        except ValueError as error:
            raise ResolverError(str(error)) from None
