import json
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scitrace
import scitrace_store as store


def case(**changes):
    return {
        **dict(
            title="A/B",
            project="demo",
            before="x = a - b",
            after="x = b - a",
            reason="顺序相反",
            category="统计方法",
            evidence="1 - 3 = -2",
        ),
        **changes,
    }


class NotebookTests(unittest.TestCase):
    def setUp(self):
        self.db = store.open_db()

    def tearDown(self):
        self.db.close()

    def send(self, op, card=None, **args):
        if card:
            args.update(id=card["id"], rev=card["rev"])
        return store.perform(self.db, dict(op=op, **args))

    def ok(self, *a, **kw):
        result = self.send(*a, **kw)
        self.assertIn("data", result)
        return result["data"]

    def test_quick_note_and_search(self):
        n = self.ok("create", note=case(after="", evidence=""))
        self.assertEqual(n["status"], "pending")
        self.assertIn("error", self.send("confirm", n))
        found = self.ok("list", q="Demo 相反")["cards"]
        self.assertTrue(found[0]["hit"])
        self.assertNotIn("before", found[0])
        self.assertFalse(self.ok("list", q="xyz")["cards"][0]["hit"])

    def test_memo_and_style_cannot_be_confirmed(self):
        for vals in [
            dict(category="环境依赖"),
            dict(after="q = a - b"),
            dict(after="x=a-b # note"),
        ]:
            n = self.ok("create", note=case(**vals))
            self.assertIn("error", self.send("confirm", n))

    def test_edit_requires_review_and_preserves_prior_revision(self):
        original = self.ok("create", note=case())
        reviewed = self.ok("confirm", original)
        starred = self.ok("star", reviewed)
        self.assertEqual(starred["status"], "confirmed")
        new = self.ok("update", starred, note=case(reason="更新"))
        self.assertEqual(new["status"], "pending")
        self.assertIn("error", self.send("update", reviewed, note=case(title="冲突")))
        self.assertEqual(self.ok("get", new)["reason"], "更新")
        prior = self.ok("history", new)["versions"][0]
        self.assertEqual(prior["note"]["reason"], original["reason"])
        self.assertTrue(prior["reviewed"])

    def test_history_limit_restore_and_delete(self):
        n = self.ok("create", note=case())
        for i in range(20):
            n = self.ok("update", n, note=case(title=str(i)))
        self.assertEqual(len(self.ok("history", n)["versions"]), 15)
        self.assertIn("error", self.send("purge", n))
        gone = self.ok("trash", n)
        self.assertTrue(gone["trashed"])
        self.assertIn("error", self.send("star", gone))
        restored = self.ok("restore", gone)
        self.assertFalse(restored["trashed"])
        self.ok("purge", self.ok("trash", restored))
        self.assertFalse(self.ok("list")["cards"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM history").fetchone()[0], 0)

    def test_idempotent_create(self):
        token = "a" * 32
        first = self.ok("create", note=case(), request_id=token)
        self.assertEqual(first, self.ok("create", note=case(), request_id=token))
        self.assertIn("error", self.send("create", note=case(title="new"), request_id=token))
        self.assertEqual(len(self.ok("list")["cards"]), 1)

    def test_invalid_fields(self):
        for note in [
            case(before=" "),
            case(title=""),
            case(category="unknown"),
            case(after="a" * 32001),
            case(source=3),
            case(project="x\ny"),
        ]:
            self.assertIn("error", self.send("create", note=note))

    def test_diff(self):
        out = scitrace.changes(case())["data"]
        self.assertEqual((out["added"], out["removed"]), (1, 1))

    def test_no_local_database_on_ssh_failure(self):
        backend = scitrace.Backend("unreachable")
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("ssh", 1)):
            with self.assertRaises(subprocess.TimeoutExpired):
                backend.call({"op": "create", "note": case()})
        self.assertIsNone(backend.memory)
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(RuntimeError):
            store.open_db("ssh")


class LoopbackTests(unittest.TestCase):
    def setUp(self):
        self.server = scitrace.make_server(0, None)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = "http://" + self.server.address
        self.client = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor()
        )

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.backend.memory.close()
        self.thread.join()

    def call(self, req, origin=None):
        request = urllib.request.Request(
            self.origin + "/api",
            data=json.dumps(req).encode(),
            headers={"Content-Type": "application/json", "Origin": origin or self.origin},
        )
        with self.client.open(request) as response:
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return json.load(response)["data"]

    def test_session_and_origin(self):
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.call({"op": "list"})
        exc.exception.close()
        self.assertEqual(exc.exception.code, 401)
        self.call({"op": "login", "token": self.server.token})
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.call({"op": "list"}, "https://invalid.example")
        exc.exception.close()
        self.assertEqual(exc.exception.code, 403)
        self.call({"op": "create", "note": case()})
        result = self.call({"op": "list"})
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(result["storage"], "memory")
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.client.open(self.origin + "/scitrace_store.py")
        exc.exception.close()
        self.assertEqual(exc.exception.code, 404)

    def test_trace_scan_requires_login_and_same_origin(self):
        inbox = self.server.backend.inbox = scitrace.Inbox()
        with patch.object(inbox, "scan", return_value={"cards": []}) as scan:
            with self.assertRaises(urllib.error.HTTPError) as exc:
                self.call({"op": "scan"})
            exc.exception.close()
            self.assertEqual(exc.exception.code, 401)
            self.call({"op": "login", "token": self.server.token})
            self.assertTrue(self.call({"op": "setup"})["traces"])
            with self.assertRaises(urllib.error.HTTPError) as exc:
                self.call({"op": "scan"}, "https://invalid.example")
            exc.exception.close()
            self.assertEqual(exc.exception.code, 403)
            scan.assert_not_called()
            self.assertEqual(self.call({"op": "scan"}), {"cards": []})
            scan.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
