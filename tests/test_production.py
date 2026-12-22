"""Exercise private sample production on synthetic notes, in memory only."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scitrace
import scitrace_quality as quality
import scitrace_store as store


def pair(**changes):
    data = dict(
        domain="生物信息学",
        error_type="样本错配",
        origin="合成案例",
        task="配对后有多少对象上升？",
        wrong="按行相减",
        fixed="按唯一 ID 配对",
        cause="行序变化导致对象错配",
        method="配对检查",
        left="A=2 B=6 C=10",
        right="C=13 A=3 B=5",
    )
    data.update(changes)
    return data


def split(**changes):
    data = pair(
        error_type="分组泄漏",
        task="评估对新供体的泛化",
        wrong="按行划分",
        fixed="按供体划分",
        cause="重复观测导致供体交叉",
        method="分组泄漏检查",
        left="A B B",
        right="B C",
        new_left="A B B B",
        new_right="C",
    )
    data.update(changes)
    return data


CHECKS = dict.fromkeys(quality.ATTESTATIONS, True)


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.api = scitrace.Backend(None)
        self.addCleanup(self.api.memory.close)
        self.note = dict(
            title="private",
            project="hidden",
            category="数据处理",
            before="by row",
            after="by id",
            reason="unmatched",
            evidence="manual result",
        )
        self.source = self.ok("create", note=self.note)
        self.card = self.ok("confirm", self.source)

    def send(self, op, card=None, **args):
        if card:
            args.update(id=card["id"], rev=card["rev"])
        return self.api.call(dict(op=op, **args))

    def ok(self, *args, **kwargs):
        out = self.send(*args, **kwargs)
        self.assertIn("data", out)
        return out["data"]

    def fail(self, *args, **kwargs):
        out = self.send(*args, **kwargs)
        self.assertIn("error", out)

    def test_only_confirmed_and_current_sources(self):
        pending = self.ok("create", note=self.note)
        self.fail("sample_submit", pending, sample=pair())
        self.fail("sample_save", self.source, sample=pair())
        a = self.ok("sample_save", self.card, sample=dict(task="待填写"))
        self.assertEqual(a["sample"]["stage"], "draft")
        self.fail("sample_submit", a, sample=a["sample"]["content"])
        self.fail("sample_pass", a, checks=CHECKS)
        self.fail("sample_save", self.card, sample=pair())
        self.assertEqual(len(self.ok("get", a)["sample"]["events"]), 1)

    def test_independent_sample_and_locked_review(self):
        a = self.ok(
            "sample_submit", self.card, sample=pair(private="hidden", approved=True, score=0)
        )
        self.assertEqual(a["sample"]["quality"]["score"], 100)
        self.assertNotIn("hidden", store.pack(a["sample"]))
        self.assertNotIn("approved", a["sample"]["content"])
        self.assertEqual(a["before"], self.note["before"])
        self.fail("sample_save", a, sample=split())
        self.fail("sample_return", a, reason="  ")
        self.fail("sample_pass", a, checks=dict(CHECKS, privacy=1))
        b = self.ok("sample_return", a, reason="核对样本标识")
        self.assertEqual(b["sample"]["events"][0]["reason"], "核对样本标识")
        c = self.ok("sample_submit", b, sample=pair())
        d = self.ok("sample_pass", c, checks=CHECKS, sample=split())
        self.assertEqual(d["sample"]["stage"], "passed")
        self.assertEqual(d["sample"]["content"], pair())
        self.fail("sample_submit", d, sample=split())
        self.assertEqual(self.ok("sample_reopen", d)["sample"]["stage"], "draft")

    def test_source_version_invalidates_approval(self):
        a = self.ok("sample_submit", self.card, sample=pair())
        b = self.ok("sample_pass", a, checks=CHECKS)
        star = self.ok("star", b)
        self.assertEqual(star["sample"]["stage"], "passed")
        changed = self.ok("update", star, note=dict(self.note, reason="revised"))
        self.assertEqual(changed["sample"]["stage"], "stale")
        self.fail("sample_submit", changed, sample=pair())
        again = self.ok("confirm", changed)
        self.assertEqual(again["sample"]["stage"], "stale")
        submitted = self.ok("sample_submit", again, sample=pair())
        self.assertEqual(self.ok("reopen", submitted)["sample"]["stage"], "stale")

    def test_trash_restore_purge_keep_foreign_keys_consistent(self):
        a = self.ok("sample_submit", self.card, sample=pair())
        t = self.ok("trash", a)
        self.fail("sample_pass", t, checks=CHECKS)
        b = self.ok("restore", t)
        self.assertEqual(b["sample"]["stage"], "stale")
        self.ok("purge", self.ok("trash", b))
        for table in ("samples", "sample_events"):
            self.assertFalse(self.api.memory.execute("SELECT * FROM " + table).fetchall())

    def test_task_dedup_and_search(self):
        a = self.ok("sample_submit", self.card, sample=pair())
        other = self.ok("confirm", self.ok("create", note=self.note))
        self.fail("sample_submit", other, sample=pair(task=" 配对后 有多少对象上升? "))
        entries = self.ok("list", q="样本错配")["cards"]
        self.assertEqual([c["id"] for c in entries if c["hit"]], [a["id"]])
        self.assertNotIn("content", entries[0])
        self.ok("sample_submit", other, sample=split())

    def test_pair_counterexample(self):
        self.assertIn("2 个上升", self.ok("sample_check", sample=pair())["evidence"])
        for right in (
            "A=3 B=5 C=13",
            "A=1 A=1 C=1",
            "A=2 Z=9 C=4",
            "A=NaN B=1 C=2",
            "A=1e999 B=1 C=2",
        ):
            self.fail("sample_submit", self.card, sample=pair(right=right))

    def test_group_split_preserves_observations(self):
        self.assertIn("5 条观测", self.ok("sample_check", sample=split())["evidence"])
        for changes in (
            dict(new_left="A B"),
            dict(new_left="A B B", new_right="B C"),
            dict(new_right=""),
            dict(right="C"),
            dict(error_type="样本错配"),
        ):
            self.fail("sample_submit", self.card, sample=split(**changes))

    def test_manual_evidence_is_distinct_from_computation(self):
        data = pair(method="人工复算", test="按唯一 ID 检查上升数", observed="1", expected="2")
        for changes in (
            dict(observed="2"),
            dict(test="TODO"),
            dict(cause=""),
            dict(wrong="x = a", fixed="y = a # same"),
            dict(fixed="按行相减"),
        ):
            self.fail("sample_submit", self.card, sample=dict(data, **changes))
        s = self.ok("sample_submit", self.card, sample=data)["sample"]
        self.assertNotIn("left", s["content"])
        self.assertIn("未自动验证", s["quality"]["evidence"])

    def test_preview_and_sensitive_data_never_reach_ssh(self):
        remote = scitrace.Backend("example-host")
        req = dict(
            op="sample_submit",
            id=self.card["id"],
            rev=self.card["rev"],
            sample=pair(),
            extra="hidden",
        )
        with patch("subprocess.run", return_value=Mock(stdout=b'{"data":{}}')) as ssh:
            self.assertIn("data", remote.call(dict(req, op="sample_check")))
            for bad in (
                "/home/sample/private",
                "api_key=example",
                "a@example.invalid",
                "〔已隐藏〕",
                "a" * 4001,
            ):
                self.assertIn("error", remote.call(dict(req, sample=pair(task=bad))))
                self.assertIn("error", remote.call(dict(req, op="sample_return", reason=bad)))
            ssh.assert_not_called()
            remote.call(dict(req, sample=pair(secret="hidden")))
            wire = json.loads(ssh.call_args.kwargs["input"])
            self.assertEqual(set(wire), {"op", "sample", "id", "rev"})
            self.assertEqual(wire["sample"], pair())
