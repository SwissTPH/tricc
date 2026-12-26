"""Write the generated files of ``@tricc/lang`` (feature/20261226-function-registry.md §3).

``functions.json`` comes from the function registry (``tricc_oo/lang/functions.py``); ``texts/en.json``
holds the English texts behind its translation keys and those of the outputs' own texts (the
``function_docs`` of the capability statements, from ``@implements``; §4).
``scripts/gen-lang.py`` writes them; with ``--check`` it fails when a committed file differs.
"""

from __future__ import annotations

import os
from typing import Dict, List

import json

from tricc_oo.lang.functions import doc_texts, dump_catalogue

#: the package folder
LANG_DIR = os.path.dirname(os.path.abspath(__file__))


#: the English texts (a translation is ``texts/<lang>.json`` with the same keys, English as fallback)
TEXTS_FILE = "texts/en.json"


def english_texts() -> Dict[str, str]:
    """``{translation key: English text}``: the functions' common texts and the outputs' own texts."""
    import tricc_oo.strategies  # noqa: F401  (registers the built-in output strategies)
    from tricc_oo.strategies.output.statements import texts

    out = dict(doc_texts())
    out.update(texts())
    return dict(sorted(out.items()))


def generated_files() -> Dict[str, str]:
    """``{path relative to tricc_oo/lang: content}`` of every generated file."""
    return {
        "functions.json": dump_catalogue(),
        TEXTS_FILE: json.dumps(english_texts(), indent=2, ensure_ascii=False) + "\n",
    }


def write(root: str = LANG_DIR) -> List[str]:
    """Write the generated files under ``root``; the paths whose content changed."""
    changed = []
    for name, content in generated_files().items():
        path = os.path.join(root, name)
        if _read(path) != content:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(content)
            changed.append(path)
    return changed


def stale(root: str = LANG_DIR) -> List[str]:
    """The generated files under ``root`` that are missing or differ from the registry."""
    return [os.path.join(root, n) for n, c in generated_files().items() if _read(os.path.join(root, n)) != c]


def _read(path: str):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", newline="") as file:
        return file.read()
