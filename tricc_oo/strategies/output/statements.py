"""The capability statements generated from the output strategy classes
(feature/20261226-statements-from-code.md, feature/20261226-function-registry.md §3).

Each output strategy with a ``capabilities`` declaration gets a flattened statement: its declared fields
after its parents', its ``operators`` (from ``@implements``, ``registry.supported_operators``), its
``functions`` (the catalogue functions whose operator it implements, and the retrievals its own library
defines, ``library_functions``) and its ``function_docs``.

The runtime builds a strategy's statement from the code (:func:`code_statement`). ``scripts/gen-capabilities.py``
writes the same statements as the published copies (``capabilities/<dir>/statement.json``, its
``package.json``, and ``tricc_oo/data/capabilities/<dir>.json``); with ``--check`` it fails on a difference.
A strategy without a declaration gets no statement: a plugin declares ``capabilities`` in code
(:func:`undeclared_statements` names the hand-written statements left without one).
"""

from __future__ import annotations

import functools
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from tricc_oo.converters.capabilities import TABLE_OPERATORS
from tricc_oo.lang.functions import FUNCTIONS, doc_key, functions_with
from tricc_oo.strategies.output.registry import operator_docs, supported_operators

#: the repository folder of the statement packages (a source checkout)
CAPABILITIES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), "capabilities")
#: the copies shipped with tricc_oo
BUILTIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                           "capabilities")

# ---------------------------------------------------------------- what a strategy writes


def strategy_operators(cls: type) -> Dict[str, List[str]]:
    """``{operator name: [contexts]}`` the strategy writes, sorted by name (decision-table operators left out:
    they are checked as the ``decision_table_calls`` feature)."""
    return {
        op.name: contexts
        for op, contexts in sorted(supported_operators(cls).items(), key=lambda item: item[0].name)
        if op.name not in TABLE_OPERATORS
    }


def strategy_functions(cls: type) -> List[str]:
    """The catalogue functions the strategy writes, sorted: those whose operator it implements and the
    retrievals its own library defines."""
    from tricc_oo.models.base import TriccOperator

    operators = [TriccOperator[name] for name in strategy_operators(cls)]
    names = set(functions_with(operators))
    names |= {n for n in getattr(cls, "library_functions", ()) if n in FUNCTIONS and FUNCTIONS[n].operator is None}
    return sorted(names)


def generated_lists(cls: type) -> Dict[str, Any]:
    """``{"operators": …, "functions": …}`` of a strategy."""
    return {"operators": strategy_operators(cls), "functions": strategy_functions(cls)}


def output_texts(cls: type) -> Dict[str, str]:
    """``{function: English text}``: this output's own texts (``@implements(doc=…)``) for the functions it
    writes."""
    docs = operator_docs(cls)
    return {
        name: docs[FUNCTIONS[name].operator]
        for name in strategy_functions(cls)
        if FUNCTIONS[name].operator is not None and FUNCTIONS[name].operator in docs
    }


def _depth(package: str, statements: Dict[str, Dict[str, Any]]) -> int:
    depth, seen = 0, {package}
    parent = (statements.get(package) or {}).get("extends")
    while parent and parent["package"] in statements and parent["package"] not in seen:
        depth += 1
        seen.add(parent["package"])
        parent = statements[parent["package"]].get("extends")
    return depth


def function_docs(statements: Dict[str, Dict[str, Any]]) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, str]]:
    """The output-specific texts of every statement, grouped by text (§3, §4).

    Outputs are taken parents first (then by package id); a text gets the key of the first output that has it,
    ``cql_function.<first function>.docs.<options key>``, and every output with the same text shares that key.

    Args:
        statements: The statements by package id.

    Returns:
        ``({package id: [{"key", "functions"}]}, {key: English text})``.
    """
    from tricc_oo.strategies.registry import get_output_strategy

    keys: Dict[str, str] = {}
    per_package: Dict[str, List[Dict[str, Any]]] = {}
    for package in sorted(statements, key=lambda p: (_depth(p, statements), p)):
        data = statements[package]
        try:
            cls = get_output_strategy(data["strategy"])
        except Exception:  # a statement of a strategy that is not loaded: nothing to say
            continue
        by_text: Dict[str, List[str]] = {}
        for name, text in sorted(output_texts(cls).items()):
            by_text.setdefault(text, []).append(name)
        entries = []
        for text, names in by_text.items():
            if text not in keys:
                output_key = (data.get("options") or {}).get("key") or package.rsplit("-", 1)[-1]
                keys[text] = doc_key(names[0], output_key)
            entries.append({"key": keys[text], "functions": names})
        if entries:
            per_package[package] = sorted(entries, key=lambda e: e["functions"][0])
    return per_package, {key: text for text, key in keys.items()}


# ---------------------------------------------------------------- flattened statements (statements-from-code §2)

#: the npm scope of the built-in statements
SCOPE = "@tricc"


def package_id(package: str) -> str:
    """``@tricc/capabilities-<package>``; a package that names its scope (``@acme/x``) is kept."""
    return package if package.startswith("@") else f"{SCOPE}/capabilities-{package}"


def package_dir(package: str) -> str:
    """The folder of a statement package: ``<package>``, or the name after the scope."""
    return package.split("/", 1)[1] if package.startswith("@") else package


def _major_range(version: str) -> str:
    return f"^{int(version.split('.')[0])}.0.0"


def flattened_statement(cls: type, versions: Dict[str, str], docs: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The statement of a strategy with a declaration, flattened: every field after its parents' declarations,
    no ``add`` / ``remove``; ``extends`` only says where it comes from (§2, §4).

    Args:
        cls: The strategy class (it or a parent has ``capabilities``).
        versions: ``{package id: version}``: the versions are never generated, they are kept from the
            committed files (a new package starts at ``1.0.0``).
        docs: ``function_docs`` by package id; None: computed from ``cls`` alone.
    """
    from tricc_oo.converters.lang_data import lang_version
    from tricc_oo.strategies.output.capabilities import resolve_capabilities

    resolved = resolve_capabilities(cls)
    if resolved is None:
        raise ValueError(f"{cls.__name__} declares no capabilities")
    package = package_id(resolved.package)
    out: Dict[str, Any] = {
        "$schema": "../statement.schema.json",
        "id": package,
        "version": versions.get(package, "1.0.0"),
        "strategy": resolved.strategy,
        "description": resolved.description,
        "description_key": f"output.{resolved.key}.description",
        "lang": _major_range(lang_version()),
    }
    if resolved.parent is not None:
        parent = package_id(resolve_capabilities(resolved.parent).package)
        out["extends"] = {"package": parent, "version": _major_range(versions.get(parent, "1.0.0"))}
    out["contexts"] = list(getattr(cls, "expression_contexts", ("form",)))
    out.update(generated_lists(cls))
    entries = (docs or {}).get(package) if docs is not None else None
    if docs is None:
        by_text: Dict[str, List[str]] = {}
        for name, text in sorted(output_texts(cls).items()):
            by_text.setdefault(text, []).append(name)
        entries = [{"key": doc_key(names[0], resolved.key), "functions": names} for names in by_text.values()] or None
    if entries:
        out["function_docs"] = entries
    out["retrieval_contexts"] = [c.value for c in resolved.retrieval_contexts]
    out["populate_contexts"] = [c.value for c in resolved.populate_contexts]
    out["data_types"] = list(resolved.data_types)
    out["features"] = [f.value for f in resolved.features]
    if resolved.limits:
        out["limits"] = dict(resolved.limits)
    options: Dict[str, Any] = {
        "key": resolved.key,
        "description": f"Settings of the {resolved.strategy} output (tricc.yaml outputs.{resolved.key}).",
    }
    schema = resolved.options.own_schema()
    if schema:
        options["schema"] = _with_keys(schema, f"output.{resolved.key}.option.")
    out["options"] = options
    return out


def _with_keys(schema: Dict[str, Any], prefix: str) -> Dict[str, Any]:
    """The options schema with a ``description_key`` after each property's description (§3)."""
    out = dict(schema)
    if "properties" in schema:
        properties = {}
        for name, prop in schema["properties"].items():
            prop = _with_keys(prop, f"{prefix}{name}.")
            if "description" in prop:
                items = list(prop.items())
                at = [k for k, _ in items].index("description") + 1
                prop = dict(items[:at] + [("description_key", f"{prefix}{name}")] + items[at:])
            properties[name] = prop
        out["properties"] = properties
    return out


def package_json(statement: Dict[str, Any], package: str) -> Dict[str, Any]:
    """The npm manifest of a statement package (its version is the statement's)."""
    data: Dict[str, Any] = {
        "name": statement["id"],
        "version": statement["version"],
        "description": f"TRICC capability statement: {statement['description']}",
        "license": "MPL-2.0",
        "repository": {
            "type": "git",
            "url": "https://github.com/SwissTPH/tricc.git",
            "directory": f"capabilities/{package_dir(package)}",
        },
        "main": "statement.json",
        "files": ["statement.json", "CHANGELOG.md"],
        "keywords": ["tricc", "capability-statement", statement["strategy"]],
    }
    if statement.get("extends"):
        data["dependencies"] = {statement["extends"]["package"]: statement["extends"]["version"]}
    return data


def flattened_files(
    root: str = CAPABILITIES_DIR, builtin: Optional[str] = BUILTIN_DIR, classes: Optional[List[type]] = None
) -> Dict[str, str]:
    """``{path: content}``: for each strategy with its own declaration, ``<root>/<dir>/statement.json``, its
    ``package.json`` and the copy ``<builtin>/<dir>.json``; the versions kept from the files under ``root``.

    Args:
        classes: The strategies to write; None: every registered strategy with its own declaration.
    """
    from tricc_oo.strategies.output.capabilities import declared_classes, resolve_capabilities

    versions = published_versions()
    if os.path.isdir(root):
        versions.update({package: data["version"] for package, (_, data) in _load(root).items()})
    every = declared_classes()
    classes = every if classes is None else classes
    # the docs are grouped over every output (a plugin's text may be the same as a built-in one)
    statements = {}
    for cls in every:
        statement = flattened_statement(cls, versions, docs={})
        statements[statement["id"]] = statement
    docs = function_docs(statements)[0]
    files: Dict[str, str] = {}
    for cls in classes:
        resolved = resolve_capabilities(cls)
        statement = flattened_statement(cls, versions, docs=docs)
        folder = os.path.join(root, package_dir(resolved.package))
        content = dump_statement(statement)
        files[os.path.join(folder, "statement.json")] = content
        files[os.path.join(folder, "package.json")] = json.dumps(
            package_json(statement, resolved.package), indent=2, ensure_ascii=False) + "\n"
        if builtin:
            files[os.path.join(builtin, f"{package_dir(resolved.package)}.json")] = content
    return files


# ---------------------------------------------------------------- the file layout


def _inline(value: Any) -> str:
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{ " + ", ".join(f"{json.dumps(k)}: {_inline(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_inline(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def _block(value: Any, indent: int, one_per_line: bool = False) -> str:
    pad = " " * (indent + 2)
    if isinstance(value, dict):
        if not value:
            return "{}"
        rows = [
            f"{pad}{json.dumps(k)}: {_inline(v) if one_per_line else _block(v, indent + 2)}" for k, v in value.items()
        ]
        return "{\n" + ",\n".join(rows) + "\n" + " " * indent + "}"
    if isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
        return "[\n" + ",\n".join(f"{pad}{_inline(v)}" for v in value) + "\n" + " " * indent + "]"
    return _inline(value)


def dump_statement(data: Dict[str, Any]) -> str:
    """A statement as the files write it: two-space blocks, lists of names on one line, one operator per line,
    an object inside a list on one line."""
    rows = []
    for key, value in data.items():
        if key == "operators":
            text = _block(value, 2, one_per_line=True)
        else:
            text = _block(value, 2)
        rows.append(f"  {json.dumps(key)}: {text}")
    return "{\n" + ",\n".join(rows) + "\n}\n"


# ---------------------------------------------------------------- the files


def _load(root: str) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """``{package id: (dir name, statement)}`` of the statements under ``root``."""
    out = {}
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name, "statement.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
            out[data["id"]] = (name, data)
    return out


def texts() -> Dict[str, str]:
    """``{translation key: English text}`` for ``tricc_oo/lang/texts/en.json``: the outputs' own function
    texts (#209 §4) and the capability texts (statements-from-code §3), from the declared strategies."""
    from tricc_oo.strategies.output.capabilities import capability_texts, declared_classes

    classes = declared_classes()
    versions = published_versions()
    statements = {}
    for cls in classes:
        statement = flattened_statement(cls, versions, docs={})
        statements[statement["id"]] = statement
    out = dict(function_docs(statements)[1])
    out.update(capability_texts(classes))
    return out


def undeclared_statements(root: str) -> List[str]:
    """The ``<root>/<dir>/statement.json`` files that no registered strategy's declaration writes: hand-written
    statements (#209 generated their lists as ``add`` / ``remove``), which a strategy must now declare in code."""
    from tricc_oo.strategies.output.capabilities import declared_classes, resolve_capabilities

    if not os.path.isdir(root):
        return []
    declared = {package_id(resolve_capabilities(cls).package) for cls in declared_classes()}
    return [
        os.path.join(root, name, "statement.json") for package, (name, _) in _load(root).items()
        if package not in declared
    ]


def all_files(
    root: str = CAPABILITIES_DIR, builtin: Optional[str] = BUILTIN_DIR, classes: Optional[List[type]] = None
) -> Dict[str, str]:
    """Every generated file: the flattened statements of the declared strategies with their ``package.json``,
    and the schema copy (built-in root only).

    Args:
        classes: The declared strategies to write; None: the built-in ones under the built-in root, none
            elsewhere (a plugin names its own).

    Raises:
        ValueError: A statement under ``root`` that no declaration writes (:func:`undeclared_statements`).
    """
    from tricc_oo.lang.generate import statement_schema

    undeclared = undeclared_statements(root)
    if undeclared:
        raise ValueError(
            "no output strategy declares the statement(s) " + ", ".join(undeclared) + ": declare `capabilities` "
            "on the strategy class (feature/20261226-statements-from-code.md §1) and import its module "
            "(gen-capabilities --import); hand-written statements are not generated"
        )
    builtin_root = os.path.abspath(root) == os.path.abspath(CAPABILITIES_DIR)
    if classes is None and not builtin_root:
        classes = []
    files = flattened_files(root, builtin, classes)
    if builtin_root:
        files[os.path.join(root, "statement.schema.json")] = statement_schema()
    return files


# ---------------------------------------------------------------- the statements the runtime reads


@functools.lru_cache(maxsize=1)
def _published_versions() -> Tuple[Tuple[str, str], ...]:
    out = []
    if os.path.isdir(BUILTIN_DIR):
        for name in sorted(os.listdir(BUILTIN_DIR)):
            if name.endswith(".json"):
                with open(os.path.join(BUILTIN_DIR, name), encoding="utf-8") as file:
                    data = json.load(file)
                out.append((data["id"], data["version"]))
    return tuple(out)


def published_versions() -> Dict[str, str]:
    """``{package id: version}`` of the statements tricc_oo ships. A version is a release fact, not a
    declaration: it is bumped in the published files with the CHANGELOG and never generated, so it is the
    one field read from the published copies (the runtime takes everything else from the code)."""
    return dict(_published_versions())


def code_statement(strategy: str) -> Optional[Dict[str, Any]]:
    """The flattened statement of the registered output strategy ``strategy``, built from its own ``capabilities``
    and its registered writers (feature/20261226-statements-from-code.md, 2026-12-27): what the runtime reads in
    place of the generated files. None when the strategy is not registered or has no declaration of its own.
    The version is the published one (:func:`published_versions`; ``1.0.0`` for a plugin, whose published
    files tricc_oo does not ship); ``function_docs`` is left out (no reader of a resolved statement needs it)."""
    import tricc_oo.strategies  # noqa: F401 — the built-in strategies register on import
    from tricc_oo.strategies.registry import OUTPUT_STRATEGIES

    cls = OUTPUT_STRATEGIES.get(strategy)
    if cls is None or "capabilities" not in vars(cls):
        return None
    return flattened_statement(cls, published_versions(), docs={})


def code_statements() -> Dict[str, Dict[str, Any]]:
    """``{package id: statement}``: :func:`code_statement` of every registered strategy with a declaration."""
    from tricc_oo.strategies.output.capabilities import declared_classes

    versions = published_versions()
    statements = (flattened_statement(cls, versions, docs={}) for cls in declared_classes())
    return {statement["id"]: statement for statement in statements}


def _read(path: str) -> Optional[str]:
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", newline="") as file:
        return file.read()


def write(
    root: str = CAPABILITIES_DIR, builtin: Optional[str] = BUILTIN_DIR, classes: Optional[List[type]] = None
) -> List[str]:
    """Write the generated statements; the paths whose content changed."""
    changed = []
    for path, content in all_files(root, builtin, classes).items():
        if _read(path) != content:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(content)
            changed.append(path)
    return changed


def stale(
    root: str = CAPABILITIES_DIR, builtin: Optional[str] = BUILTIN_DIR, classes: Optional[List[type]] = None
) -> List[str]:
    """The generated files that are missing or differ from the code."""
    return [path for path, content in all_files(root, builtin, classes).items() if _read(path) != content]
