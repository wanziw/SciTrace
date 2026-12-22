"""Create two fictional conversations in memory using the regular trace adapters."""

import datetime as dt

from scitrace_traces import ReviewQueue, extract


def paired_samples(when):
    yield dict(type="session_meta", payload=dict(cwd="配对分析"))
    dialogue = (
        "前测 A=2、B=6、C=10，后测 C=13、A=3、B=5。多少个样本的表达量上升？",
        "delta = after.values - before.values\ncount = (delta > 0).sum()",
        "按行相减配错了样本，均值却没有变。\n前测首行是 A，后测首行是 C。请先按 ID 对齐。",
        "assert before.index.is_unique and after.index.is_unique\n"
        "assert set(before.index) == set(after.index)\n"
        "delta = after.reindex(before.index) - before\ncount = (delta > 0).sum()\n"
        "# 复算：按行得到 1 个，按 ID 得到 2 个。两次均值都是 +1。",
    )
    for i, message in enumerate(dialogue):
        role = "agent_message" if i % 2 else "user_message"
        yield dict(type="event_msg", timestamp=when, payload=dict(type=role, message=message))


def donor_split(when):
    dialogue = (
        "同一供体有多个细胞，如何划分训练集和测试集来评估对新供体的泛化？",
        "train, test = train_test_split(cells, random_state=42)",
        "供体顺序为 A B B B C。请核对按细胞随机划分时的供体交集。",
        "# 我之前忽略了同一供体跨集合的数据泄漏。\n"
        "split = GroupShuffleSplit(n_splits=1, test_size=1, random_state=42)\n"
        "train_idx, test_idx = next(split.split(cells, groups=donor_id))\n"
        "train, test = cells.iloc[train_idx], cells.iloc[test_idx]\n"
        "# 复核结果：按行划分时训练集 A B B 和测试集 B C 共享 B。按供体分组后交集为空。",
    )
    for i, text in enumerate(dialogue):
        role = "PLANNER_RESPONSE" if i % 2 else "USER_INPUT"
        yield dict(type=role, step_index=i, created_at=when, content=text)


class DemoInbox(ReviewQueue):
    def __init__(self):
        super().__init__()
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        self.sources = {}
        self.turns = 0
        for source, tool, rows, project in (
            ("Codex", "pair", paired_samples(now), ""),
            ("Antigravity", "split", donor_split(now), "单细胞分组"),
        ):
            cards, count = extract(source, "demo-" + tool, rows, project)
            for card in cards.values():
                card["example"] = tool
            self.cards.update(cards)
            self.sources[source] = 1
            self.turns += count

    def scan(self):
        with self.lock:
            return dict(
                sources=self.sources,
                stats=dict(turns=self.turns),
                dismissed=list(self.dismissed),
                cards=list(self.cards.values()),
            )
