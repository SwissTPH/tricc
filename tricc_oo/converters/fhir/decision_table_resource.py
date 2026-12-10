"""A decision table as a ``Parameters`` resource contained in the Questionnaire that reads it.

fix/20261209-fhir-decision-table-contained-lookup.md. The rows are the items of
:func:`tricc_oo.serializers.dmn_instance.instance_items` (the ODK instance rows): one
``parameter`` per item, one ``part`` per set column. ``FHIRStrategy.table_lookup_expression``
reads it with one FHIRPath predicate.
"""

from __future__ import annotations

import re
from typing import Dict

from tricc_oo.models.decision_table import DecisionTable, compile_table
from tricc_oo.serializers.dmn_instance import instance_items

#: id of the ``Parameters`` holding a table
CONTAINED_PREFIX = "dmn-"


def contained_id(table_id: str) -> str:
    """The id of the contained ``Parameters`` of a table: ``dmn-<table>``."""
    return CONTAINED_PREFIX + re.sub(r"[^A-Za-z0-9\-.]", "-", table_id)


def _part(name: str, value) -> Dict[str, object]:
    if isinstance(value, bool):
        return {"name": name, "valueBoolean": value}
    if isinstance(value, int):
        return {"name": name, "valueInteger": value}
    if isinstance(value, float):
        return {"name": name, "valueDecimal": value}
    return {"name": name, "valueString": str(value)}


def contained_parameters(table: DecisionTable, policy: str = "first") -> Dict[str, object]:
    """The table as a ``Parameters`` resource. Bounds are decimals; outputs keep their type
    (decimal, integer, boolean, string) so the lookup returns what the inline expansion returns."""
    outputs = [row.outputs for row in compile_table(table).rows]
    parameters = []
    for item in instance_items(table, policy):
        parts = []
        for column, value in item.items():
            if column == "name" or column.startswith("o"):
                continue
            parts.append(_part(column, float(value) if column.endswith(("_lo", "_hi")) else value))
        row = outputs[int(item["name"][1:].split("_")[0])]
        for j, value in enumerate(row):
            if value is not None and value != "":
                parts.append(_part(f"o{j}", value))
        parameters.append({"name": item["name"], "part": parts})
    return {"resourceType": "Parameters", "id": contained_id(table.id), "parameter": parameters}
