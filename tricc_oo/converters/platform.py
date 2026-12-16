"""Download a project from the TRICC platform for ``tricc -i`` (feature/20261216-platform-input.md).

The platform address is the one shown in the browser (``https://<host>/project/<uuid>``) or the
export endpoint (``https://<host>/api/projects/<uuid>/export``). The project is downloaded as a
``.tricc`` archive with a personal, read-only API key, unzipped into a cache folder and built from
there like a local project folder. The key is never logged.
"""

from __future__ import annotations

import io
import logging
import os
import re
import shutil
import zipfile
from typing import Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse

import requests

logger = logging.getLogger("default")

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_APP_PATH = re.compile(rf"^/project/({_UUID})(?:/.*)?$")
_API_PATH = re.compile(rf"^/api/projects/({_UUID})/export/?$")
_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ETAG_FILE = ".etag"


class PlatformInputError(Exception):
    """The platform refused the download, or the archive cannot be used."""


def _parts(url: str) -> Optional[Tuple[str, str, dict]]:
    """(origin, project id, query) of a platform address, or None."""
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    match = _APP_PATH.match(parsed.path) or _API_PATH.match(parsed.path)
    if not match:
        return None
    return f"{parsed.scheme}://{parsed.netloc}", match.group(1).lower(), parse_qs(parsed.query)


def is_platform_url(url: str) -> bool:
    """True for a TRICC platform project address (app or export endpoint)."""
    return _parts(url) is not None


def _selector(query: dict, name: str, option: Optional[str]) -> Optional[str]:
    from_url = (query.get(name) or [None])[0]
    if from_url and option and from_url != option:
        raise ValueError(f"--{name} {option!r} does not match {name}={from_url!r} in the address")
    value = option or from_url
    if value is not None and not _TAG.match(value):
        raise ValueError(f"not a valid {name} tag: {value!r}")
    return value


def resolve(url: str, proposal: Optional[str] = None, version: Optional[str] = None) -> Tuple[str, str, str]:
    """(export URL, project id, cache folder name) for a platform address and an optional selector."""
    parts = _parts(url)
    if parts is None:
        raise ValueError(f"not a TRICC platform project address: {url}")
    origin, project_id, query = parts
    proposal = _selector(query, "proposal", proposal)
    version = _selector(query, "version", version)
    if proposal and version:
        raise ValueError("choose a proposal or a version, not both")
    params = {}
    folder = project_id
    if proposal:
        params["proposal"] = proposal
        folder += f"-proposal-{proposal}"
    elif version:
        params["version"] = version
        folder += f"-version-{version}"
    export = f"{origin}/api/projects/{project_id}/export"
    if params:
        export += "?" + urlencode(params)
    return export, project_id, folder


def export_url(url: str, proposal: Optional[str] = None, version: Optional[str] = None) -> str:
    """The export endpoint for a platform address, with the proposal or version as a query parameter."""
    return resolve(url, proposal, version)[0]


def _safe_extract(data: bytes, target: str) -> None:
    """Unzip into ``target``; refuse absolute paths and ``..`` so nothing lands outside it."""
    root = os.path.realpath(target)
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise PlatformInputError(f"the platform did not send a .tricc archive: {error}") from error
    with archive:
        names = archive.namelist()
        for name in names:
            path = os.path.realpath(os.path.join(root, name))
            if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/") or (
                path != root and not path.startswith(root + os.sep)
            ):
                raise PlatformInputError(f"unsafe path in the archive: {name!r}")
        archive.extractall(root)


def _read_etag(folder: str) -> Optional[str]:
    try:
        with open(os.path.join(folder, ETAG_FILE), encoding="utf-8") as handle:
            return handle.read().strip() or None
    except OSError:
        return None


def fetch_platform_project(
    url: str,
    dest_dir: str,
    api_key: str,
    proposal: Optional[str] = None,
    version: Optional[str] = None,
    timeout: float = 60,
) -> str:
    """Download the project (or a proposal or version of it) into ``dest_dir`` and return its folder.

    A second call sends the cached ``ETag``; on 304 the folder is kept as it is.
    """
    if not api_key:
        raise PlatformInputError("set TRICC_API_KEY or --api-key-file")
    export, _project_id, name = resolve(url, proposal, version)
    folder = os.path.join(dest_dir, name)
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/zip"}
    etag = _read_etag(folder) if os.path.isdir(folder) else None
    if etag:
        headers["If-None-Match"] = etag
    logger.info("Platform: downloading %s", export)
    try:
        response = requests.get(export, headers=headers, timeout=timeout)
    except requests.RequestException as error:
        raise PlatformInputError(f"cannot reach the platform at {export}: {type(error).__name__}") from None
    source = response.headers.get("X-Tricc-Source")
    if response.status_code == 304 and etag:
        logger.info("Platform: unchanged since the last download (%s)", source or name)
        return project_root(folder)
    if response.status_code == 401:
        raise PlatformInputError("API key missing, expired or revoked")
    if response.status_code == 404:
        raise PlatformInputError("no such project, proposal or version, or the key cannot read it")
    if response.status_code != 200:
        raise PlatformInputError(f"the platform answered {response.status_code} for {export}")
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(folder)
    try:
        _safe_extract(response.content, folder)
    except PlatformInputError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    new_etag = response.headers.get("ETag")
    if new_etag:
        with open(os.path.join(folder, ETAG_FILE), "w", encoding="utf-8") as handle:
            handle.write(new_etag)
    logger.info("Platform: %s unpacked into %s", source or name, folder)
    return project_root(folder)


def project_root(folder: str) -> str:
    """The folder holding ``tricc.yaml``: ``folder`` itself, or its single top-level directory."""
    if any(os.path.isfile(os.path.join(folder, n)) for n in ("tricc.yaml", "tricc.yml")):
        return folder
    entries = [e for e in os.listdir(folder) if e != ETAG_FILE]
    if len(entries) == 1 and os.path.isdir(os.path.join(folder, entries[0])):
        return os.path.join(folder, entries[0])
    return folder
