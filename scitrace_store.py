"""Single-user notebook. Runs inside an SSH channel or in memory for tests."""

import ast
import datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid

# The isolated SSH worker receives the quality functions before this file.
if __name__ != "__main__":
    from scitrace_quality import (
        SAMPLE_OPS,
        sample_request,
        sample_quality,
        normalized_key,
        RUBRIC_OPS,
        rubric_request,
        rubric_items,
    )

CATEGORIES = (
    "数据处理",
    "统计方法",
    "数据泄漏",
    "科研逻辑",
    "代码与 API",
    "结果解释",
    "环境依赖",
    "格式调整",
    "需求变化",
    "其他",
)
MEMOS = ("环境依赖", "格式调整", "需求变化")
LIMITS = dict(
    title=120,
    project=60,
    category=20,
    source=80,
    task=4000,
    before=32000,
    after=32000,
    reason=4000,
    evidence=4000,
    prevention=4000,
)
CONTENT = (
    "title",
    "category",
    "task",
    "before",
    "after",
    "reason",
    "evidence",
    "prevention",
    "source",
)


class Invalid(ValueError):
    pass


def text(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise Invalid("字段过长或包含无效字符。")
    return value.replace("\r\n", "\n").replace("\r", "\n").strip("\n")


def normalize(raw):
    if not isinstance(raw, dict):
        raise Invalid("记录格式有误。")
    note = {k: text(raw.get(k, ""), n) for k, n in LIMITS.items()}
    for key in ("title", "project", "source", "category"):
        note[key] = note[key].strip()
    if not note["title"] or not note["before"].strip():
        raise Invalid("请填写标题与 AI 原方案。")
    if note["category"] not in CATEGORIES:
        raise Invalid("请选择错误类型。")
    if any("\n" in note[k] for k in ("title", "project", "source")):
        raise Invalid("标题、项目和来源请填写单行文本。")
    return note


def same_python(a, b):
    # Parse only. Never execute user text. Ignore comments and consistent local renames.
    def shape(s):
        if len(s) > 8000 or s.count("\n") > 150:
            raise ValueError
        tree = ast.parse(s)
        if not any(isinstance(n, (ast.Assign, ast.FunctionDef, ast.For)) for n in ast.walk(tree)):
            raise ValueError
        names = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                names.setdefault(n.id, str(len(names)))
        for n in ast.walk(tree):
            if isinstance(n, ast.Name):
                n.id = names.get(n.id, n.id)
        return ast.dump(tree)

    try:
        return shape(a) == shape(b)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return False


def review_block(note):
    if note["category"] in MEMOS:
        return "环境、格式或需求变化仅作备忘。"
    if not note["after"].strip():
        return "请补充修正方案。"
    if note["before"].strip() == note["after"].strip() or same_python(
        note["before"], note["after"]
    ):
        return "未识别到实质差异，请检查是否只改了格式或变量名。"
    if not note["reason"].strip() or not note["evidence"].strip():
        return "请补全错误原因与验证证据，再由你确认。"
    return ""


def approved_note(req):
    if req.get("approved") is not True:
        raise Invalid("请先审核并确认这条候选。")
    note = normalize(req.get("note"))
    block = review_block(note)
    if block:
        raise Invalid(block)
    return note


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def open_db(storage=None):
    if storage is None:
        path = ":memory:"
    else:
        if storage != "ssh" or not os.getenv("SSH_CONNECTION"):
            raise RuntimeError("Persistent storage requires a remote SSH worker")
        folder = Path.home() / "SciTrace" / "private"
        os.umask(0o077)
        for directory in (folder.parent, folder):
            directory.mkdir(mode=0o700, exist_ok=True)
            if (
                directory.is_symlink()
                or directory.stat().st_uid != os.getuid()
                or directory.stat().st_mode & 0o077
            ):
                raise RuntimeError("Private remote directory required")
        path = folder / "notebook.sqlite3"
        if path.is_symlink() or (
            path.exists() and (path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid())
        ):
            raise RuntimeError("Private database required")
    con = sqlite3.connect(path, timeout=5, check_same_thread=storage is not None)
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        PRAGMA foreign_keys=ON;
        PRAGMA temp_store=MEMORY;
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS cards (
            id TEXT PRIMARY KEY, rev INTEGER NOT NULL, body TEXT NOT NULL,
            created TEXT NOT NULL, updated TEXT NOT NULL, reviewed TEXT,
            starred INTEGER NOT NULL DEFAULT 0, trashed TEXT
        );
        CREATE TABLE IF NOT EXISTS history (
            id TEXT REFERENCES cards(id) ON DELETE CASCADE,
            rev INTEGER, body TEXT NOT NULL, updated TEXT NOT NULL, reviewed TEXT,
            PRIMARY KEY (id,rev)
        );
        CREATE TABLE IF NOT EXISTS samples (
            id TEXT PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
            stage TEXT NOT NULL, content TEXT NOT NULL, score INTEGER NOT NULL,
            task_key TEXT NOT NULL, updated TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS samples_key ON samples(task_key);
        CREATE TABLE IF NOT EXISTS sample_events (
            id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            rev INTEGER NOT NULL, stage TEXT NOT NULL, stamp TEXT NOT NULL,
            reason TEXT NOT NULL, PRIMARY KEY(id,rev)
        );
        CREATE TABLE IF NOT EXISTS model_assists (
            id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            target TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY(id,target)
        );
        CREATE TABLE IF NOT EXISTS rubrics (
            id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            scope TEXT NOT NULL, stage TEXT NOT NULL, items TEXT NOT NULL,
            updated TEXT NOT NULL, PRIMARY KEY(id,scope)
        );
        CREATE TABLE IF NOT EXISTS rubric_events (
            id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            scope TEXT NOT NULL, rev INTEGER NOT NULL, stage TEXT NOT NULL,
            stamp TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(id,scope,rev)
        );
        CREATE TRIGGER IF NOT EXISTS invalidate_note_rubric
        AFTER UPDATE OF body,reviewed,trashed ON cards
        WHEN NEW.body != OLD.body OR NEW.reviewed IS NOT OLD.reviewed OR NEW.trashed IS NOT OLD.trashed
        BEGIN
            INSERT INTO rubric_events
                SELECT id,scope,OLD.rev+1,'stale',strftime('%Y-%m-%dT%H:%M:%fZ','now'),'源错题变化'
                FROM rubrics WHERE id=OLD.id AND scope='note' AND stage!='stale';
            UPDATE rubrics SET stage='stale' WHERE id=OLD.id AND scope='note';
        END;
        CREATE TRIGGER IF NOT EXISTS invalidate_sample_rubric
        AFTER INSERT ON sample_events
        BEGIN
            INSERT INTO rubric_events
                SELECT id,scope,NEW.rev,'stale',NEW.stamp,'样本或内审状态变化'
                FROM rubrics WHERE id=NEW.id AND scope='sample' AND stage!='stale';
            UPDATE rubrics SET stage='stale' WHERE id=NEW.id AND scope='sample';
        END;
        CREATE TRIGGER IF NOT EXISTS invalidate_sample
        AFTER UPDATE OF body,reviewed,trashed ON cards
        WHEN NEW.body != OLD.body OR NEW.reviewed IS NOT OLD.reviewed OR NEW.trashed IS NOT OLD.trashed
        BEGIN
            INSERT INTO sample_events
                SELECT id, OLD.rev+1, 'stale', strftime('%Y-%m-%dT%H:%M:%fZ','now'), '源记录或确认状态变化'
                FROM samples WHERE id=OLD.id AND stage != 'stale';
            UPDATE samples SET stage='stale' WHERE id=OLD.id;
        END;
    """
    )
    return con


def status(note, reviewed):
    if note["category"] in MEMOS:
        return "memo"
    return "confirmed" if reviewed else "pending"


def describe(row, full=False):
    note = json.loads(row["body"])
    data = {
        k: row[k] for k in ("id", "rev", "created", "updated", "reviewed", "starred", "trashed")
    }
    data["status"] = status(note, row["reviewed"])
    data.update({k: note[k] for k in ("title", "category", "project", "source")})
    if full:
        data.update(note)
        data["block"] = review_block(note)
    return data


def detail(db, row):
    data = describe(row, True)
    sample = db.execute("SELECT * FROM samples WHERE id=?", (row["id"],)).fetchone()
    if sample:
        content = json.loads(sample["content"])
        data["sample"] = dict(
            stage=sample["stage"],
            content=content,
            quality=sample_quality(content, same_python),
            events=[
                dict(event)
                for event in db.execute(
                    "SELECT rev,stamp,stage,reason FROM sample_events WHERE id=? ORDER BY rev DESC LIMIT 20",
                    (row["id"],),
                )
            ],
        )
    data["rubrics"] = {}
    for rubric in db.execute("SELECT * FROM rubrics WHERE id=?", (row["id"],)):
        scope = rubric["scope"]
        events = db.execute(
            "SELECT rev,stamp,stage,reason FROM rubric_events WHERE id=? AND scope=? ORDER BY rev DESC LIMIT 20",
            (row["id"], scope),
        )
        data["rubrics"][scope] = dict(
            items=json.loads(rubric["items"]), stage=rubric["stage"], events=list(map(dict, events))
        )
    for target, source in db.execute(
        "SELECT target,source FROM model_assists WHERE id=?", (row["id"],)
    ):
        obj = data["sample"] if target == "content" else data["rubrics"][target]
        obj["assist"] = json.loads(source)
    return data


def record_assist(db, req, target):
    if "assist" not in req:
        return
    if req["assist"] is None:
        db.execute("DELETE FROM model_assists WHERE id=? AND target=?", (req["id"], target))
    else:
        db.execute(
            "INSERT OR REPLACE INTO model_assists VALUES (?,?,?)",
            (req["id"], target, pack(req["assist"])),
        )


def change_rubric(db, row, req, stamp):
    if not row["reviewed"] or review_block(json.loads(row["body"])):
        raise Invalid("请先确认源错题")
    try:
        req = rubric_request(req)
    except ValueError as exc:
        raise Invalid(str(exc))
    key, scope, op = row["id"], req["scope"], req["op"]
    record_assist(db, req, scope)
    if (
        scope == "sample"
        and not db.execute("SELECT 1 FROM samples WHERE id=? AND stage='passed'", (key,)).fetchone()
    ):
        raise Invalid("请先完成样本内审")
    previous = db.execute(
        "SELECT stage,items FROM rubrics WHERE id=? AND scope=?", (key, scope)
    ).fetchone()
    stage = previous["stage"] if previous else "new"
    if op in ("rubric_save", "rubric_submit"):
        if stage in ("review", "passed"):
            raise Invalid("请先退回或重新编辑评分细则")
        items = req["items"]
        target = "draft" if op == "rubric_save" else "review"
    else:
        if op == "rubric_reopen":
            if stage != "passed":
                raise Invalid("只有已通过的评分细则可以重新编辑")
            target = "draft"
        else:
            if stage != "review":
                raise Invalid("请先提交评分细则审核")
            target = "passed" if op == "rubric_pass" else "returned"
        items = json.loads(previous["items"])
        if target == "passed":
            if len(req["checks"]) != len(items):
                raise Invalid("请逐条核对当前版本的评分项")
            rubric_items(items, True)
    db.execute(
        "INSERT OR REPLACE INTO rubrics VALUES (?,?,?,?,?)",
        (key, scope, target, pack(items), stamp),
    )
    db.execute(
        "INSERT INTO rubric_events VALUES (?,?,?,?,?,?)",
        (key, scope, row["rev"] + 1, target, stamp, req.get("reason", "")),
    )
    db.execute("UPDATE cards SET updated=? WHERE id=?", (stamp, key))


def change_sample(db, row, req, stamp):
    if not row["reviewed"] or review_block(json.loads(row["body"])):
        raise Invalid("请先完成源错题的个人确认")
    try:
        req = sample_request(req)
    except ValueError as exc:
        raise Invalid(str(exc))
    key, op = row["id"], req["op"]
    record_assist(db, req, "content")
    previous = db.execute("SELECT * FROM samples WHERE id=?", (key,)).fetchone()
    stage = previous["stage"] if previous else "new"
    if op in ("sample_save", "sample_submit"):
        if stage in ("review", "passed"):
            raise Invalid("请先退回修改或重新制题")
        data = req["sample"]
        target = "draft" if op == "sample_save" else "review"
    else:
        if op == "sample_reopen":
            if stage != "passed":
                raise Invalid("只有通过内审的样本可以重新制题")
            target = "draft"
        else:
            if stage != "review":
                raise Invalid("请先提交内审")
            target = "passed" if op == "sample_pass" else "returned"
        data = json.loads(previous["content"])
    report = sample_quality(data, same_python)
    task_key = normalized_key(data["task"])
    if target in ("review", "passed"):
        if report["issues"]:
            raise Invalid("、".join(report["issues"]))
        if db.execute(
            "SELECT 1 FROM samples WHERE task_key=? AND id!=? AND stage IN ('review','passed')",
            (task_key, key),
        ).fetchone():
            raise Invalid("已有相同题面在审或通过，请合并重复样本或明确任务差异")
    db.execute(
        "INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?)",
        (key, target, pack(data), report["score"], task_key, stamp),
    )
    db.execute(
        "INSERT INTO sample_events VALUES (?,?,?,?,?)",
        (key, row["rev"] + 1, target, stamp, req.get("reason", "")),
    )
    db.execute("UPDATE cards SET updated=? WHERE id=?", (stamp, key))


def dispatch(db, req):
    if not isinstance(req, dict):
        raise Invalid("请求格式有误。")
    op = req.get("op")
    if op == "list":
        words = text(req.get("q", ""), 150).casefold().split()
        cards = []
        for row in db.execute(
            "SELECT c.*,s.stage,s.score,s.content,n.stage note_rubric,r.stage sample_rubric "
            "FROM cards c LEFT JOIN samples s ON c.id=s.id "
            "LEFT JOIN rubrics n ON n.id=c.id AND n.scope='note' "
            "LEFT JOIN rubrics r ON r.id=c.id AND r.scope='sample' ORDER BY c.updated DESC"
        ):
            entry = describe(row)
            entry.update(note_rubric=row["note_rubric"], sample_rubric=row["sample_rubric"])
            if row["stage"]:
                entry.update(stage=row["stage"], score=row["score"])
                sample = json.loads(row["content"])
                entry.update(sample_type=sample["error_type"], sample_origin=sample["origin"])
            if words:
                contents = "\n".join(json.loads(row["body"]).values()).casefold()
                if row["stage"]:
                    contents += "\n" + "\n".join(sample.values()).casefold()
                entry["hit"] = all(word in contents for word in words)
            cards.append(entry)
        return dict(cards=cards, categories=CATEGORIES)
    key = req.get("id")
    if op in ("create", "accept"):
        accepting = op == "accept"
        note = approved_note(req) if accepting else normalize(req.get("note"))
        # Retrying a timed-out create must not duplicate or overwrite a card.
        key = req.get("request_id") if accepting else req.get("request_id", uuid.uuid4().hex)
        if (
            not isinstance(key, str)
            or len(key) != 32
            or any(c not in "0123456789abcdef" for c in key)
        ):
            raise Invalid("无效的请求编号。")
        existing = db.execute("SELECT * FROM cards WHERE id=?", (key,)).fetchone()
        if existing:
            if (
                existing["body"] != pack(note)
                or existing["trashed"]
                or (accepting and not existing["reviewed"])
            ):
                raise Invalid("先前的请求已经保存。请刷新核对，避免覆盖已有内容。")
            return detail(db, existing)
        stamp = now()
        db.execute(
            "INSERT INTO cards(id,rev,body,created,updated,reviewed) VALUES (?,1,?,?,?,?)",
            (key, pack(note), stamp, stamp, stamp if accepting else None),
        )
    elif not isinstance(key, str):
        raise Invalid("缺少记录编号。")
    row = db.execute("SELECT * FROM cards WHERE id=?", (key,)).fetchone()
    if row is None:
        raise Invalid("记录不存在，请刷新。")
    if op in ("get", "create", "accept"):
        return detail(db, row)
    if op == "history":
        return {
            "versions": [
                dict(
                    rev=r["rev"],
                    updated=r["updated"],
                    reviewed=r["reviewed"],
                    note=json.loads(r["body"]),
                )
                for r in db.execute(
                    "SELECT * FROM history WHERE id=? ORDER BY rev DESC LIMIT 15", (key,)
                )
            ]
        }
    if type(req.get("rev")) is not int or row["rev"] != req["rev"]:
        raise Invalid("此记录已在其他窗口更改。请保留你的输入，刷新后核对。")
    if row["trashed"] and op not in ("restore", "purge"):
        raise Invalid("请先从回收站还原。")
    if op in ("restore", "purge") and not row["trashed"]:
        raise Invalid("只能对回收站内的记录执行此操作。")
    note = json.loads(row["body"])
    stamp = now()
    if op in SAMPLE_OPS:
        change_sample(db, row, req, stamp)
    elif op in RUBRIC_OPS:
        change_rubric(db, row, req, stamp)
    elif op == "update":
        changed = normalize(req.get("note"))
        if changed == note:
            return detail(db, row)
        clear = any(changed[k] != note[k] for k in CONTENT)
        db.execute(
            "INSERT INTO history SELECT id,rev,body,updated,reviewed FROM cards WHERE id=?", (key,)
        )
        db.execute(
            "DELETE FROM history WHERE id=? AND rev NOT IN "
            "(SELECT rev FROM history WHERE id=? ORDER BY rev DESC LIMIT 15)",
            (key, key),
        )
        db.execute(
            "UPDATE cards SET body=?,reviewed=?,updated=? WHERE id=?",
            (pack(changed), None if clear else row["reviewed"], stamp, key),
        )
    elif op == "confirm":
        block = review_block(note)
        if block:
            raise Invalid(block)
        db.execute("UPDATE cards SET reviewed=?,updated=? WHERE id=?", (stamp, stamp, key))
    elif op == "reopen":
        db.execute("UPDATE cards SET reviewed=NULL,updated=? WHERE id=?", (stamp, key))
    elif op == "star":
        db.execute("UPDATE cards SET starred=1-starred WHERE id=?", (key,))
    elif op in ("trash", "restore"):
        db.execute("UPDATE cards SET trashed=? WHERE id=?", (stamp if op == "trash" else None, key))
    elif op == "purge":
        db.execute("DELETE FROM cards WHERE id=?", (key,))
        return {"deleted": True}
    else:
        raise Invalid("不支持的操作。")
    db.execute("UPDATE cards SET rev=rev+1 WHERE id=?", (key,))
    return detail(db, db.execute("SELECT * FROM cards WHERE id=?", (key,)).fetchone())


def perform(db, req):
    try:
        with db:
            if isinstance(req, dict) and req.get("op") not in ("list", "get", "history"):
                db.execute("BEGIN IMMEDIATE")
            return {"data": dispatch(db, req)}
    except Invalid as exc:
        return {"error": str(exc)}
    except (sqlite3.Error, UnicodeError, TypeError, ValueError):
        return {"error": "操作失败，请检查输入或远端存储后重试。"}


if __name__ == "__main__":
    if sys.argv[1:] != ["--ssh-worker"] or not os.getenv("SSH_CONNECTION"):
        raise SystemExit("Use scitrace.py to start the app.")
    connection = open_db("ssh")
    for line in sys.stdin.buffer:
        try:
            result = perform(connection, json.loads(line))
        except (ValueError, RecursionError):
            result = {"error": "请求格式无效。"}
        sys.stdout.buffer.write(pack(result).encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
