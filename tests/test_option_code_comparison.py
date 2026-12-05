"""An option code compared with its select ("signs" = "rash") is the answer code.

See feature/20261204-requires-derived-calculates.md (option codes in comparisons).
"""

import glob

import pandas as pd

from tricc_oo.cli import main as cli_main


def test_compared_option_is_the_code_not_the_option_calculate(tmp_path):
    out = tmp_path / "out"
    argv = ["-i", "tests/data/yaml/option_code_comparison.yaml", "-o", str(out), "-I", "YamlStrategy"]
    assert cli_main(argv + ["-O", "XLSFormCHTStrategy"]) == 0
    (form,) = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    survey = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("").set_index("name")
    assert survey.loc["only_rash", "relevance"] == "coalesce(${signs},'')='rash'"
    assert survey.loc["has_rash", "relevance"] == "${rash}>=1"
    assert survey.loc["not_red", "relevance"] == "coalesce(${color},'')!='red'"
