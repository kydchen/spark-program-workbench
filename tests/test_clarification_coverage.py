"""Direct minutes: public Talk fixtures, four logins, simulated committee and provider."""
import copy
import unittest

import test_clarification_api as replay
from spark_web import review_basis

CORVEN = (
    "Please share the Fiber tool, both templates and instructions.",
    "Please fix the node switch and show a full demo.",
    "Please document the extra costs and share receipts.",
)
SEEDSONG = (
    "Please demonstrate JoyID minting and playback.",
    "Please summarize the listening tests. We can help circulate the invitation.",
    "Please submit the final report.",
)


def numbered(*lines):
    return "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))


class ClarificationCoverage(unittest.TestCase):
    def setUp(self):
        self.replay = replay.MinutesReplyReplay()
        self.addCleanup(self.replay.doCleanups)
        self.replay.setUp()
        self.rows = self.replay.app.meeting["resolutions"]
        self.generate = self.replay.generate

    def test_fullwidth_omission_is_not_a_new_draft_and_all_reviewers_see_the_source(self):
        self.rows[0]["note"] = self.rows[0]["note"].replace(".", "．")
        original = copy.deepcopy(self.rows)
        self.assertIn("3 项", self.generate(0, numbered(*CORVEN[:2]), 400)["error"])
        self.assertFalse(self.replay.app.store.review_drafts())
        result = self.generate(0, numbered(*CORVEN).replace("1. ", "（１）").replace("2. ", "２．"))
        for member in self.replay.members[1:]:
            saved = self.replay.f.call(member, f"/api/drafts/item?id={result['draft_id']}&proposal=0")
            self.assertEqual(saved["draft_content"], result["content"])
            self.assertIn("3．", saved["basis"]["paragraph_evidence"]["sources"]["N4"]["text"])
        self.assertEqual(self.rows, original)

    def test_separate_follow_up_is_required_once_and_cited_as_follow_up(self):
        self.rows[0].update(follow_up="请附上测试日志。\n内部备注：PRIVATE_SAMPLE",
                            checklist="复测时发现一处显示异常。")
        self.assertIn("后续要求", self.generate(0, numbered(*CORVEN), 400)["error"])
        self.assertFalse(self.replay.app.store.review_drafts())
        result = self.generate(0, numbered(*CORVEN, "Please attach the test logs."))
        self.assertEqual(result["prompt"].count("请附上测试日志"), 1)
        for member in self.replay.members[1:]:
            saved = self.replay.f.call(member, f"/api/drafts/item?id={result['draft_id']}&proposal=0")
            evidence = saved["basis"]["paragraph_evidence"]
            self.assertEqual(evidence["paragraphs"][-1]["source_ids"], ["T1"])
            self.assertIn("后续要求", evidence["sources"]["T1"]["label"])
            self.assertNotIn("PRIVATE_SAMPLE", str(evidence))
            items = saved["basis"]["draft_context"]["reply_brief"]["items"]
            kinds = {i["source"]: i["kind"] for i in items}
            self.assertEqual((kinds["T1"], kinds["V1"]), ("requirement", "observation"))

    def test_duplicated_and_optional_items_never_become_extra_obligations(self):
        self.rows[1]["follow_up"] = ("正式提交报告。\n\n委员会也可以协助转发。\n\n"
                                      "建议公开代码。\n\n委员会将复测。\n\n是否需要补日志待确认。")
        result = self.generate(1, numbered(*SEEDSONG))
        self.assertEqual(result["prompt"].count("正式提交报告。"), 1)
        self.assertNotIn("建议公开代码", result["prompt"])
        brief = result["draft_context"]["reply_brief"]
        self.assertEqual([i["kind"] for i in brief["items"] if i["source"].startswith("T")],
                         ["minute", "assistance", "suggestion", "arrangement", "unclear"])
        self.assertTrue(any("T5" in w for w in brief["warnings"]))

    def test_equal_length_does_not_establish_coverage(self):
        for lines in (CORVEN[::-1], (*CORVEN[:2], "Please also demonstrate the node switch."),
                      (*CORVEN[:2], CORVEN[1].upper().rstrip("."))):
            with self.subTest(lines=lines):
                self.assertIn("项", self.generate(0, numbered(*lines), 400)["error"])
        self.assertFalse(self.replay.app.store.review_drafts())

    def test_separate_public_follow_ups_keep_their_own_evidence(self):
        self.rows[1]["follow_up"] = "请补充测试日志。\n请附上截图。"
        incomplete = numbered(*SEEDSONG, "Please attach the logs.")
        self.assertIn("5 项", self.generate(1, incomplete, 400)["error"])
        result = self.generate(1, incomplete + "\n5. Please share a screenshot.")
        self.assertEqual(result["draft_context"]["minute_items"][-2:], ["T1", "T2"])

    def test_free_prose_flags_a_missing_follow_up_without_requiring_numbered_layout(self):
        self.rows[0].update(note="请说明节点状态。", follow_up="请附上测试日志。")
        result = self.generate(0, "Could you explain what happened after switching nodes?")
        brief = result["draft_context"]["reply_brief"]
        self.assertTrue(any("T1" in w for w in brief["warnings"]))

    def test_free_translation_preserves_review_warning_and_does_not_trigger_retry(self):
        result = self.generate(0, numbered(*CORVEN[:2], "Please justify the requested sum with documentation."))
        self.assertTrue(any("第 3 项" in w for w in result["draft_context"]["reply_brief"]["warnings"]))

    def test_decimals_do_not_start_an_item_and_long_lists_keep_source_ids(self):
        lines = ["1．50 CKB"] + [f"（{i}）记录编号 {i}" for i in range(1, 18)]
        plan = dict(is_pre_review=False, draft_basis=dict(resolution=dict(note="\n".join(lines)),
                                                          draft_context=dict(clarification_body=True)))
        sources = review_basis.generation_sources(plan)
        self.assertEqual([v["text"] for k, v in sources.items() if k.startswith("N")], lines)


if __name__ == "__main__":
    unittest.main()
