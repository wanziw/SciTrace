"""Model integration tests with synthetic inputs and a loopback-only server."""

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scitrace
import scitrace_model as model
import scitrace_quality as quality
import scitrace_store as store
from test_production import pair, CHECKS

FIELDS = dict(task="求变化", wrong="按行计算", fixed="按标识配对", cause="顺序不同")
ITEM = dict(
    level="核心项",
    points=100,
    basis="方案差异",
    criterion="按标识配对",
    check="打乱次序",
    counter="按行配对",
    alternative="按标识排序",
)
ASSIST = dict(provider="local", model="test:1")


def response(data, finish="stop", **extra):
    msg = dict(content=json.dumps(data), **extra)
    return json.dumps(dict(choices=[dict(message=msg, finish_reason=finish)])).encode()


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.client = scitrace.Backend("test-host")
        self.ssh = patch("subprocess.run", side_effect=AssertionError("unexpected SSH"))
        self.ssh.start()
        self.addCleanup(self.ssh.stop)
        self.ok("model_configure", port=1234, **ASSIST)

    def ok(self, op, **req):
        r = self.client.call(dict(op=op, **req))
        self.assertIn("data", r)
        return r["data"]

    def fail(self, op, **req):
        r = self.client.call(dict(op=op, **req))
        self.assertIn("error", r)
        return r["error"]

    def preview(self, job="refine"):
        return self.ok("model_preview", job=job, fields=FIELDS)

    def test_demo_cannot_call_or_configure(self):
        demo = scitrace.Backend(None, demo=True)
        self.addCleanup(demo.memory.close)
        for op in ("model_configure", "model_mask", "model_preview", "model_run"):
            self.assertIn("error", demo.call(dict(op=op, approved=True, **ASSIST)))
        self.assertEqual(demo.call(dict(op="setup"))["data"]["providers"], {})

    def test_sensitive_input_and_unknown_fields(self):
        with patch.object(model, "complete") as transport:
            for text in ("/home/lab/private", "api_key=example", "a@example.invalid"):
                masked = self.ok("model_mask", fields=dict(FIELDS, task=text))
                self.assertEqual(masked["task"], quality.MASK)
                self.fail("model_preview", job="refine", fields=masked)
                self.fail("model_preview", job="rubric", fields=dict(FIELDS, task=text))
            for extra in (
                dict(project="private"),
                dict(task="字" * 6001),
                dict(fixed=FIELDS["wrong"]),
            ):
                self.fail("model_preview", job="refine", fields=dict(FIELDS, **extra))
            transport.assert_not_called()

    def test_key_and_config_boundaries(self):
        secret = "test-only-value"
        for params in (
            dict(provider="qwen", model="test", key=""),
            dict(provider="unknown", model="test", key=secret),
            dict(**ASSIST, port=88),
            dict(**ASSIST, port=1234, key=secret),
            dict(provider="local", port=1234, model="sk-" + secret),
        ):
            self.fail("model_configure", **params)
        for provider in ("deepseek", "qwen"):
            cfg = self.ok(
                "model_configure",
                provider=provider,
                model="unit",
                key=secret,
                endpoint="http://invalid",
            )
            self.assertTrue(cfg["endpoint"].startswith("https://"))
            self.assertNotIn("invalid", cfg["endpoint"])
            self.assertNotIn(secret, store.pack([cfg, self.preview(), self.ok("setup")]))
        self.ok("model_clear")
        self.fail("model_preview", job="refine", fields=FIELDS)

    def test_bound_payload_one_time_consent(self):
        with patch.object(
            model, "complete", return_value=response(dict(FIELDS, gaps=["待核实"]))
        ) as transport:
            preview = self.preview()
            ticket = preview["ticket"]
            self.fail("model_run", ticket=ticket, approved=1)
            self.fail("model_run", ticket="bad", approved=True)
            transport.assert_not_called()
            out = self.ok("model_run", ticket=ticket, approved=True, fields={"task": "unexpected"})
            self.assertEqual(out, dict(draft=FIELDS, gaps=["待核实"], assist=ASSIST))
            self.assertEqual(json.loads(transport.call_args.args[1]), preview["payload"])
            self.fail("model_run", ticket=ticket, approved=True)
            transport.assert_called_once()

    def test_cancel_and_cloud_request_format(self):
        with patch.object(model, "complete") as transport:
            for provider in ("qwen", "deepseek"):
                self.ok("model_configure", provider=provider, key="fake", model="unit")
                p = self.preview("rubric")
                self.assertEqual(p["payload"]["response_format"], {"type": "json_object"})
                self.assertIn("items", p["payload"]["messages"][0]["content"])
                self.ok("model_cancel", ticket=p["ticket"])
                self.fail("model_run", ticket=p["ticket"], approved=True)
            transport.assert_not_called()

    def test_expiry_and_config_change(self):
        with patch.object(model, "complete") as transport:
            old = self.preview()["ticket"]
            self.ok("model_configure", port=2222, **ASSIST)
            self.fail("model_run", ticket=old, approved=True)
            with patch.object(model.time, "monotonic", return_value=0):
                expired = self.preview()["ticket"]
            with patch.object(model.time, "monotonic", return_value=301):
                self.fail("model_run", ticket=expired, approved=True)
            transport.assert_not_called()

    def test_refuse_invalid_responses(self):
        data = dict(FIELDS, gaps=[])
        for raw in (
            b"invalid",
            b"{}",
            response(data, "length"),
            response(data, tool_calls=[{}]),
            response(dict(data, expected="invented")),
            response(dict(data, approved=True)),
            response(dict(data, wrong=data["fixed"])),
            response(dict(data, gaps=["/home/lab/name"])),
            response(dict(data, task="api_key=example")),
        ):
            with self.assertRaises(ValueError):
                model.parse_output("refine", raw)
        for changed in (
            dict(points=20),
            dict(points=True),
            dict(level="规范项"),
            dict(counter=""),
            dict(approved=True),
        ):
            with self.assertRaises(ValueError):
                model.parse_output("rubric", response(dict(gaps=[], items=[dict(ITEM, **changed)])))

    def test_https_transport_errors_and_no_redirect(self):
        self.ok("model_configure", provider="deepseek", key="unit-secret", model="unit")
        with patch.object(model.http.client, "HTTPSConnection") as make:
            conn = make.return_value
            for code in (301, 401, 429, 500, 200):
                conn.getresponse.return_value = Mock(
                    status=code, read=Mock(return_value=b"x" * (model.LIMIT + 1))
                )
                error = self.fail("model_run", ticket=self.preview()["ticket"], approved=True)
                self.assertNotIn("unit-secret", error)
            conn.request.side_effect = TimeoutError
            self.fail("model_run", ticket=self.preview()["ticket"], approved=True)
            self.assertEqual(make.call_count, 6)
            self.assertEqual(conn.close.call_count, 6)
            self.assertEqual(
                conn.request.call_args.kwargs["headers"]["Authorization"], "Bearer unit-secret"
            )

    def test_compatible_http_service(self):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                calls.append((self.path, self.headers.get("Authorization"), json.loads(body)))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(response(dict(items=[ITEM], gaps=[])))

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                self.ok("model_configure", port=server.server_port, **ASSIST)
                preview = self.preview("rubric")
                result = self.ok("model_run", ticket=preview["ticket"], approved=True)
                self.assertEqual(result["items"], [ITEM])
                self.assertEqual(calls, [("/v1/chat/completions", None, preview["payload"])])
            finally:
                server.shutdown()
                t.join()

    def test_provenance_only_on_explicit_save(self):
        api = scitrace.Backend(None)
        self.addCleanup(api.memory.close)
        note = dict(
            title="test",
            category="统计方法",
            before="old",
            after="new",
            reason="cause",
            evidence="manual",
        )
        key = "f" * 32

        def call(op, rev, **kw):
            result = api.call(dict(op=op, id=key, rev=rev, **kw))
            self.assertIn("data", result)
            return result["data"]

        call("create", 0, note=note, request_id=key)
        call("confirm", 1)
        draft = call("sample_submit", 2, sample=pair(), assist=dict(ASSIST, key="hidden"))
        self.assertEqual(draft["sample"]["assist"], ASSIST)
        self.assertNotIn("hidden", store.pack(draft))
        call("sample_pass", 3, checks=CHECKS)
        r = call("rubric_submit", 4, scope="sample", items=[ITEM], assist=ASSIST)
        self.assertEqual(r["rubrics"]["sample"]["stage"], "review")
        self.assertEqual(r["rubrics"]["sample"]["assist"], ASSIST)
        r = call("rubric_pass", 5, scope="sample", approved=True, checks=[True])
        self.assertEqual(r["rubrics"]["sample"]["assist"], ASSIST)
        self.assertEqual(r["sample"]["assist"], ASSIST)
        call("rubric_reopen", 6, scope="sample")
        r = call("rubric_save", 7, scope="sample", items=[ITEM], assist=None)
        self.assertNotIn("assist", r["rubrics"]["sample"])
        call("trash", 8)
        call("purge", 9)
        self.assertEqual(api.memory.execute("SELECT COUNT(*) FROM model_assists").fetchone()[0], 0)
