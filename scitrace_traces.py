"""Read-only adapters for the local user's transcripts. No snapshots on disk."""

from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
import threading
from urllib.parse import unquote, urlsplit

from scitrace_detect import Turn, candidate, clean, string, timestamp

MAX_LINE = 2 * 1024 * 1024
SOURCES = ("Codex", "Antigravity", "Antigravity CLI")
AG_DIRS = ("antigravity", "antigravity-cli", "antigravity-ide")
WRAPPER = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S)
EXIT = re.compile(r"(?:Command|Process) exited with code (-?\d{1,6})\b", re.I)


def safe_file(path, home):
    # No user-supplied paths, links out of a trace tree, named pipes or devices.
    return home in path.parents and path.resolve(strict=True) == path and path.is_file()


def discover(home):
    for folder in ("sessions", "archived_sessions"):
        root = home / ".codex" / folder
        pattern = "*/*/*/rollout-*.jsonl" if folder == "sessions" else "rollout-*.jsonl"
        for path in root.glob(pattern):
            yield "Codex", path.stem, path
    for folder in AG_DIRS:
        source = "Antigravity CLI" if folder.endswith("-cli") else "Antigravity"
        root = home / ".gemini" / folder / "brain"
        for logs in root.glob("*/.system_generated/logs"):
            # The full transcript is a superset. Never read both versions.
            path = logs / "transcript.jsonl"
            try:
                if not path.is_file() or not path.stat().st_size:
                    path = logs / "transcript_full.jsonl"
                if not path.is_file():
                    continue
            except OSError:
                # Let the per-file check count this session and move on.
                pass
            yield source, logs.parents[1].name, path


def records(stream, stats):
    while True:
        data = stream.readline(MAX_LINE + 1)
        if not data:
            return
        if len(data) > MAX_LINE:
            while data and not data.endswith(b"\n"):
                data = stream.readline(MAX_LINE + 1)
            stats["skipped"] += 1
            continue
        try:
            obj = json.loads(data)
            if isinstance(obj, dict):
                yield obj
            else:
                stats["skipped"] += 1
        except (ValueError, UnicodeError, RecursionError):
            stats["skipped"] += 1


def project_name(value):
    name = Path(unquote(string(value))).name
    return " ".join(clean(name).split())[:60] if name not in (".", "..", "/") else ""


def workspaces(home):
    projects = {}
    for folder in AG_DIRS:
        base = home / ".gemini" / folder
        index = base / "conversation_summaries.db"
        try:
            if not safe_file(index, home):
                continue
            db = sqlite3.connect(index.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=0)
            try:
                for sid, raw in db.execute(
                    "SELECT conversation_id,workspace_uris FROM conversation_summaries"
                ):
                    if not isinstance(raw, str) or len(raw) > 16384:
                        continue
                    try:
                        uris = json.loads(raw)
                        if isinstance(uris, list) and len(uris) == 1 and isinstance(uris[0], str):
                            projects[folder, sid] = project_name(urlsplit(uris[0]).path)
                    except (ValueError, RecursionError):
                        pass
            finally:
                db.close()
        except (sqlite3.Error, OSError, RuntimeError):
            pass
    return projects


def content(parts):
    if isinstance(parts, str):
        return parts
    if not isinstance(parts, list):
        return ""
    return "\n".join(
        string(c.get("text"))
        for c in parts
        if isinstance(c, dict) and c.get("type") in ("Text", "text", "input_text", "output_text")
    )


def user_text(text):
    text = string(text).strip()
    if text.startswith(
        (
            "# AGENTS.md instructions",
            "<environment_context>",
            "<permissions instructions>",
            "<turn_aborted>",
            "<send_user_message_question_reply>",
            "<subagent_notification>",
            "<app-context>",
            "<collaboration_mode>",
            "<INSTRUCTIONS>",
        )
    ):
        return ""
    if "## My request:" in text:
        text = text.rsplit("## My request:", 1)[1]
    return clean(text)


class Dialogue:
    def __init__(self):
        self.turns = []

    def add(self, key, when, text):
        self.turns.append(Turn(str(key), timestamp(when), user_text(text)))

    def answer(self, text):
        if self.turns and string(text).strip():
            self.turns[-1].answer = clean(text)


def codex(objects):
    # Each Codex version emits overlapping mirrors. Choose one conversation
    # stream for the file, never join equivalent user events across mirrors.
    events, legacy, messages = Dialogue(), Dialogue(), Dialogue()
    project = ""
    for pos, row in enumerate(objects):
        p = row.get("payload")
        if not isinstance(p, dict):
            continue
        when = row.get("timestamp")
        kind = row.get("type")
        tag = p.get("type")
        if kind in ("session_meta", "turn_context") and not project:
            project = project_name(p.get("cwd"))
        elif kind == "response_item" and tag == "message":
            if p.get("role") == "user":
                text = user_text(content(p.get("content")))
                if text:
                    messages.add(pos, when, text)
            elif p.get("role") == "assistant" and p.get("phase") in (None, "final_answer"):
                messages.answer(content(p.get("content")))
        elif kind == "event_msg":
            if tag == "user_message":
                legacy.add(pos, when, p.get("message"))
            elif tag == "agent_message" and p.get("phase") in (None, "final_answer"):
                legacy.answer(p.get("message"))
            elif tag == "task_complete":
                for stream in (events, legacy, messages):
                    if stream.turns and not stream.turns[-1].answer:
                        stream.answer(p.get("last_agent_message"))
            elif tag in ("item_completed", "exec_command_end"):
                item = p if tag == "exec_command_end" else p.get("item")
                if not isinstance(item, dict):
                    continue
                which = item.get("type")
                if which == "UserMessage":
                    events.add(item.get("id") or pos, when, content(item.get("content")))
                elif which == "AgentMessage" and item.get("phase") in (None, "final_answer"):
                    events.answer(content(item.get("content")))
                elif which in ("CommandExecution", "exec_command_end"):
                    cmd = item.get("command")
                    if isinstance(cmd, list):
                        cmd = " ".join(map(string, cmd))
                    for stream in (events, legacy, messages):
                        if stream.turns:
                            stream.turns[-1].check(string(cmd), item.get("exit_code"))
    return project, events.turns or legacy.turns or messages.turns


def unquote_arg(arg):
    value = string(arg)
    if value.startswith('"'):
        try:
            return string(json.loads(value))
        except (ValueError, RecursionError):
            return ""
    return value


def antigravity(objects, workspace=""):
    dialogue = Dialogue()
    hints = Counter()
    last_command = ""
    last_step = None
    for pos, row in enumerate(objects):
        kind = row.get("type")
        status = row.get("status")
        key = row.get("step_index", pos)
        if not isinstance(key, (int, str)):
            continue
        text = string(row.get("content"))
        cmd = last_command
        last_command = ""
        if kind == "USER_INPUT" and row.get("source") in (None, "USER_EXPLICIT", "USER"):
            match = WRAPPER.search(text)
            text = (
                match[1]
                if match
                else text.partition("<ADDITIONAL_METADATA>")[0].removeprefix("<USER_REQUEST>")
            )
            if last_step != key:
                dialogue.add(key, row.get("created_at"), text)
                last_step = key
        elif kind == "PLANNER_RESPONSE" and status in (None, "DONE", "COMPLETED"):
            calls = row.get("tool_calls") or []
            if not isinstance(calls, list):
                continue
            if not calls:
                dialogue.answer(text)
            for tool in calls:
                if not isinstance(tool, dict) or not isinstance(tool.get("args"), dict):
                    continue
                args = tool["args"]
                if len(calls) == 1 and tool.get("name") == "run_command":
                    last_command = unquote_arg(args.get("CommandLine"))
                path = unquote_arg(args.get("Path"))
                if "/Project/" in path:
                    name, slash, _ = path.partition("/Project/")[2].partition("/")
                    if name and slash:
                        hints[project_name(name)] += 1
        elif kind == "GENERIC" and cmd and dialogue.turns and status in (None, "DONE", "ERROR"):
            matches = EXIT.findall(text)
            if len(matches) == 1:
                dialogue.turns[-1].check(cmd, int(matches[0]))
    return workspace or (hints.most_common(1)[0][0] if hints else ""), dialogue.turns


def extract(source, session, rows, workspace=""):
    project, turns = codex(rows) if source == "Codex" else antigravity(rows, workspace)
    result = {}
    prev = None
    for turn in turns:
        card = candidate(source, session, project, prev, turn)
        if card:
            result[card["id"]] = card
        prev = turn
    return result, len(turns)


class ReviewQueue:
    def __init__(self):
        self.cards = {}
        self.dismissed = set()
        self.lock = threading.Lock()

    def dismiss(self, key, hide):
        with self.lock:
            if not isinstance(key, str) or key not in self.cards or type(hide) is not bool:
                return {"error": "候选已变化，请重新扫描。"}
            if hide:
                self.dismissed.add(key)
            else:
                self.dismissed.discard(key)
            return {"data": True}

    def available(self, key):
        with self.lock:
            return isinstance(key, str) and key in self.cards and key not in self.dismissed


class Inbox(ReviewQueue):
    def __init__(self, home=None):
        super().__init__()
        self.home = (home or Path.home()).resolve()
        self.cache = {}

    def scan(self):
        with self.lock:
            stats = Counter()
            sources = dict.fromkeys(SOURCES, 0)
            projects = workspaces(self.home)
            cache = {}
            cards = {}
            try:
                for source, sid, path in discover(self.home):
                    try:
                        if not safe_file(path, self.home):
                            stats["unreadable"] += 1
                            continue
                        info = path.stat()
                        hint = (
                            ""
                            if source == "Codex"
                            else projects.get((path.parents[4].name, sid), "")
                        )
                        sig = (info.st_ino, info.st_mtime_ns, info.st_size, hint)
                        if path in self.cache and self.cache[path][0] == sig:
                            entry = self.cache[path]
                        else:
                            counts = Counter()
                            with path.open("rb") as stream:
                                result, count = extract(source, sid, records(stream, counts), hint)
                            counts["turns"] += count
                            counts["unknown"] += int(not count)
                            entry = (sig, result, counts)
                        cache[path] = entry
                        sources[source] += 1
                        cards.update(entry[1])
                        stats.update(entry[2])
                    except (OSError, RuntimeError, ValueError):
                        stats["unreadable"] += 1
            except (OSError, RuntimeError):
                stats["unreadable"] += 1
            self.cache = cache
            self.cards = cards
            self.dismissed.intersection_update(cards)
            return dict(
                sources=sources,
                stats=dict(stats),
                dismissed=list(self.dismissed),
                cards=sorted(cards.values(), key=lambda c: c["when"], reverse=True),
            )
