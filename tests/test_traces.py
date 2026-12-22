"""Synthetic transcript events only. All test inputs and notebook state stay in memory."""

from collections import Counter
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scitrace
import scitrace_detect as detect
import scitrace_store as store
import scitrace_traces as traces

NOW = "2026-01-10T12:04:01Z"


def event(tag, **data):
    return dict(type="event_msg", timestamp=NOW, payload=dict(type=tag, **data))


def item(tag, **data):
    return event("item_completed", item=dict(type=tag, **data))


def speech(text, role="UserMessage", **extra):
    return item(role, content=[dict(type="Text", text=text)], **extra)


def response(role, text):
    return dict(
        type="response_item",
        timestamp=NOW,
        payload=dict(
            type="message",
            role=role,
            content=[dict(type="input_text" if role == "user" else "output_text", text=text)],
        ),
    )


def turns():
    return [
        dict(type="session_meta", payload=dict(cwd="/home/sample/TestProject")),
        speech("对齐样本"),
        speech("按行相减", "AgentMessage", phase="final_answer"),
        speech("不对，请先按 ID 对齐。", id="turnB"),
        speech("我先看看", "AgentMessage", phase="commentary"),
        speech("按 ID 配对。复算通过。", "AgentMessage", phase="final_answer"),
    ]


def antigravity(kind, step, text="", **extra):
    return dict(type=kind, step_index=step, status="DONE", created_at=NOW, content=text, **extra)


def cards(rows, source="Codex", workspace=""):
    result, count = traces.extract(source, "fixture", rows, workspace)
    return list(result.values())


class ReaderTests(unittest.TestCase):
    def test_item_stream_and_duplicate_mirrors(self):
        rows = turns() + [
            event("user_message", message="不对，重复流"),
            response("user", "不对，重复流"),
        ]
        (c,) = cards(rows)
        self.assertEqual(c["kind"], "人工纠正")
        n = c["note"]
        self.assertEqual(n["project"], "TestProject")
        self.assertEqual(n["before"], "按行相减")
        self.assertEqual(n["after"], "按 ID 配对。复算通过。")
        self.assertEqual(n["reason"], "不对，请先按 ID 对齐。")
        self.assertEqual(n["category"], "数据处理")
        self.assertIn("复算通过", n["evidence"])
        self.assertEqual(c["id"], cards(rows[:4])[0]["id"])
        self.assertNotEqual(c["id"], next(iter(traces.extract("Codex", "other", rows)[0])))

    def test_legacy_and_message_versions(self):
        (c,) = cards(
            [
                event("user_message", message="calculate"),
                event("agent_message", message="bad"),
                event("user_message", message="That's wrong."),
                event("task_complete", last_agent_message="fixed"),
            ]
        )
        self.assertEqual(c["note"]["after"], "fixed")
        (c,) = cards(
            [
                response("user", "<environment_context>不对"),
                response("user", "query"),
                response("assistant", "a"),
                response("developer", "ignore"),
                response("user", "算错了"),
                response("assistant", "b"),
            ]
        )
        self.assertEqual(c["note"]["task"], "query")

    def test_hidden_and_tool_contents_never_in_notes(self):
        rows = turns()
        rows.insert(2, item("Reasoning", raw_content="DO_NOT_COLLECT"))
        rows.insert(
            3,
            item(
                "CommandExecution",
                command=["cat", "DO_NOT_COLLECT"],
                aggregated_output="DO_NOT_COLLECT",
                exit_code=0,
            ),
        )
        rows.insert(
            4, dict(type="response_item", payload=dict(type="reasoning", text="DO_NOT_COLLECT"))
        )
        data = store.pack(cards(rows))
        self.assertNotIn("DO_NOT_COLLECT", data)
        self.assertNotIn("我先看看", data)

    def test_antigravity_wrap_and_path_fallback(self):
        rows = [
            antigravity(
                "USER_INPUT", 0, "<USER_REQUEST>原任务</USER_REQUEST><ADDITIONAL_METADATA>private"
            ),
            antigravity(
                "PLANNER_RESPONSE",
                1,
                "private",
                tool_calls=[
                    dict(name="view", args=dict(Path=json.dumps("/home/u/Project/Example/a.py")))
                ],
            ),
            antigravity("PLANNER_RESPONSE", 2, "先按行筛选"),
            antigravity("USER_INPUT", 3, "<USER_REQUEST>不对，应该先合并</USER_REQUEST>private"),
            antigravity("SYSTEM_MESSAGE", 4, "private"),
            antigravity("CHECKPOINT", 5, "private"),
            antigravity("PLANNER_RESPONSE", 6, "按键合并，再筛选"),
        ]
        (c,) = cards(rows, "Antigravity")
        self.assertNotIn("private", store.pack(c))
        self.assertEqual(c["note"]["project"], "Example")
        self.assertEqual(c["note"]["task"], "原任务")
        self.assertEqual(c["note"]["reason"], "不对，应该先合并")
        (c,) = cards(rows, "Antigravity CLI", "Preferred")
        self.assertEqual(c["note"]["project"], "Preferred")
        self.assertEqual(c["note"]["source"], "Antigravity CLI")

    def test_no_cross_turn_or_cross_session_pairing(self):
        self.assertFalse(cards(turns()[:3]))
        self.assertFalse(cards(turns()[3:]))
        self.assertFalse(cards(turns()[:3] + [speech("换个问题")] + turns()[3:]))
        self.assertFalse(cards(turns()[:3] + [speech("谢谢。")]))

    def test_no_false_positives_from_questions_and_hypotheticals(self):
        for question in (
            "这个功能能不能直接读取？",
            "不能直接读取吗？",
            "请检查是否有数据泄漏。",
            "这个结果对不对？",
            "例如算错了会怎样？",
            "如果代码报错就停。",
            "避免数据泄漏。",
        ):
            self.assertIsNone(detect.human_signal(question), question)

    def test_missing_reply_and_ai_correction(self):
        n = cards(turns()[:4])[0]["note"]
        self.assertEqual(n["after"], "")
        self.assertEqual(n["evidence"], "")
        (c,) = cards(
            turns()[:3] + [speech("再验证一次"), speech("我之前算错了，已经重算。", "AgentMessage")]
        )
        self.assertEqual(c["kind"], "AI 自纠")
        self.assertEqual(c["note"]["before"], "按行相减")

    def test_matching_retry_only(self):
        def cmd(name, code):
            return item("CommandExecution", command=["pytest", name], exit_code=code)

        start = [speech("运行测试"), cmd("private.py", 1)]
        end = [speech("修正断言", "AgentMessage")]
        self.assertFalse(cards(start + [cmd("other.py", 0)] + end))
        self.assertFalse(cards(start + [speech("新一轮"), cmd("private.py", 0)] + end))
        (c,) = cards(start + [cmd("private.py", 0)] + end)
        self.assertEqual(c["kind"], "执行修复")
        self.assertIn("变为 0", c["note"]["evidence"])
        self.assertNotIn("private.py", store.pack(c))

    def test_antigravity_execution(self):
        call = dict(name="run_command", args=dict(CommandLine=json.dumps("python -m unittest")))
        rows = [antigravity("USER_INPUT", 0, "运行测试")]
        for pos, code in [(1, 1), (3, 0)]:
            rows += [
                antigravity("PLANNER_RESPONSE", pos, tool_calls=[call]),
                antigravity("GENERIC", pos + 1, "Command exited with code " + str(code)),
            ]
        rows.append(antigravity("PLANNER_RESPONSE", 5, "修复完毕"))
        self.assertEqual(cards(rows, "Antigravity")[0]["kind"], "执行修复")

    def test_masks_and_limits(self):
        # Construct synthetic values at runtime, never use real secrets as fixtures.
        values = [
            "/Users/sample/Work/example",
            "a@example.invalid",
            "192.0.2.7",
            "https://example.invalid/",
            "sk-" + "a" * 30,
            "token=sample-private",
            "Bearer " + "x" * 32,
        ]
        for v in values:
            self.assertEqual(detect.clean(v), detect.MASK)
        (c,) = cards(
            turns()[:3]
            + [
                speech("错了。" + " ".join(values) + "X" * 9000),
                speech("Y " * 9000, "AgentMessage"),
            ]
        )
        for v in values:
            self.assertNotIn(v, store.pack(c))
        self.assertLessEqual(len(c["note"]["after"]), 2000)
        self.assertLessEqual(len(c["note"]["reason"]), 650)

    def test_bad_lines_do_not_hide_later_records(self):
        stats = Counter()
        data = io.BytesIO(b"{bad}\n" + b" " * 100 + b'\nnull\n{}\n{"partial":')
        with patch.object(traces, "MAX_LINE", 32):
            self.assertEqual(list(traces.records(data, stats)), [{}])
        self.assertEqual(stats["skipped"], 4)

    def test_scan_reuses_unchanged_files_and_refreshes_changed_ones(self):
        home = Path("/virtual")
        path = home / ".codex" / "sessions" / "2026" / "01" / "10" / "rollout-test.jsonl"
        changes = Mock(st_size=1, st_mtime_ns=2, st_ino=3)
        box = traces.Inbox(home)
        with (
            patch.object(traces, "workspaces", return_value={}),
            patch.object(traces, "discover", return_value=[("Codex", "file", path)]) as discover,
            patch.object(traces, "safe_file", return_value=True),
            patch.object(Path, "stat", return_value=changes),
            patch.object(
                Path,
                "open",
                side_effect=lambda mode: io.BytesIO(
                    b"\n".join(json.dumps(r).encode() for r in turns())
                ),
            ) as read,
        ):
            first = box.scan()
            key = first["cards"][0]["id"]
            self.assertTrue(box.available(key))
            box.dismiss(key, True)
            self.assertEqual(box.scan()["dismissed"], [key])
            self.assertFalse(box.available(key))
            self.assertEqual(read.call_count, 1)
            changes.st_mtime_ns = 3
            self.assertEqual(box.scan()["cards"], first["cards"])
            self.assertEqual(read.call_count, 2)
            discover.return_value = []
            self.assertEqual(box.scan()["cards"], [])
            self.assertFalse(box.cache)


class DemoTests(unittest.TestCase):
    def demo(self):
        api = scitrace.Backend(None, demo=True)
        self.addCleanup(api.memory.close)
        return api

    def test_demo_never_reads_personal_sources_or_starts_ssh(self):
        with patch("scitrace.Inbox") as personal, patch("subprocess.run") as ssh:
            api = self.demo()
            setup = api.call(dict(op="setup"))["data"]
            self.assertTrue(setup["demo"])
            self.assertFalse(setup["traces"])
            self.assertEqual(setup["storage"], "memory")
            scan = api.call(dict(op="scan"))["data"]
            self.assertEqual(scan["stats"]["turns"], 4)
            a, b = scan["cards"]
            self.assertEqual(
                (a["note"]["source"], a["kind"], a["example"]), ("Codex", "人工纠正", "pair")
            )
            self.assertEqual(
                (b["note"]["source"], b["kind"], b["example"]), ("Antigravity", "AI 自纠", "split")
            )
            for c in (a, b):
                req = dict(op="accept", request_id=c["id"], note=c["note"])
                self.assertIn("error", api.call(req))
                api.call(dict(op="dismiss", id=c["id"], hide=True))
                self.assertIn("error", api.call(dict(req, approved=True)))
                api.call(dict(op="dismiss", id=c["id"], hide=False))
                saved = api.call(dict(req, approved=True))["data"]
                self.assertEqual(saved["status"], "confirmed")
            self.assertEqual(len(api.call(dict(op="list"))["data"]["cards"]), 2)
            self.assertFalse(self.demo().call(dict(op="list"))["data"]["cards"])
            personal.assert_not_called()
            ssh.assert_not_called()

    def test_demo_rejects_real_sources(self):
        with self.assertRaises(ValueError):
            scitrace.Backend("example-host", demo=True)
        with self.assertRaises(ValueError):
            scitrace.Backend(None, traces=True, demo=True)

    def test_demo_flag_cannot_mix_modes(self):
        for flags in (["--ssh", "example-host"], ["--traces"], ["--memory"]):
            with (
                patch.object(sys, "argv", ["scitrace.py", "--demo"] + flags),
                patch("sys.stderr", io.StringIO()),
                patch("scitrace.make_server") as server,
                self.assertRaises(SystemExit) as exc,
            ):
                scitrace.main()
            self.assertEqual(exc.exception.code, 2)
            server.assert_not_called()


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.card = cards(turns())[0]
        self.key = self.card["id"]
        self.api = scitrace.Backend("example-host", True)
        self.api.inbox.cards = {self.key: self.card}
        self.req = dict(op="accept", request_id=self.key, note=self.card["note"], approved=True)

    def test_unapproved_and_local_actions_never_start_ssh(self):
        with patch.object(self.api.inbox, "scan", return_value={}), patch("subprocess.run") as ssh:
            self.api.call({"op": "scan"})
            self.api.call({"op": "diff", "before": "x", "after": "y"})
            for extra in [
                dict(approved=False),
                dict(approved=1),
                dict(request_id="x" * 32),
                dict(note=dict(self.req["note"], evidence="")),
                dict(note=dict(self.req["note"], after="")),
                dict(note=dict(self.req["note"], reason="")),
                dict(op="other"),
            ]:
                self.assertIn("error", self.api.call(dict(self.req, **extra)))
            self.api.call(dict(op="dismiss", id=self.key, hide=True))
            self.assertIn("error", self.api.call(self.req))
            ssh.assert_not_called()

    def test_wire_has_only_reviewed_fields(self):
        req = dict(self.req, private="no", note=dict(self.req["note"], before="摘录", raw="no"))
        with patch("subprocess.run", return_value=Mock(stdout=b'{"data":{}}')) as ssh:
            self.api.call(req)
        data = json.loads(ssh.call_args.kwargs["input"])
        self.assertEqual(set(data), {"op", "note", "request_id", "approved"})
        self.assertEqual(set(data["note"]), set(store.LIMITS))
        self.assertEqual(data["note"]["before"], "摘录")
        self.assertNotIn("按行相减", store.pack(data))

    def test_approval_atomic_retry_and_trash(self):
        db = store.open_db()
        self.addCleanup(db.close)
        self.assertIn("error", store.perform(db, dict(self.req, approved=False)))
        self.assertFalse(store.perform(db, dict(op="list"))["data"]["cards"])
        result = store.perform(db, self.req)
        saved = result["data"]
        self.assertEqual(saved["status"], "confirmed")
        self.assertEqual(saved["rev"], 1)
        self.assertEqual(result, store.perform(db, self.req))
        self.assertIn(
            "error", store.perform(db, dict(self.req, note=dict(self.req["note"], title="另一份")))
        )
        store.perform(db, dict(op="trash", id=self.key, rev=1))
        self.assertIn("error", store.perform(db, self.req))
        self.assertEqual(len(store.perform(db, dict(op="list"))["data"]["cards"]), 1)

    def test_disabled_or_disconnected(self):
        with patch("subprocess.run") as ssh:
            off = scitrace.Backend("example-host")
            self.assertIn("error", off.call(dict(op="scan")))
            self.assertIn("error", off.call(self.req))
            ssh.assert_not_called()
            ssh.side_effect = subprocess.TimeoutExpired("ssh", 1)
            with self.assertRaises(subprocess.TimeoutExpired):
                self.api.call(self.req)
            self.assertTrue(self.api.inbox.available(self.key))
            self.assertIsNone(self.api.memory)


if __name__ == "__main__":
    unittest.main()
