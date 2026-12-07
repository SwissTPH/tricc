"""Retrievals read from a CQL library (feature/20261201-logic-library-retrievals.md).

A retrieval is a ``define "#code"`` with ``@retrieval.*`` doc-comment tags in a tricc.yaml
library; tricc-frontend writes new ones to ``cql/logic.cql``. A project may still keep a
retrieval dictionary, read as before. ``calculate_functions_library`` is ``calculate_functions``
with its retrievals written in ``cql/logic.cql`` instead of the dictionary: it must build to the
same output.

Run with:
    python -m pytest tests/test_logic_library_retrievals.py -v
"""

from __future__ import annotations

import glob
import json
import logging
import os
from types import SimpleNamespace

import pytest

from tricc_oo.converters.cql_library import parse_cql_library, parse_cql_library_retrievals
from tricc_oo.converters.fhir.populate_helper import retrieval_library_body
from tricc_oo.converters.retrieval import (
    Retrieval,
    TriccRetrievalError,
    read_project_retrievals,
    read_retrieval,
)
from tricc_oo.runner import run_project_build
from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy

HERE = os.path.dirname(__file__)
ORIGINAL = os.path.join(HERE, "data", "projects", "calculate_functions")
IN_LIBRARY = os.path.join(HERE, "data", "projects", "calculate_functions_library")
VECTORS = os.path.join(HERE, "data", "retrieval_cql_vectors.json")


def _read(path):
    with open(path, encoding="utf-8") as file:
        return file.read()


def _sources(root, pattern):
    return [(p, _read(p)) for p in sorted(glob.glob(os.path.join(root, pattern)))]


def _project(root, retrieve_code_system=None):
    """The terminology and libraries of a project folder, loaded as the runner loads them."""
    project = SimpleNamespace(
        code_systems={},
        value_sets={},
        terminology_concepts=set(),
        library_calculates=[],
        library_retrievals={},
        function_signatures={},
        calculate_code_system=None,
        retrieve_code_system=retrieve_code_system,
    )
    BaseInputStrategy.load_terminology(project, _sources(root, "terminology/*.codesystem.json"))
    BaseInputStrategy.load_libraries(
        project, _sources(root, "libraries/*.cql") + _sources(root, "cql/*.cql")
    )
    return project


# ------------------------------------------------------------------ the CQL body (shared vectors)


def test_the_fhir_body_matches_the_shared_vectors():
    """The frontend writes the same body (packages/core/src/terminology/__vectors__/)."""
    for case in json.loads(_read(VECTORS))["cases"]:
        r = case["retrieval"]
        retrieval = Retrieval(
            code=case["code"],
            context=r["context"],
            function=r.get("function"),
            reads_code=r.get("reads"),
            period=r.get("period"),
            expressions={"text/cql": r["cql"]} if "cql" in r else {},
        )
        if case["read"]:
            retrieval.reads_data_type = case["read"].get("dataType")
            retrieval.reads_concept_type = case["read"].get("conceptType")
        assert (case["code"], retrieval_library_body(retrieval)) == (case["code"], case["cql"])


# ------------------------------------------------------------------ reading the tags


LIBRARY = """library Logic version '1.0.0'

define "AdultAge": 18

/*
 * @retrieval.context: history
 * @retrieval.function: Latest
 * @retrieval.reads: weight
 * @retrieval.period: P30D
 */
define "#prev_weight":
  ValueAsDecimal(GetHistoryObservationValueSince('weight', Now() - 30 days, 1, null))

/*
 * @retrieval.context: custom
 * @retrieval.reads: http://example.org/fhir/CodeSystem/demo|weight
 * @retrieval.cql: Helper.ValueAsDecimal(Helper.GetObservationValue({{code}}))
 * @retrieval.xlsform: ''
 */
define "#last_weight":
  Helper.ValueAsDecimal(Helper.GetObservationValue("weight"))

/*
 * @retrieval.context: custom
 */
define "#plain":
  AgeInYears * 12
"""


def test_a_library_retrieval_is_read_from_its_tags():
    retrievals = parse_cql_library_retrievals(LIBRARY, "logic.cql")
    assert list(retrievals) == ["#prev_weight", "#last_weight", "#plain"]
    prev = retrievals["#prev_weight"]
    assert (prev.context, prev.function, prev.reads_code, prev.reads_system, prev.period) == (
        "history",
        "Latest",
        "weight",
        None,
        "P30D",
    )
    last = retrievals["#last_weight"]
    assert last.reads_system == "http://example.org/fhir/CodeSystem/demo"
    assert last.expressions == {
        "text/cql": "Helper.ValueAsDecimal(Helper.GetObservationValue({{code}}))",
        "text/x-xlsform": "''",
    }
    # Without @retrieval.cql, a custom retrieval's CQL is its body.
    assert retrievals["#plain"].expressions == {"text/cql": "AgeInYears * 12"}


@pytest.mark.parametrize(
    "reads, system",
    [
        ("weight", None),  # the first CodeSystem that holds it
        ("demo|weight", "demo"),  # the CodeSystem id
        ("http://example.org/fhir/CodeSystem/demo|weight", None),
    ],
)
def test_reads_resolves_to_the_url_of_its_code_system(reads, system):
    project = _project(ORIGINAL)
    project.library_retrievals = parse_cql_library_retrievals(
        f'/*\n@retrieval.context: history\n@retrieval.function: Latest\n@retrieval.reads: {reads}\n*/\n'
        'define "#w": null\n',
        "logic.cql",
    )
    assert project.library_retrievals["#w"].reads_system == (system or reads.rpartition("|")[0] or None)
    read = read_project_retrievals(project)["#w"]
    assert (read.reads_code, read.reads_system, read.reads_data_type) == (
        "weight",
        "http://example.org/fhir/CodeSystem/demo",
        "decimal",
    )


def test_reads_in_a_code_system_without_the_concept_is_not_resolved(caplog):
    project = _project(ORIGINAL)
    project.library_retrievals = parse_cql_library_retrievals(
        '/*\n@retrieval.context: history\n@retrieval.function: Latest\n@retrieval.reads: demo-calculate|weight\n*/\n'
        'define "#w": null\n',
        "logic.cql",
    )
    with caplog.at_level(logging.WARNING):
        read = read_project_retrievals(project)["#w"]
    assert read.reads_data_type is None
    assert "not a project concept in 'demo-calculate'" in caplog.text


def test_the_catalogue_functions_of_develop_are_library_functions():
    """LatestDate and the medication reads (populate-read-date, populate-medication) are
    ``@retrieval.function`` values; a prescription read of a concept that is not a drug fails."""
    project = _project(ORIGINAL)
    project.library_retrievals = parse_cql_library_retrievals(
        "/*\n@retrieval.context: history\n@retrieval.function: LatestDate\n@retrieval.reads: weight\n"
        "@retrieval.period: P3M\n*/\ndefine \"#weight_date\": null\n",
        "logic.cql",
    )
    read = read_project_retrievals(project)["#weight_date"]
    assert (read.function, read.value_type, read.period) == ("LatestDate", "dateTime", "P3M")
    project.library_retrievals = parse_cql_library_retrievals(
        "/*\n@retrieval.context: history\n@retrieval.function: Dosage\n@retrieval.reads: weight\n*/\n"
        "define \"#weight_dosage\": null\n",
        "logic.cql",
    )
    with pytest.raises(TriccRetrievalError, match="reads prescriptions"):
        read_project_retrievals(project)


def test_a_retrieval_is_not_a_library_calculate():
    assert parse_cql_library(LIBRARY, "logic.cql") == [("AdultAge", "18")]


@pytest.mark.parametrize(
    "comment, error",
    [
        ("@retrieval.context: history\n@retrieval.when: P1D", "E_RETRIEVAL_TAG"),
        ("@retrieval.context: tomorrow", "E_RETRIEVAL_TAG"),
        ("@retrieval.context: patient\n@retrieval.function: Latest", "not allowed in context"),
        ("@retrieval.context: history\n@retrieval.function: Latest", "needs 'reads'"),
    ],
)
def test_a_retrieval_that_is_not_valid_fails(comment, error):
    with pytest.raises(TriccRetrievalError, match=error):
        parse_cql_library_retrievals(f'/*\n{comment}\n*/\ndefine "#x": null\n', "logic.cql")


def test_a_retrieval_defined_twice_fails():
    twice = '/* @retrieval.context: patient\n@retrieval.function: AgeInYears */\ndefine "#x": AgeInYears\n'
    with pytest.raises(TriccRetrievalError, match="E_RETRIEVAL_TWICE"):
        parse_cql_library_retrievals(twice + twice.replace("AgeInYears", "AgeInDays"), "logic.cql")
    project = _project(ORIGINAL, retrieve_code_system="demo-retrieve")
    project.library_retrievals = parse_cql_library_retrievals(
        '/* @retrieval.context: patient\n@retrieval.function: AgeInYears */\ndefine "#age_years": AgeInYears\n',
        "logic.cql",
    )
    with pytest.raises(TriccRetrievalError, match="E_RETRIEVAL_TWICE"):
        read_project_retrievals(project)


# ------------------------------------------------------------------ the project in library form


def _comparable(retrieval):
    return retrieval.model_dump(exclude={"label"})


def test_the_library_reads_as_the_retrieval_dictionary():
    before = read_project_retrievals(_project(ORIGINAL, retrieve_code_system="demo-retrieve"))
    after = read_project_retrievals(_project(IN_LIBRARY))
    assert list(after) == list(before)
    for code, retrieval in before.items():
        # reads is written `weight` and `demo|weight`: both resolve to the demo CodeSystem's url
        assert _comparable(after[code]) == _comparable(retrieval)
        # the label is the calculate-dictionary concept with the same code
        assert after[code].label == retrieval.label


def test_the_library_bodies_are_what_fhir_writes():
    project = _project(IN_LIBRARY)
    retrievals = read_project_retrievals(project)
    library = _read(os.path.join(IN_LIBRARY, "cql", "logic.cql"))
    for code, retrieval in retrievals.items():
        if retrieval.context == "custom":
            continue
        assert f'define "{code}":\n  {retrieval_library_body(retrieval)}\n' in library


def test_the_dictionary_is_still_read():
    """An older project keeps its retrieval dictionary (read_retrieval)."""
    project = _project(ORIGINAL, retrieve_code_system="demo-retrieve")
    (concept,) = [
        c for c in project.code_systems["demo-retrieve"].concept if c.code == "#age_years"
    ]
    assert read_retrieval(concept).function == "AgeInYears"
    assert set(read_project_retrievals(project)) == {"#prev_weight", "#age_years", "#last_weight"}


#: an activity that reads every retrieval, added to a copy of each project for the build check
READER = """id: readings
title: Readings
process: main
nodes:
  - {id: x_start, type: activity_start, name: readings, label: Readings}
  - {id: x_sum, type: calculate, name: readings_sum, label: Readings,
     calculate: '"#prev_weight" + "#age_years" + "#last_weight"'}
  - {id: x_note, type: note, name: readings_note, label: "Readings ${readings_sum}"}
  - {id: x_end, type: activity_end, name: readings_end, label: End of readings}
edges:
  - {id: e1, source: x_start, target: x_note}
  - {id: e2, source: x_note, target: x_end}
"""


def _with_reader(root, tmp):
    """A copy of the project whose intervention also lists the READER activity."""
    import shutil

    copy = tmp / os.path.basename(root)
    shutil.copytree(root, copy)
    (copy / "activities" / "readings.activity.yaml").write_text(READER, encoding="utf-8")
    config = (copy / "tricc.yaml").read_text(encoding="utf-8")
    listed = "      - activities/registration.activity.yaml\n"
    assert listed in config
    (copy / "tricc.yaml").write_text(
        config.replace(listed, listed + "      - activities/readings.activity.yaml\n"), encoding="utf-8"
    )
    return str(copy)


STRATEGIES = ("XLSFormStrategy", "XLSFormCHTStrategy", "FHIRStrategy")

#: the output modules that stamp a build time (``%Y%m%d%H%M`` content versions)
_CLOCK_MODULES = (
    "tricc_oo.strategies.output.base_output_strategy",
    "tricc_oo.strategies.output.xls_form",
    "tricc_oo.strategies.output.xlsform_cht",
    "tricc_oo.strategies.output.fhir_form",
)


@pytest.fixture(autouse=True)
def _frozen_build_time(monkeypatch):
    """One build time for every build of a test: two builds compared byte for byte must not
    differ by a content version stamped in another minute (fix/20261207-library-test-build-time.md)."""
    import datetime
    import importlib

    class _Frozen(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, 12, 0, tzinfo=tz)

    clock = SimpleNamespace(**{k: getattr(datetime, k) for k in dir(datetime) if not k.startswith("__")})
    clock.datetime = _Frozen
    for name in _CLOCK_MODULES:
        monkeypatch.setattr(importlib.import_module(name), "datetime", clock)


def _outputs(root, out, strategies=STRATEGIES):
    """Every output file of the strategies, by path relative to ``out``, as comparable text."""
    import pandas as pd

    logging.disable(logging.WARNING)
    try:
        for strategy in strategies:
            assert run_project_build(root, str(out / strategy), cli_output_strategy=strategy) == 0
    finally:
        logging.disable(logging.NOTSET)
    files = {}
    for path in sorted(glob.glob(str(out / "**" / "*"), recursive=True)):
        rel = os.path.relpath(path, out)
        if os.path.isdir(path) or ".tricc-drive-cache" in rel or "codesystem.json" in rel:
            continue
        if path.endswith(".xlsx"):
            sheets = pd.read_excel(path, sheet_name=None, dtype=str)
            files[rel] = {name: sheet.fillna("").to_dict("records") for name, sheet in sheets.items()}
        else:
            with open(path, "rb") as file:
                files[rel] = file.read()
    return files


def _same(before, after):
    assert sorted(after) == sorted(before)
    assert len(before) > 3
    for path in before:
        assert after[path] == before[path], path


def test_the_project_in_library_form_builds_to_the_same_output(tmp_path):
    before = _outputs(ORIGINAL, tmp_path / "original")
    # the content version is the frozen build time, not the minute of each build
    assert any(b"202601011200" in content for content in before.values())
    _same(before, _outputs(IN_LIBRARY, tmp_path / "library"))


def test_every_library_retrieval_builds_to_the_same_fhir(tmp_path):
    """With an activity reading all three (XLSForm has no mapping for AgeInYears: FHIR only)."""
    before = _outputs(_with_reader(ORIGINAL, tmp_path / "a"), tmp_path / "original", ("FHIRStrategy",))
    after = _outputs(_with_reader(IN_LIBRARY, tmp_path / "b"), tmp_path / "library", ("FHIRStrategy",))
    cql = b"".join(v for k, v in before.items() if k.endswith(".cql"))
    for code in (b"#prev_weight", b"#age_years", b"#last_weight"):
        assert code in cql
    _same(before, after)
