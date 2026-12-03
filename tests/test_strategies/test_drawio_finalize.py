"""Regression test for #119: draw.io ``finalize`` passes the project to ``process_pages``
for every start page when there is no linked main process."""

from types import SimpleNamespace

from tricc_oo.models.tricc import TriccIntervention
from tricc_oo.strategies.input.drawio import DrawioStrategy


def _start_page(name):
    return SimpleNamespace(id=name, name=name)


def test_finalize_without_main_passes_project(monkeypatch):
    project = TriccIntervention()
    page_a, page_b, page_c = _start_page("a"), _start_page("b"), _start_page("c")
    project.start_pages = {"registration": [page_a, page_b], "triage": page_c}

    strategy = DrawioStrategy.__new__(DrawioStrategy)
    seen = []
    monkeypatch.setattr(strategy, "write_terminology", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(strategy, "attach_library_calculates", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(strategy, "execute_linked_process", lambda p: None, raising=False)
    monkeypatch.setattr(strategy, "process_pages", lambda page, proj: seen.append((page, proj)), raising=False)

    assert strategy.finalize(project, "media") is project
    assert [page for page, _ in seen] == [page_a, page_b, page_c]
    assert all(proj is project for _, proj in seen)
