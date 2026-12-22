"""Local, deterministic correction signals. Never execute or send trace text."""

from dataclasses import dataclass, field
import datetime as dt
import hashlib
import re


def digest(*parts):
    return hashlib.sha256("\0".join(map(str, parts)).encode("utf-8", "replace")).hexdigest()[:32]


def string(value):
    return value if isinstance(value, str) else ""


def timestamp(value):
    try:
        when = dt.datetime.fromisoformat(string(value).replace("Z", "+00:00"))
        return when.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    except (OverflowError, ValueError, OSError):
        return ""


# Mask likely identifiers before building even an in-memory preview. These rules
# are deliberately conservative. The user must still check the exact fields.
MASK = "〔已隐藏〕"
SENSITIVE = re.compile(
    r"-----BEGIN [^\n]*PRIVATE KEY-----.*?(?:-----END [^\n]*PRIVATE KEY-----|\Z)"
    r"|(?:https?|ssh|ftp|postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s<>]+"
    r"|(?:/Users|/home|/root|/Volumes|/mnt|/private|/var|/tmp)/[^\s<>\"'，。；、]+"
    r"|(?:[a-z]:\\Users\\|~/)[^\s<>\"'，。；、]+"
    r"|[a-z0-9._%+-]{1,80}@[a-z0-9.-]{1,250}\.[a-z]{2,}"
    r"|(?:bearer\s+|sk-|gh[pousr]_|github_pat_|AIza|AKIA|xox[baprs]-)[a-z0-9._+/=-]{8,}"
    r"|(?:\b[a-z0-9_-]{0,80}(?:password|passwd|secret|token|api[_-]?key|authorization|cookie)|密钥|密码)"
    r"['\"]?\s*[:=]\s*[^\r\n]*"
    r"|--(?:password|api-key|token|secret)\s+\S+"
    r"|\b(?:\d{1,3}\.){3}\d{1,3}\b|\b1[3-9]\d{9}\b"
    r"|[a-z0-9+/_=-]{48,}",
    re.I | re.S,
)
CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def clean(value):
    value = CONTROLS.sub("", string(value)[:24000].replace("\r", "\n"))
    return SENSITIVE.sub(MASK, value).strip()


def clip(value, limit):
    return value if len(value) <= limit else value[: limit - 6].rstrip() + " …〔节选〕"


def headline(value):
    line = re.sub(r"[\s#*>]+", " ", value).strip()
    return line[:52].rstrip() + ("…" if len(line) > 52 else "")


@dataclass
class Turn:
    key: str
    when: str
    user: str
    answer: str = ""
    checks: dict = field(default_factory=dict)
    recovery: str = ""
    failed_check: str = ""

    def check(self, command, code):
        if type(code) is not int or not command:
            return
        # Require the same test/check invocation in one turn. A subsequent
        # unrelated successful shell command is not a verification.
        match = re.search(
            r"(?:^|[\s;/&|])(?P<test>pytest|unittest|Rscript|python[23]?(?:\.\d+)?\s+(?!-)\S+\.py"
            r"|npm\s+(?:run\s+)?(?:test|build|check)|cargo test|go test|node --test|tsc)\b",
            command[:4096],
        )
        if not match or "\n" in command or len(command) > 4096:
            return
        key = digest(command.strip())
        label = match["test"].split()[0]
        if code:
            self.checks[key] = code
        elif key in self.checks:
            failed = self.checks.pop(key)
            self.failed_check = f"{label} 命令运行失败，退出码为 {failed}。"
            self.recovery = f"同一条 {label} 命令的退出码从 {failed} 变为 0。仅表明命令运行成功。"


HUMAN = re.compile(
    r"不对(?!称|齐|应|等|外|付)|有误|搞错|弄错|算错|写错|配错|用错|看错|理解错|你错了|错了|错误的|是错的"
    r"|你.{0,12}(?:忽略|遗漏|漏了|弄反|搞反|没考虑|没有考虑|误解|不应该|不应该用)"
    r"|(?:还是|仍然|依然|又|运行|代码|一直|这里|这个).{0,8}(?:报错|失败|不正确|有问题|不一致|不行|有偏差)"
    r"|(?:结果|答案|逻辑|方法|计算|代码|统计|顺序|方向|分析).{0,6}(?:不合理|反了|有问题|不正确|出错|有错|不成立)"
    r"|(?:不应该|不该|不能直接|不可以直接|不能这样|不能这么|应该先|需要纠正|重新检查|重新核对)"
    r"|不是.{1,48}(?:而是|应该是|要用|改用)|(?:请|要|需要)(?:修复|修正|纠正).{0,20}(?:问题|错误|bug)"
    r"|(?:数据|信息|标签)泄[漏露]|样本.{0,8}(?:错配|错位|没对齐|没有对齐)"
    r"|(?:^|(?<=\n))(?:报错|Traceback \(most recent call last\)|[A-Za-z]+Error:)"
    r"|\b(?:that(?:'s| is) (?:wrong|incorrect)|you (?:missed|forgot|misunderstood)|"
    r"still (?:fails?|broken|wrong)|should(?:n't| not) (?:use|do)|not correct|data leakage)\b",
    re.I,
)
STRONG = re.compile(
    r"错[了的]|[搞弄算写配用看]错|理解错|误解|有误|不正确|报错|反了|失败|Traceback|Error:|wrong|incorrect",
    re.I,
)
HYPOTHETICAL = re.compile(
    r"是否|有没有|如果|例如|比如|假如|假设|避免|没有|防止|检查有无|排查|不要出现"
)


def human_signal(text):
    for match in HUMAN.finditer(text[:1300]):
        left = text[max(0, match.start() - 14) : match.start()]
        if HYPOTHETICAL.search(left) or (
            left.endswith(("对", "能", "没")) and match[0].startswith(("不对", "不能", "有误"))
        ):
            continue
        if not STRONG.search(match[0]):
            if match.start() > 260 or (len(text) > 700 and match.start() > 100):
                continue
            if match[0].startswith(("不能", "不可以")) and re.search(
                r"吗|么|[?？]", text[match.end() : match.end() + 60]
            ):
                continue
        return match


SELF = re.compile(
    r"(?:我|刚才|上次|此前|之前|前面|原来|上一版|上一个|先前).{0,22}"
    r"(?:搞错|弄错|理解错|判断错|算错|写错|说错|看错|遗漏了|忽略了|不正确|有误|有问题|确实错|是错的|不准确)"
    r"|(?:你说得对|你说的对|确实|发现).{0,18}(?:错了|漏掉|漏了|不对|有误|是错的|错误)"
    r"|\b(?:I (?:was wrong|overlooked|misread|mistakenly)|my (?:earlier|previous) .{1,28} was (?:wrong|incorrect))\b",
    re.I,
)
VERIFY = re.compile(
    r"验证(?:结果|通过|了)|复算|复核结果|重新计算|测试(?:结果|通过|全部通过)|断言通过|检查通过|个测试.{0,5}通过|\b\d+ passed\b|tests? pass(?:ed)?\b",
    re.I,
)
CATEGORY = (
    ("数据泄漏", r"泄[露漏]|交叉验证|训练集|测试集|leakage|train_test_split"),
    ("统计方法", r"统计|显著|方差|检验|回归|置信区间|p[ -]?value|相关性|假阳性"),
    ("数据处理", r"错配|样本|配对|矩阵|归一化|缺失值|去重|排序|对齐|合并|merge|reindex|dataframe"),
    ("结果解释", r"解释|结论|因果|推断|可视化|坐标轴"),
    ("代码与 API", r"代码|报错|函数|参数|脚本|运行|error|bug|python|pytest|api\b"),
    ("科研逻辑", r"假设|实验|研究|分析|逻辑|对照组|基线|模型|论文|文献|算法"),
)


def category_for(issue):
    return next((name for name, pattern in CATEGORY if re.search(pattern, issue, re.I)), "其他")


def excerpt(text, match):
    start = max(text.rfind("\n", 0, match.start()), text.rfind("。", 0, match.start())) + 1
    return text[max(start, match.start() - 65) : match.end() + 150].split("\n", 1)[0].strip()


def candidate(source, session, project, prev, turn):
    human = human_signal(turn.user) if prev and prev.answer else None
    own = SELF.search(turn.answer)
    evidence = turn.recovery
    after = turn.answer
    if human:
        kind = "人工纠正"
        before = prev.answer
        issue = excerpt(turn.user, human) or turn.user
        feedback = turn.user if len(turn.user) <= 650 else issue
        task = prev.user
    elif own and (prev and prev.answer or own.end() < len(after) - 15):
        kind = "AI 自纠"
        issue = excerpt(after, own)
        before = prev.answer if prev and prev.answer else issue
        task = turn.user
        feedback = issue
    elif turn.recovery and turn.answer:
        kind = "执行修复"
        issue = turn.user or turn.recovery
        before = turn.failed_check
        task = turn.user
        feedback = ""
    else:
        return
    if not before or before == after:
        return
    if not evidence and (verified := VERIFY.search(after)):
        evidence = "AI 回复摘录，需核实\n" + excerpt(after, verified)
    category = "代码与 API" if kind == "执行修复" else category_for(issue + " " + task[:220])
    title = headline(issue) or kind
    note = dict(
        source=source,
        project=project,
        category=category,
        title=title,
        before=clip(before, 2000),
        after=clip(after, 2000),
        reason=clip(feedback, 650),
        task=clip(task, 380),
        evidence=clip(evidence, 350),
        prevention="",
    )
    return dict(id=digest(source, session, turn.key), when=turn.when, kind=kind, note=note)
