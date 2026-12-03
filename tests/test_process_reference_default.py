"""process_reference writes a rewritten default back to the default (#148)."""

import unittest

from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference
from tricc_oo.models.ordered_set import OrderedSet
from tricc_oo.models.tricc import TriccNodeActivity, TriccNodeInteger, TriccNodeMainStart
from tricc_oo.visitors.tricc import process_reference


class TestProcessReferenceDefault(unittest.TestCase):
    def test_default_and_relevance_are_rewritten_in_place(self):
        start = TriccNodeMainStart(id="start", name="start", label="Start")
        activity = TriccNodeActivity(id="act", name="act", root=start, label="Act", nodes={start.id: start})
        age = TriccNodeInteger(id="age", name="age", label="Age", path_len=1)
        weight = TriccNodeInteger(id="w", name="weight", label="Weight", path_len=1)
        dose = TriccNodeInteger(
            id="dose",
            name="dose",
            label="Dose",
            relevance=TriccOperation(TriccOperator.EXISTS, [TriccReference("age")]),
            default=TriccOperation(TriccOperator.MULTIPLIED, [TriccReference("weight"), TriccReference("weight")]),
            path_len=2,
        )
        processed = OrderedSet()
        for node in (start, age, weight, dose):
            node.activity = activity
            node.group = activity
            activity.nodes[node.id] = node
        for node in (start, age, weight):
            processed.add(node)

        ok = process_reference(
            dose, processed_nodes=processed, calculates={}, used_calculates=None, replace_reference=True, warn=False
        )

        self.assertTrue(ok)
        self.assertEqual(dose.relevance.operator, TriccOperator.EXISTS)
        self.assertEqual(dose.relevance.reference, [age])
        self.assertEqual(dose.default.operator, TriccOperator.MULTIPLIED)
        self.assertEqual(dose.default.reference, [weight, weight])


if __name__ == "__main__":
    unittest.main()
