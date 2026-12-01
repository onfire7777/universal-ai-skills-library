import unittest

from handoffs import score_handoffs


class HandoffTests(unittest.TestCase):
    def test_one_middle_stage_must_join_both_operations(self):
        case = {"handoffs": [["source", "edit"], ["edit", "inspect"]]}
        row = {"groundedStages": 4, "executable": True, "allCriteria": True,
               "contributions": [{"stage": s, "checks": [c]} for s, c in
                                 [("a", "source"), ("b", "edit"), ("c", "edit"), ("d", "inspect")]],
               "stageTrace": [{"id": s, "dependsOn": parents} for s, parents in
                              [("a", []), ("b", ["a"]), ("c", []), ("d", ["c"])]]}
        self.assertFalse(score_handoffs(case, row)["complete"])
        row["stageTrace"][2]["dependsOn"] = ["b"]
        self.assertTrue(score_handoffs(case, row)["complete"])
        row["allCriteria"] = False
        self.assertFalse(score_handoffs(case, row)["complete"])
