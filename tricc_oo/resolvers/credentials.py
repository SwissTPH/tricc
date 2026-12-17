"""Credential files for resolvers: ``auth/<name>.json`` (feature/20261217-source-resolvers.md §4)."""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from tricc_oo.resolvers.base import ResolverError

logger = logging.getLogger("default")


#: The tricc checkout (its ``auth/`` is git-ignored); tests set it to None to ignore real files.
PKG_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class CredentialsError(ResolverError):
    """A credential file exists but cannot be used. The message never holds its values."""


def find_auth_json(name: str, project_root: Optional[str] = None) -> Optional[str]:
    """Locate ``auth/<name>.json``: ``TRICC_<NAME>_AUTH``, the project, the working folder, the tricc checkout."""
    candidates = []
    env_path = os.environ.get(f"TRICC_{name.upper().replace('-', '_')}_AUTH")
    if env_path:
        candidates.append(env_path)
    filename = f"{name}.json"
    if project_root:
        candidates.append(os.path.join(project_root, "auth", filename))
    candidates.append(os.path.join(os.getcwd(), "auth", filename))
    if PKG_ROOT:
        candidates.append(os.path.join(PKG_ROOT, "auth", filename))
    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.abspath(path)
    return None


def load_credentials(name: str, project_root: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The JSON object in ``auth/<name>.json``, or None when there is no such file.

    Strict JSON: a file using single quotes gets a hint. Values are never put in messages.
    """
    path = find_auth_json(name, project_root)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        raise CredentialsError(f"cannot read {path}: {error.strerror}") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        hint = " (use double quotes for keys and values)" if "'" in text else ""
        raise CredentialsError(
            f"{path} is not valid JSON: {error.msg} at line {error.lineno} column {error.colno}{hint}"
        ) from None
    if not isinstance(data, dict):
        raise CredentialsError(f"{path} must hold a JSON object")
    data["_path"] = path
    return data


def allowed_for(credentials: Dict[str, Any], url: str) -> bool:
    """May these credentials be sent to ``url``? ``base_urls`` lists the allowed hosts (FQDNs).

    Without ``base_urls`` any host is allowed, with a warning.
    """
    base_urls = credentials.get("base_urls")
    if base_urls is None:
        logger.warning(
            "%s has no base_urls: its key may be sent to any host", credentials.get("_path", "the credential file")
        )
        return True
    if isinstance(base_urls, str):
        base_urls = [base_urls]
    host = (urlparse(url).hostname or "").lower()
    allowed = set()
    for entry in base_urls:
        entry = str(entry).strip().lower()
        allowed.add(urlparse(entry).hostname or "" if "://" in entry else entry.split("/")[0].split(":")[0])
    return bool(host) and host in allowed
