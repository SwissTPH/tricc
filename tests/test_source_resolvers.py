"""Source resolvers and plugins (feature/20261217-source-resolvers.md)."""
from __future__ import annotations

import json
import logging
import sys
import textwrap
from typing import List
from unittest.mock import patch

import pytest

from tricc_oo import cli, plugins
from tricc_oo.resolvers import (
    ResolveContext,
    ResolverError,
    ResolverUsageError,
    SourceResolutionError,
    SourceResolver,
    register_resolver,
    registered_resolvers,
    resolve_source,
)
from tricc_oo.resolvers import registry as resolver_registry
from tricc_oo.resolvers.credentials import CredentialsError, allowed_for, find_auth_json, load_credentials
from tricc_oo.strategies import registry as strategy_registry
from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy


@pytest.fixture(autouse=True)
def _isolated_registries(monkeypatch):
    """Each test starts from the built-ins and leaves no plugin behind."""
    monkeypatch.delenv("TRICC_PLUGINS", raising=False)
    registered_resolvers()  # built-ins and (empty) plugins loaded
    saved = (
        dict(resolver_registry.RESOLVERS),
        dict(strategy_registry.INPUT_STRATEGIES),
        dict(strategy_registry.OUTPUT_STRATEGIES),
        dict(strategy_registry.TEST_STRATEGIES),
        dict(plugins.ORIGINS),
    )
    yield
    for table, copy in zip(
        (
            resolver_registry.RESOLVERS,
            strategy_registry.INPUT_STRATEGIES,
            strategy_registry.OUTPUT_STRATEGIES,
            strategy_registry.TEST_STRATEGIES,
            plugins.ORIGINS,
        ),
        saved,
    ):
        table.clear()
        table.update(copy)
    for name in [m for m in sys.modules if m.startswith(("tricc_plugin_", "my_tricc_plugin"))]:
        del sys.modules[name]
    log = logging.getLogger("default")
    for handler in list(log.handlers):
        handler.close()
    log.handlers.clear()


def _ctx(tmp_path, **kwargs) -> ResolveContext:
    kwargs.setdefault("kind", "files")
    kwargs.setdefault("extensions", (".drawio",))
    return ResolveContext(dest_dir=str(tmp_path / "cache"), project_root=str(tmp_path), **kwargs)


def _drawio(tmp_path, name: str) -> str:
    path = tmp_path / name
    path.write_text("<mxfile/>", encoding="utf-8")
    return str(path)


def _register(name: str, priority: int, result, calls: List[str]):
    """Register a ``test://`` resolver returning ``result`` (a list, or an exception to raise)."""

    class _Resolver(SourceResolver):
        def handles(self, address: str) -> bool:
            return address.startswith("test://")

        def resolve(self, address: str, ctx: ResolveContext) -> List[str]:
            calls.append(name)
            if isinstance(result, Exception):
                raise result
            return list(result)

    _Resolver.name = name
    _Resolver.priority = priority
    return register_resolver(_Resolver)


# The chain


def test_the_first_accepted_result_stops_the_chain(tmp_path):
    good = _drawio(tmp_path, "a.drawio")
    calls: List[str] = []
    _register("first", 10, [good], calls)
    _register("second", 20, [good], calls)
    assert resolve_source("test://x", _ctx(tmp_path)) == [good]
    assert calls == ["first"]


def test_a_refused_or_failing_result_falls_through(tmp_path):
    good = _drawio(tmp_path, "a.drawio")
    notes = tmp_path / "notes.txt"
    notes.write_text("x")
    calls: List[str] = []
    _register("refused", 10, [str(notes)], calls)
    _register("broken", 20, ResolverError("server down"), calls)
    _register("works", 30, [good], calls)
    assert resolve_source("test://x", _ctx(tmp_path)) == [good]
    assert calls == ["refused", "broken", "works"]


def test_every_attempt_is_reported_when_none_succeeds(tmp_path):
    calls: List[str] = []
    _register("empty", 10, [], calls)
    _register("broken", 20, ResolverError("server down"), calls)
    with pytest.raises(SourceResolutionError) as info:
        resolve_source("test://x", _ctx(tmp_path))
    message = str(info.value)
    assert "empty: nothing found" in message and "broken: server down" in message
    assert not info.value.unhandled


def test_a_usage_error_stops_at_once(tmp_path):
    calls: List[str] = []
    _register("strict", 10, ResolverUsageError("set a key"), calls)
    _register("later", 20, [_drawio(tmp_path, "a.drawio")], calls)
    with pytest.raises(ResolverUsageError, match="set a key"):
        resolve_source("test://x", _ctx(tmp_path))
    assert calls == ["strict"]


def test_an_address_nobody_handles(tmp_path):
    with pytest.raises(SourceResolutionError, match="no resolver handles ftp://x") as info:
        resolve_source("ftp://x", _ctx(tmp_path))
    assert info.value.unhandled
    assert "local" in info.value.registered and "google-drive" in info.value.registered


def test_equal_priorities_run_in_registration_order_and_local_comes_last():
    calls: List[str] = []
    _register("one", 100, [], calls)
    _register("two", 100, [], calls)
    names = [r.name for r in registered_resolvers()]
    assert names.index("google-drive") < names.index("one") < names.index("two")
    assert names[-1] == "local"


def test_the_local_resolver_globs_one_level_and_filters_extensions(tmp_path):
    (tmp_path / "flows").mkdir()
    (tmp_path / "flows" / "nested").mkdir()
    keep = _drawio(tmp_path / "flows", "keep.drawio")
    _drawio(tmp_path / "flows" / "nested", "hidden.drawio")
    (tmp_path / "flows" / "notes.txt").write_text("x")
    assert resolve_source("flows/*", _ctx(tmp_path)) == [keep]


def test_the_local_resolver_gives_a_project_folder(tmp_path):
    (tmp_path / "tricc.yaml").write_text("{}")
    assert resolve_source(str(tmp_path), _ctx(tmp_path, kind="project")) == [str(tmp_path)]
    with pytest.raises(SourceResolutionError, match="no such file or folder"):
        resolve_source(str(tmp_path / "missing"), _ctx(tmp_path, kind="project"))


# What the input strategy accepts


def test_default_accepts_files_and_projects(tmp_path):
    drawio = _drawio(tmp_path, "a.drawio")
    notes = tmp_path / "notes.txt"
    notes.write_text("x")

    class Drawio(BaseInputStrategy):
        file_extensions = (".drawio",)

    assert Drawio.accepts([drawio])
    assert not Drawio.accepts([])
    assert not Drawio.accepts([drawio, str(notes)])
    assert not Drawio.accepts([str(tmp_path)], "project")
    (tmp_path / "tricc.yaml").write_text("{}")
    assert Drawio.accepts([str(tmp_path)], "project")
    assert Drawio.accepts([drawio], "project")


def test_a_strategy_override_decides(tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("x")

    class Anything(BaseInputStrategy):
        @classmethod
        def accepts(cls, paths, kind="files"):
            return bool(paths)

    calls: List[str] = []
    _register("texts", 10, [str(notes)], calls)
    ctx = _ctx(tmp_path, accepts=lambda paths: Anything.accepts(paths, "files"))
    assert resolve_source("test://x", ctx) == [str(notes)]


# Google Drive through the registry


def test_google_drive_through_the_registry(tmp_path):
    remote = _drawio(tmp_path, "from-drive.drawio")
    url = "https://drive.google.com/drive/folders/ABC123xyz"
    with patch("tricc_oo.converters.project_config.resolve_google_drive_source", return_value=[remote]) as mocked:
        assert resolve_source(url, _ctx(tmp_path)) == [remote]
    mocked.assert_called_once_with(url, str(tmp_path / "cache"), valid_exts=(".drawio",), project_root=str(tmp_path))


def test_google_drive_wrong_extension_and_errors_are_reported(tmp_path):
    url = "https://drive.google.com/file/d/FILEID/view"
    with patch("tricc_oo.converters.project_config.resolve_google_drive_source", return_value=[]):
        with pytest.raises(SourceResolutionError, match="google-drive: nothing found"):
            resolve_source(url, _ctx(tmp_path))
    with patch(
        "tricc_oo.converters.project_config.resolve_google_drive_source",
        side_effect=ValueError("Could not extract file ID"),
    ):
        with pytest.raises(SourceResolutionError, match="google-drive: Could not extract file ID"):
            resolve_source(url, _ctx(tmp_path))


# Plugins

PLUGIN = textwrap.dedent(
    '''
    from typing import List

    from tricc_oo.resolvers import ResolveContext, SourceResolver, register_resolver
    from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy
    from tricc_oo.strategies.registry import register_input_strategy


    @register_resolver
    class TestResolver(SourceResolver):
        name = "{name}"
        priority = 50

        def handles(self, address: str) -> bool:
            return address.startswith("test://")

        def resolve(self, address: str, ctx: ResolveContext) -> List[str]:
            return ["{target}"]


    @register_input_strategy("PluginInputStrategy")
    class PluginInputStrategy(BaseInputStrategy):
        file_extensions = (".plug",)
    '''
)


def _write_plugin(folder, filename: str, name: str = "test-plugin", target: str = "") -> str:
    path = folder / filename
    path.write_text(PLUGIN.format(name=name, target=target.replace("\\", "/")), encoding="utf-8")
    return str(path)


def test_a_plugin_file_in_tricc_plugins_adds_a_resolver_and_a_strategy(tmp_path, monkeypatch):
    target = _drawio(tmp_path, "a.drawio")
    path = _write_plugin(tmp_path, "my_plugin.py", target=target)
    monkeypatch.setenv("TRICC_PLUGINS", path)
    assert plugins.load_plugins(force=True) == [path]
    assert resolve_source("test://x", _ctx(tmp_path)) == [target]
    assert strategy_registry.get_input_strategy("PluginInputStrategy").file_extensions == (".plug",)
    assert plugins.ORIGINS[("resolver", "test-plugin")] == path
    assert plugins.ORIGINS[("input", "PluginInputStrategy")] == path


def test_a_plugin_module_name_in_tricc_plugins(tmp_path, monkeypatch):
    target = _drawio(tmp_path, "a.drawio")
    _write_plugin(tmp_path, "my_tricc_plugin_mod.py", target=target)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("TRICC_PLUGINS", "my_tricc_plugin_mod")
    plugins.load_plugins(force=True)
    assert resolve_source("test://x", _ctx(tmp_path)) == [target]


def test_an_entry_point_plugin(tmp_path, monkeypatch):
    target = _drawio(tmp_path, "a.drawio")
    path = _write_plugin(tmp_path, "ep_plugin.py", target=target)

    class FakeEntryPoint:
        name = "my_org"
        value = "my_org.tricc_plugin"

        def load(self):
            return plugins._import_path(path)

    monkeypatch.setattr(plugins.metadata, "entry_points", lambda group=None: [FakeEntryPoint()])
    loaded = plugins.load_plugins(force=True)
    assert loaded == ["entry point my_org (my_org.tricc_plugin)"]
    assert resolve_source("test://x", _ctx(tmp_path)) == [target]


def test_a_plugin_replaces_a_built_in_resolver_of_the_same_name(tmp_path, monkeypatch, caplog):
    path = _write_plugin(tmp_path, "override.py", name="google-drive", target=_drawio(tmp_path, "a.drawio"))
    monkeypatch.setenv("TRICC_PLUGINS", path)
    with caplog.at_level(logging.INFO, logger="default"):
        plugins.load_plugins(force=True)
    replaced = [r for r in registered_resolvers() if r.name == "google-drive"]
    assert len(replaced) == 1 and type(replaced[0]).__name__ == "TestResolver"
    assert "replaces" in caplog.text


def test_a_plugin_that_fails_to_import_stops(tmp_path, monkeypatch):
    broken = tmp_path / "broken.py"
    broken.write_text("raise RuntimeError('boom')\n")
    monkeypatch.setenv("TRICC_PLUGINS", str(broken))
    with pytest.raises(plugins.PluginError, match="broken.py.*boom"):
        plugins.load_plugins(force=True)
    monkeypatch.setenv("TRICC_PLUGINS", "no_such_tricc_plugin_module")
    with pytest.raises(plugins.PluginError, match="no_such_tricc_plugin_module"):
        plugins.load_plugins(force=True)
    monkeypatch.delenv("TRICC_PLUGINS")
    plugins.load_plugins(force=True)


def test_list_plugins(tmp_path, monkeypatch, capsys):
    path = _write_plugin(tmp_path, "listed.py", target=_drawio(tmp_path, "a.drawio"))
    monkeypatch.setenv("TRICC_PLUGINS", path)
    plugins.load_plugins(force=True)
    assert cli.main(["--list-plugins"]) == 0
    out = capsys.readouterr().out
    assert "Resolvers (tried in this order):" in out
    assert f"test-plugin  priority 50  [{path}]" in out
    assert "local  priority 1000  [built-in]" in out
    assert f"PluginInputStrategy  [{path}]" in out
    assert "DrawioStrategy  [built-in]" in out


# Credentials


def test_find_auth_json_order(tmp_path, monkeypatch):
    monkeypatch.delenv("TRICC_SAMPLE_AUTH", raising=False)
    project = tmp_path / "project"
    (project / "auth").mkdir(parents=True)
    in_project = project / "auth" / "sample.json"
    in_project.write_text("{}")
    assert find_auth_json("sample", str(project)) == str(in_project)
    env_file = tmp_path / "env.json"
    env_file.write_text("{}")
    monkeypatch.setenv("TRICC_SAMPLE_AUTH", str(env_file))
    assert find_auth_json("sample", str(project)) == str(env_file)


def test_load_credentials_is_strict_json_with_a_quote_hint(tmp_path, monkeypatch):
    monkeypatch.delenv("TRICC_SAMPLE_AUTH", raising=False)
    (tmp_path / "auth").mkdir()
    path = tmp_path / "auth" / "sample.json"
    assert load_credentials("sample", str(tmp_path)) is None
    path.write_text("{\n'api_key':'TOPSECRETVALUE'\n'username':'me'\n}")
    with pytest.raises(CredentialsError) as info:
        load_credentials("sample", str(tmp_path))
    assert "use double quotes" in str(info.value) and "TOPSECRETVALUE" not in str(info.value)
    path.write_text("[1]")
    with pytest.raises(CredentialsError, match="JSON object"):
        load_credentials("sample", str(tmp_path))
    path.write_text(json.dumps({"api_key": "k", "username": "me"}))
    assert load_credentials("sample", str(tmp_path))["username"] == "me"


def test_allowed_for_matches_base_urls(caplog):
    creds = {"api_key": "k", "base_urls": ["dt-test.swisstph-mis.ch", "https://Other.example.org/"]}
    assert allowed_for(creds, "https://dt-test.swisstph-mis.ch/project/x")
    assert allowed_for(creds, "https://other.example.org/project/x")
    assert not allowed_for(creds, "https://evil.example.com/project/x")
    assert not allowed_for(creds, "https://dt-test.swisstph-mis.ch.evil.com/project/x")
    with caplog.at_level(logging.WARNING, logger="default"):
        assert allowed_for({"api_key": "k"}, "https://anywhere.example.com/")
    assert "no base_urls" in caplog.text
