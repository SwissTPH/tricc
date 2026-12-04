"""YamlStrategy reads the flow nodes of the editor's format instead of dropping them.

See fix/20261203-yaml-flow-node-types.md.
"""

import glob
import os
import subprocess
import sys
import tempfile

import pandas as pd
import pytest
import yaml

from tricc_oo.models.tricc import TriccIntervention
from tricc_oo.strategies.input.yaml import YamlActivity, YamlStrategy

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "flow_node_types.yaml")


def test_nodes_after_each_flow_node_reach_the_form():
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [sys.executable, "tests/build.py", "-i", FIXTURE, "-o", out, "-I", "YamlStrategy", "-O", "XLSFormStrategy"],
            cwd=REPO,
            check=True,
            capture_output=True,
            env={**os.environ, "PYTHONPATH": REPO},
        )
        (xlsx,) = glob.glob(os.path.join(out, "**", "*.xlsx"), recursive=True)
        names = set(pd.read_excel(xlsx, sheet_name="survey", dtype=str)["name"].dropna())
    assert {"rate", "after_wait", "after_bridge", "after_link", "after_continue"} <= names


def test_continue_with_is_read_as_create_task(caplog):
    doc = yaml.safe_load(open(FIXTURE, encoding="utf-8"))
    for node in doc["nodes"]:
        if node["type"] == "create_task":
            node["type"] = "continue_with"
    activity = YamlStrategy(FIXTURE)._build_activity(YamlActivity(**doc), TriccIntervention())
    assert "cw" in activity.nodes
    assert "W_CONTINUE_WITH_DEPRECATED" in caplog.text


def test_unknown_node_type_is_an_error():
    doc = yaml.safe_load(open(FIXTURE, encoding="utf-8"))
    doc["nodes"].append({"id": "x", "type": "teleport", "name": "x"})
    with pytest.raises(ValueError, match="E_YAML_NODE_TYPE"):
        YamlStrategy(FIXTURE)._build_activity(YamlActivity(**doc), TriccIntervention())
