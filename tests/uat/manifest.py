"""UAT projects: real content built with the current code and checked as a user would see it.

Clinical content is not kept in this repo. A content repo describes its UAT in a
``uat.yaml`` and is listed in ``TRICC_UAT_DIRS`` (``os.pathsep``-separated folders holding
a ``uat.yaml``)::

    name: global-child
    build:
      inputs: [../../L2/child, ../../L2/common]   # relative to uat.yaml
      output_strategy: OpenSRPStrategy
      args: ["-t"]                                # extra tests/build.py arguments
    package: imci_icrc_global_child               # folder the strategy writes
    scenarios:                                    # played in a browser (tests/uat/e2e)
      - name: sex asked for a child of 2 years 3 months
        questionnaire: questionnaire-registration
        answers: {p_age_years: 2, p_age_months: 3}
        expect:
          visible: [p_sex]
          values: {age_in_months: 27}

See ``tests/uat/README.md``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.environ.get("TRICC_UAT_OUT") or os.path.join(REPO, "tests", "uat", ".out")


@dataclass
class UatProject:
    name: str
    manifest_path: str
    inputs: List[str]
    output_strategy: str
    args: List[str] = field(default_factory=list)
    package: str = ""
    scenarios: List[dict] = field(default_factory=list)

    @property
    def out_dir(self) -> str:
        return os.path.join(OUT_DIR, self.name)

    @property
    def package_dir(self) -> str:
        return os.path.join(self.out_dir, self.package) if self.package else self.out_dir


def load_manifest(folder: str) -> UatProject:
    path = os.path.join(os.path.abspath(os.path.expanduser(folder)), "uat.yaml")
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    base = os.path.dirname(path)
    build = raw.get("build") or {}
    return UatProject(
        name=raw.get("name") or os.path.basename(base),
        manifest_path=path,
        inputs=[os.path.normpath(os.path.join(base, p)) for p in build.get("inputs") or []],
        output_strategy=build.get("output_strategy", "OpenSRPStrategy"),
        args=[str(a) for a in build.get("args") or []],
        package=raw.get("package", ""),
        scenarios=raw.get("scenarios") or [],
    )


def uat_projects() -> List[UatProject]:
    raw = os.environ.get("TRICC_UAT_DIRS", "")
    return [load_manifest(p) for p in raw.split(os.pathsep) if p.strip()]
