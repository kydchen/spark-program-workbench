"""A recorded request may be queried but may never authorize payment."""
import copy
import unittest
from unittest.mock import patch

import test_clarification_api as replay
from spark_web import decision_guard, review_basis


class DeferredFunds(unittest.TestCase):
    row = dict(decision="待补充说明", review_scene="milestone", funding_action="defer",
               note="请补充费用明细和票据，说明用途。", request_summary="Request for $256 for hosting.")

    def test_inquiry_requires_the_same_public_amount_and_currency(self):
        for text in ("Could you please explain why you need the additional $256 for hosting?",
                     "Could you explain why you need the additional 256.00 USD for hosting?",
                     "请说明为何仍需 256 美元，并附上支出凭据。"):
            with self.subTest(text=text):
                decision_guard.validate_body(text, self.row)
        for wrong in ("$257", "$256M", "€257", "人民币257元", "256 EUR", "$256 K", "256 CKB", "$256 USDT", "$256 and $257", "256 USDT"):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "金额|币种"):
                decision_guard.validate_body(f"Could you please explain why you still need {wrong}?", self.row)
        hidden = dict(self.row, request_summary="内部备注：申请 256 美元。")
        with self.assertRaisesRegex(ValueError, "金额"):
            decision_guard.validate_body("Please explain why you need $256.", hidden)

    def test_a_previous_floor_or_receipt_confirmation_is_not_an_inquiry(self):
        row = dict(self.row, request_floor="48", request_summary="#48 Request for $256.\n#45 Previously $200.")
        decision_guard.validate_body("Please supply a breakdown of the hosting fees you have paid.", row)
        decision_guard.validate_body("Please explain why the $256 is needed.", row)
        for text in ("Please explain why the $200 is needed.",
                     "Could you please confirm receipt of our $256 payment?",
                     "Here are receipts for the $256 we deposited yesterday."):
            with self.subTest(text=text), self.assertRaises(ValueError):
                decision_guard.validate_body(text, row)

    def test_demo_does_not_hide_a_commitment_or_change_milestone_status(self):
        row = dict(self.row, note="请演示 Fiber 测试支付。")
        demo = "Please show how a payment is sent through the Fiber network."
        decision_guard.validate_body(demo, row)
        with self.assertRaises(ValueError):
            decision_guard.validate_body(demo + " We will pay the outstanding balance.", row)
        with self.assertRaises(ValueError):
            decision_guard.validate_body("The milestone has not been approved.",
                                         dict(decision="通过评审", note="补充明细", funding_action="defer"))

    def test_action_is_not_decided_by_the_amount_or_an_adjective(self):
        for text in ("We have approved the additional payment.",
                     "The remaining payment has now been authorized.",
                     "We have approved the requested amount.", "The remaining amount will be paid.",
                     "We’ll approve the remaining payment.", "You’ll receive the funds this Friday.",
                     "本次中期资金申请暂不批准，但尾款已获批。",
                     "本次追加款已获批。", "我们决定向你发放剩余款项。", "我们会向您支付这笔款项。",
                     "The payment is scheduled for next Friday.",
                     "We will release the outstanding hosting balance.",
                     "We have already disbursed the additional grant.",
                     "The committee agreed to pay the final installment.",
                     "We have not approved the payment, but we will send the remaining funds.",
                     "Your report states: “Payment was approved.” We will pay the balance.",
                     "We will release $256 once you explain the costs.",
                     "本次额外的拨款已经获批。", "我们已经支付剩余的款项。"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "待核对"):
                    decision_guard.validate_body(text, self.row)
                plan = dict(draft_context={}, draft_basis={"resolution": self.row})
                with self.assertRaisesRegex(ValueError, "待核对"):
                    review_basis.check_evidence(plan, text, {})

    def test_scoped_denials_and_attributed_speech_are_not_committee_approval(self):
        for text in ("We have not yet approved the additional payment.",
                     "We haven't approved the $256 payment.", "本次尚未批准这笔 256 美元的拨款。",
                     "The additional payment has not been approved.",
                     "No additional payment has been approved.", "We cannot approve the remaining payment at this point.",
                     "本次中期资金申请暂不批准，请补充复核材料。", "暂时不予批准本次拨款。",
                     "本次拨款尚未获批。", "我们暂时无法批准额外付款。",
                     "We have not paid the remaining balance.",
                     "You wrote, “The payment was approved.” Please clarify.",
                     "委员会尚未批准本次拨款。", "申请人表示：“这笔资金已经发放。”"):
            with self.subTest(text=text):
                decision_guard.validate_body(text, self.row)
                plan = dict(draft_context={}, draft_basis={"resolution": self.row})
                review_basis.check_evidence(plan, text, {})
                rows = plan["draft_context"]["evidence_review"]["rows"]
                self.assertTrue(any("资金措辞" in row["label"] and row["status"] == "待人工核对" for row in rows))
        with self.assertRaises(ValueError):
            decision_guard.validate_body('“We have approved the additional payment.”', self.row)


class CorvenReplay(unittest.TestCase):
    def test_wrong_claim_cannot_enter_the_queue_or_replace_a_good_draft(self):
        f = replay.MinutesReplyReplay()
        self.addCleanup(f.doCleanups)
        f.setUp()
        rows = f.app.meeting["resolutions"]
        rows[0]["request_summary"] = "Please release the $256 hosting and infrastructure balance."
        original = copy.deepcopy(rows)
        body = ("1. Please share the Fiber tool, both templates and instructions.\n"
                "2. Please fix the node switch and show a full demo.\n3. ")
        for bad in ("We have approved the additional payment.",
                    "We have approved the payment.",
                    "Could you please explain why you need the additional $257 for hosting?"):
            error = f.generate(0, body + bad, 400)["error"]
            self.assertIn(bad, error)
            self.assertEqual(f.app.store.review_drafts(), [])
        good = "Could you please explain why you need the additional $256 for hosting?"
        result = f.generate(0, body + good)
        for member in f.members[1:]:
            saved = f.f.call(member, f"/api/drafts/item?id={result['draft_id']}&proposal=0")
            self.assertIn(good, saved["draft_content"])
            self.assertEqual(saved["basis"]["resolution"]["funding_action"], "defer")
            self.assertTrue(saved["basis"]["draft_context"]["evidence_review"]["needs_review"])
        draft = result["draft_id"]
        before = f.app.store.review_document(draft)
        payload = dict(f.app.draft_payload(f.app.plan()["items"][0]), target_id=draft,
                       target_revision=before["revision"], writing_mode="compose")
        with patch.object(f.app.tracker, "call_ai_api", return_value=(body + "We have approved the payment.", None)) as model:
            error = f.f.call(f.members[0], "/api/ai/draft", payload, code=400)["error"]
        model.assert_called_once()
        self.assertIn("We have approved the payment.", error)
        self.assertEqual(f.app.store.review_document(draft), before)
        self.assertEqual(rows, original)
        self.assertEqual(len(f.app.store.review_drafts()), 1)
        for entry in f.app.store.query("SELECT details_json FROM audit_events WHERE action='ai_draft_failed'"):
            self.assertNotIn("approved", entry["details_json"])
            self.assertNotIn("$257", entry["details_json"])
