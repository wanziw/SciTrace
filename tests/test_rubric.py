"""Offline proposals and independent review of note and sample rubrics."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scitrace
import scitrace_quality as quality
import scitrace_store as store
from scitrace_demo import DemoInbox
from test_production import pair, split, CHECKS


class RubricTests(unittest.TestCase):
    def setUp(self):
        self.client = scitrace.Backend(None)
        self.addCleanup(self.client.memory.close)
        self.note = dict(
            category="统计方法",
            title="note only",
            before="x = a.sum(axis=0)",
            after="x = a.sum(axis=1)",
            evidence="手算各行和",
            reason="行与列互换",
        )
        self.card = self.ok("create", note=self.note)
        self.card = self.ok("confirm")
        self.items = self.propose(self.note)["items"]

    def send(self, op, **kw):
        if op != "create":
            kw.setdefault("id", self.card["id"])
            kw.setdefault("rev", self.card["rev"])
        if op in quality.RUBRIC_OPS:
            kw.setdefault("scope", "note")
        return self.client.call(dict(op=op, **kw))

    def ok(self, op, **kw):
        result = self.send(op, **kw)
        self.assertIn("data", result)
        if op in quality.RUBRIC_OPS + quality.SAMPLE_OPS:
            self.card = result["data"]
        return result["data"]

    def fail(self, op, **kw):
        self.assertIn("error", self.send(op, **kw))

    def propose(self, source, scope="note"):
        return self.ok("rubric_generate", source=source, scope=scope)

    def approve(self, scope="note"):
        self.ok("rubric_submit", items=self.items, scope=scope)
        self.ok("rubric_pass", checks=[True] * len(self.items), approved=True, scope=scope)

    def test_local_diff_changes_with_code_and_never_executes(self):
        original = self.propose(self.note)
        self.assertIn("axis 从 0 改为 1", original["focus"])
        self.assertNotEqual(
            self.propose(dict(self.note, after="x = a.sum(axis=2)"))["items"], self.items
        )
        self.assertNotIn("note only", store.pack(original))
        self.assertEqual(self.ok("get")["rubrics"], {})
        with patch("os.system", side_effect=AssertionError):
            self.propose(dict(self.note, after="import os\nos.system('false')"))
        self.fail(
            "rubric_generate", source=dict(self.note, after=self.note["before"]), scope="note"
        )

    def test_long_text_and_multiple_parameter_changes(self):
        prefix = "这是相同的说明，" * 90
        changed = self.propose(
            dict(self.note, before=prefix + "按行求和", after=prefix + "按列求和")
        )
        self.assertIn("按行求和", changed["focus"])
        self.assertIn("按列求和", changed["focus"])
        multi = self.propose(
            dict(self.note, before="x = a.std(axis=0, ddof=0)", after="x = a.std(axis=1, ddof=1)")
        )
        self.assertIn("ddof 从 0 改为 1", multi["focus"])
        self.assertIn("2 行 3 列", multi["items"][0]["check"])

    def test_changed_order_and_feature_selection(self):
        a, b = "sc.pp.highly_variable_genes(data)", "train, test = train_test_split(data)"
        r = self.propose(dict(self.note, before=a + "\n" + b, after=b + "\n" + a))
        self.assertIn("顺序", r["focus"])
        self.assertIn("训练集上拟合", r["items"][0]["criterion"])
        self.assertIn("有序特征", r["items"][1]["criterion"])
        self.assertEqual(r["items"][2]["basis"], "新增要求")

    def test_demo_and_unverified_evidence(self):
        for c in DemoInbox().scan()["cards"]:
            r = self.propose(c["note"])
            self.assertIn(r["kind"], ("样本错配", "分组泄漏"))
            self.assertIn("独立复算后判定", store.pack(r))
            self.assertNotIn("AI 回复摘录", store.pack(r))

    def test_pair_split_and_manual_proposals(self):
        for data, expected in [(pair(), "2 个上升"), (split(), "5 条观测")]:
            r = self.propose(data, "sample")
            self.assertIn(expected, r["items"][1]["check"])
            self.assertEqual([i["points"] for i in r["items"]], [0, 80, 20])
            self.assertTrue(all(i["counter"] and i["alternative"] for i in r["items"]))
        for kind in quality.SAMPLE_OPTIONS["error_type"]:
            data = pair(
                error_type=kind,
                method="人工复算",
                test="手工核对",
                observed="旧值",
                expected="新值",
            )
            r = self.propose(data, "sample")
            self.assertIn("新值", store.pack(r))
        self.fail("rubric_generate", scope="sample", source=pair(right="X=3"))

    def test_invalid_scores_duplicate_and_empty_fields(self):
        first, last = self.items
        for items in [
            [],
            [first] * 13,
            [first, first],
            [dict(first, points=True), last],
            [dict(first, points=79), last],
            [dict(first, level="规范项"), last],
            [dict(first, level="否决项"), last],
            [dict(first, alternative="TODO"), last],
            [dict(first, counter=first["criterion"]), last],
            [dict(first, check=""), last],
            [dict(first, basis="演示"), last],
        ]:
            self.fail("rubric_submit", items=items)
        self.ok("rubric_save", items=[dict(first, check="")])
        self.assertEqual(self.card["rubrics"]["note"]["stage"], "draft")
        self.fail("rubric_pass", checks=[True], approved=True)

    def test_lock_return_approve_and_reopen(self):
        self.ok("rubric_submit", items=self.items)
        stale = self.card["rev"]
        self.fail("rubric_save", items=self.items)
        self.fail("rubric_return", reason=" ")
        self.ok("rubric_return", reason="请补充反例")
        self.assertEqual(self.card["rubrics"]["note"]["events"][0]["reason"], "请补充反例")
        edited = [dict(self.items[0], counter="把一行的和当成一列的和"), self.items[1]]
        self.ok("rubric_submit", items=edited)
        for checks in ([True], [True, 1], [True, False], [True, True, True]):
            self.fail("rubric_pass", approved=True, checks=checks)
        self.fail("rubric_pass", checks=[True, True])
        self.fail("rubric_pass", approved=True, checks=[True, True], rev=stale)
        self.ok("rubric_pass", approved=True, checks=[True, True], items=self.items)
        self.assertEqual(self.card["rubrics"]["note"]["items"], edited)
        self.fail("rubric_submit", items=self.items)
        self.ok("rubric_reopen")
        self.assertEqual(self.card["rubrics"]["note"]["stage"], "draft")

    def test_two_approvals_and_cascades(self):
        self.approve()
        self.fail("rubric_submit", items=self.items, scope="sample")
        self.ok("sample_submit", sample=pair())
        self.fail("rubric_save", items=self.items, scope="sample")
        self.ok("sample_pass", checks=CHECKS)
        self.items = self.propose(pair(), "sample")["items"]
        self.approve("sample")
        row = self.client.call(dict(op="list"))["data"]["cards"][0]
        self.assertEqual((row["note_rubric"], row["sample_rubric"]), ("passed", "passed"))
        self.assertNotIn("rubrics", row)
        self.card = self.ok("star")
        self.assertEqual(self.card["rubrics"]["sample"]["stage"], "passed")
        self.ok("sample_reopen")
        self.assertEqual(self.card["rubrics"]["note"]["stage"], "passed")
        self.assertEqual(self.card["rubrics"]["sample"]["stage"], "stale")
        self.fail("rubric_submit", scope="sample", items=self.items)
        self.ok("sample_submit", sample=pair())
        self.ok("sample_pass", checks=CHECKS)
        self.fail("rubric_pass", scope="sample", approved=True, checks=[True] * 3)
        self.approve("sample")
        self.card = self.ok("update", note=dict(self.note, reason="已改动"))
        self.assertEqual([r["stage"] for r in self.card["rubrics"].values()], ["stale"] * 2)
        self.fail("rubric_save", items=self.items)
        self.card = self.ok("confirm")
        self.card = self.ok("trash")
        self.fail("rubric_submit", items=self.items)
        self.ok("purge")
        for table in ("rubrics", "rubric_events"):
            self.assertFalse(self.client.memory.execute("SELECT * FROM " + table).fetchall())

    def test_privacy_and_local_proposal(self):
        remote = scitrace.Backend("example-host")
        req = dict(id=self.card["id"], rev=self.card["rev"], scope="note")
        with patch("subprocess.run", return_value=Mock(stdout=b'{"data":{}}')) as ssh:
            self.assertIn("data", remote.call(dict(req, op="rubric_generate", source=self.note)))
            for bad in ("api_key=example", "/home/secret/file", "〔已隐藏〕", "x" * 1001):
                items = [dict(self.items[0], alternative=bad)]
                self.assertIn("error", remote.call(dict(req, op="rubric_save", items=items)))
                self.assertIn("error", remote.call(dict(req, op="rubric_return", reason=bad)))
            ssh.assert_not_called()
            remote.call(
                dict(
                    req,
                    op="rubric_save",
                    items=[dict(i, secret="hidden") for i in self.items],
                    source=self.note,
                )
            )
            self.assertEqual(
                json.loads(ssh.call_args.kwargs["input"]),
                dict(req, op="rubric_save", items=self.items),
            )
