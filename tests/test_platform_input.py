"""``tricc -i <platform address>``: download a project, proposal or version from the TRICC platform
(feature/20261216-platform-input.md)."""
from __future__ import annotations

import io
import logging
import os
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tricc_oo import cli
from tricc_oo.converters.platform import (
    PlatformInputError,
    export_url,
    fetch_platform_project,
    is_platform_url,
)

PROJECT_ID = "0b6f7c2e-3d4a-4b5c-8d9e-0f1a2b3c4d5e"
KEY = "tricc_TESTKEYID0001_c2VjcmV0LXNlY3JldC1zZWNyZXQ"
PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "constant_in_flow")


def _archive(root: str = PROJECT, extra: dict | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for folder, _dirs, files in os.walk(root):
            for name in files:
                path = os.path.join(folder, name)
                archive.write(path, os.path.relpath(path, root))
        for name, text in (extra or {}).items():
            archive.writestr(name, text)
    return buffer.getvalue()


class _Platform:
    """A local stand-in for the platform export endpoint."""

    def __init__(self):
        self.requests = []
        self.status = 200
        self.body = _archive()
        platform = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (http.server API)
                platform.requests.append({"path": self.path, "headers": dict(self.headers)})
                if platform.status != 200:
                    self.send_response(platform.status)
                    self.end_headers()
                    return
                if self.headers.get("If-None-Match") == '"v1"':
                    self.send_response(304)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("ETag", '"v1"')
                self.send_header("X-Tricc-Source", "main")
                self.send_header("Content-Length", str(len(platform.body)))
                self.end_headers()
                self.wfile.write(platform.body)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def platform():
    server = _Platform()
    yield server
    server.close()


@pytest.fixture(autouse=True)
def _close_log():
    yield
    log = logging.getLogger("default")
    for handler in list(log.handlers):
        handler.close()
    log.handlers.clear()


# Addresses


def test_recognises_the_app_and_the_api_address():
    assert is_platform_url(f"https://dt-test.swisstph-mis.ch/project/{PROJECT_ID}")
    assert is_platform_url(f"https://dt-test.swisstph-mis.ch/project/{PROJECT_ID}/settings?x=1")
    assert is_platform_url(f"https://h/api/projects/{PROJECT_ID}/export?proposal=p1")
    assert not is_platform_url("https://drive.google.com/file/d/abc")
    assert not is_platform_url("/home/me/project")
    assert not is_platform_url("https://h/project/not-a-uuid")


def test_the_selector_becomes_a_query_parameter():
    app = f"https://h/project/{PROJECT_ID}"
    assert export_url(app) == f"https://h/api/projects/{PROJECT_ID}/export"
    assert export_url(app, proposal="fix-dose") == f"https://h/api/projects/{PROJECT_ID}/export?proposal=fix-dose"
    assert export_url(app, version="v1.2") == f"https://h/api/projects/{PROJECT_ID}/export?version=v1.2"
    assert export_url(f"{app}?version=v1.2", version="v1.2").endswith("?version=v1.2")


def test_conflicting_selectors_are_refused():
    app = f"https://h/project/{PROJECT_ID}"
    with pytest.raises(ValueError):
        export_url(app, proposal="a", version="b")
    with pytest.raises(ValueError):
        export_url(f"{app}?version=v1", version="v2")
    with pytest.raises(ValueError):
        export_url(app, proposal="../x")


def test_cli_refuses_proposal_and_version_together():
    with pytest.raises(SystemExit) as exit_info:
        cli.parse_args(["-i", f"https://h/project/{PROJECT_ID}", "--proposal", "a", "--version", "b"])
    assert exit_info.value.code == 2


def test_cli_refuses_a_selector_without_a_platform_address(tmp_path):
    with pytest.raises(SystemExit):
        cli.parse_args(["-i", str(tmp_path), "--version", "v1"])


# Download


def test_builds_the_downloaded_project_with_the_key(platform, tmp_path, monkeypatch):
    monkeypatch.setenv("TRICC_API_KEY", KEY)
    out = tmp_path / "out"
    assert cli.main(["-i", f"{platform.base}/project/{PROJECT_ID}", "-o", str(out), "-O", "XLSFormStrategy"]) == 0
    request = platform.requests[0]
    assert request["path"] == f"/api/projects/{PROJECT_ID}/export"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert (out / ".tricc-platform-cache" / PROJECT_ID / "tricc.yaml").is_file()
    built = [p for p in out.rglob("*.xlsx") if ".tricc-platform-cache" not in p.parts]
    assert built
    assert KEY not in (out / "debug.log").read_text(encoding="utf-8")


def test_sends_the_proposal_or_version_and_keeps_them_apart(platform, tmp_path):
    folder = fetch_platform_project(f"{platform.base}/project/{PROJECT_ID}", str(tmp_path), KEY, proposal="fix-dose")
    assert platform.requests[-1]["path"].endswith("/export?proposal=fix-dose")
    assert os.path.basename(folder) == f"{PROJECT_ID}-proposal-fix-dose"
    folder = fetch_platform_project(f"{platform.base}/project/{PROJECT_ID}?version=v1.2", str(tmp_path), KEY)
    assert platform.requests[-1]["path"].endswith("/export?version=v1.2")
    assert os.path.basename(folder) == f"{PROJECT_ID}-version-v1.2"


def test_reuses_the_cache_when_unchanged(platform, tmp_path):
    url = f"{platform.base}/project/{PROJECT_ID}"
    first = fetch_platform_project(url, str(tmp_path), KEY)
    marker = os.path.join(first, "kept.txt")
    open(marker, "w").close()
    second = fetch_platform_project(url, str(tmp_path), KEY)
    assert second == first
    assert platform.requests[1]["headers"]["If-None-Match"] == '"v1"'
    assert os.path.exists(marker)  # 304: the folder was not unpacked again


def test_an_archive_with_a_root_folder_is_built_from_that_folder(platform, tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("my-project/tricc.yaml", "title: X\n")
    platform.body = buffer.getvalue()
    folder = fetch_platform_project(f"{platform.base}/project/{PROJECT_ID}", str(tmp_path), KEY)
    assert folder.endswith(os.path.join(PROJECT_ID, "my-project"))


@pytest.mark.parametrize(
    "status, message",
    [
        (401, "API key missing, expired or revoked"),
        (404, "no such project, proposal or version, or the key cannot read it"),
        (500, "the platform answered 500"),
    ],
)
def test_refusals_give_a_clear_message(platform, tmp_path, status, message):
    platform.status = status
    with pytest.raises(PlatformInputError, match=message):
        fetch_platform_project(f"{platform.base}/project/{PROJECT_ID}", str(tmp_path), KEY)


def test_cli_exit_codes_for_a_refusal_and_a_missing_key(platform, tmp_path, monkeypatch, capsys):
    url = f"{platform.base}/project/{PROJECT_ID}"
    monkeypatch.delenv("TRICC_API_KEY", raising=False)
    assert cli.main(["-i", url, "-o", str(tmp_path)]) == 2
    assert "TRICC_API_KEY" in capsys.readouterr().err
    assert platform.requests == []
    key_file = tmp_path / "key"
    key_file.write_text(KEY + "\n")
    platform.status = 401
    assert cli.main(["-i", url, "-o", str(tmp_path), "--api-key-file", str(key_file)]) == 1
    assert platform.requests[0]["headers"]["Authorization"] == f"Bearer {KEY}"


def test_an_archive_with_an_unsafe_path_is_refused(platform, tmp_path):
    platform.body = _archive(extra={"../escape.txt": "x"})
    with pytest.raises(PlatformInputError, match="unsafe path"):
        fetch_platform_project(f"{platform.base}/project/{PROJECT_ID}", str(tmp_path / "cache"), KEY)
    assert not (tmp_path / "escape.txt").exists()
    assert not (tmp_path / "cache" / PROJECT_ID).exists()


# Live platform (dt-test): set TRICC_PLATFORM_URL, TRICC_API_KEY and TRICC_TEST_PROJECT.

LIVE = all(os.environ.get(name) for name in ("TRICC_PLATFORM_URL", "TRICC_API_KEY", "TRICC_TEST_PROJECT"))


@pytest.mark.skipif(not LIVE, reason="no live platform configured")
@pytest.mark.parametrize("selector", ["main", "proposal", "version"])
def test_live_platform_build(tmp_path, selector):
    url = f"{os.environ['TRICC_PLATFORM_URL'].rstrip('/')}/project/{os.environ['TRICC_TEST_PROJECT']}"
    args = ["-i", url, "-o", str(tmp_path)]
    if selector != "main":
        tag = os.environ.get(f"TRICC_TEST_{selector.upper()}")
        if not tag:
            pytest.skip(f"TRICC_TEST_{selector.upper()} not set")
        args += [f"--{selector}", tag]
    assert cli.main(args) == 0
