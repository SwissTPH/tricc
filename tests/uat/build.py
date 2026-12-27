"""Build every UAT project with the current code and write ``<out>/index.json`` for the e2e run.

TRICC_UAT_DIRS=../global-almanach/tests/uat python -m tests.uat.build
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from typing import Dict, List, Optional

from tests.uat.manifest import OUT_DIR, REPO, UatProject, uat_projects

logger = logging.getLogger(__name__)


def build_project(project: UatProject) -> Optional[str]:
    """Run ``tests/build.py`` for ``project``; return an error message, or None."""
    shutil.rmtree(project.out_dir, ignore_errors=True)
    os.makedirs(project.out_dir)
    cmd = [
        sys.executable,
        os.path.join(REPO, "tests", "build.py"),
        "-i",
        ",".join(project.inputs),
        "-o",
        project.out_dir,
        "-D",
        project.out_dir,
        "-O",
        project.output_strategy,
        *project.args,
    ]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [REPO, os.environ.get("PYTHONPATH")])))
    with open(os.path.join(project.out_dir, "build.log"), "w", encoding="utf-8") as log:
        proc = subprocess.run(cmd, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
    if proc.returncode != 0:
        return f"{project.name}: build failed (exit {proc.returncode}), see {project.out_dir}/build.log"
    if not os.path.isdir(project.package_dir):
        return f"{project.name}: no package folder {project.package_dir}"
    return None


def write_index(projects: List[UatProject], errors: Dict[str, str]) -> str:
    index = {
        p.name: {
            "package": os.path.relpath(p.package_dir, OUT_DIR),
            "scenarios": p.scenarios,
            "error": errors.get(p.name),
        }
        for p in projects
    }
    path = os.path.join(OUT_DIR, "index.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(index, f, indent=2)
    return path


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    projects = uat_projects()
    if not projects:
        logger.error("TRICC_UAT_DIRS lists no folder with a uat.yaml")
        return 2
    errors = {}
    for project in projects:
        logger.info("building %s", project.name)
        error = build_project(project)
        if error:
            errors[project.name] = error
            logger.error(error)
    logger.info("index: %s", write_index(projects, errors))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
