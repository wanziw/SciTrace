"""Pure checks for privately authored research samples. No code execution."""

from collections import Counter
from decimal import Decimal
import re
import unicodedata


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
    value = CONTROLS.sub("", (value if isinstance(value, str) else "")[:24000].replace("\r", "\n"))
    return SENSITIVE.sub(MASK, value).strip()


SAMPLE_OPTIONS = dict(
    domain=["生物信息学", "统计学", "机器学习", "通用数据分析", "其他科研"],
    error_type=[
        "样本错配",
        "分组泄漏",
        "特征泄漏",
        "统计检验误用",
        "重复测量",
        "多重比较",
        "混杂因素",
        "归一化错误",
        "结果误读",
        "参数或接口误用",
        "其他方法错误",
    ],
    origin=["独立编写", "合成案例", "经许可改编"],
    method=["人工复算", "配对检查", "分组泄漏检查"],
)
SAMPLE_FIELDS = dict(
    task="独立题面",
    wrong="错误方案",
    fixed="修正方案",
    cause="错误归因",
    test="验证步骤",
    observed="错误结果",
    expected="正确结果",
    left="前测或原训练集",
    right="后测或原测试集",
    new_left="修正训练集",
    new_right="修正测试集",
)
ATTESTATIONS = ("independent", "evidence", "privacy")
SAMPLE_OPS = ("sample_save", "sample_submit", "sample_return", "sample_pass", "sample_reopen")


def normalized_key(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def sample_text(value, label, limit=4000):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(label + "格式不正确或过长")
    value = value.replace("\r\n", "\n").strip()
    if CONTROLS.search(value) or SENSITIVE.search(value) or MASK in value or "〔节选〕" in value:
        raise ValueError(label + "含疑似隐私、密钥或截断标记，请移除后再保存")
    return value


def sample_data(raw):
    if not isinstance(raw, dict):
        raise ValueError("请提供样本内容")
    data = {}
    for k, choices in SAMPLE_OPTIONS.items():
        v = raw.get(k, "")
        if v not in [""] + choices:
            raise ValueError("未知的样本分类")
        data[k] = v
    keys = ["task", "wrong", "fixed", "cause"]
    if data["method"] == "人工复算":
        keys += ["test", "observed", "expected"]
    elif data["method"]:
        keys += ["left", "right"]
        if data["method"] == "分组泄漏检查":
            keys += ["new_left", "new_right"]
    for k in keys:
        data[k] = sample_text(raw.get(k, ""), SAMPLE_FIELDS[k])
    return data


def model_label(value):
    value = sample_text(value, "模型名称", 100)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]*", value):
        raise ValueError("请填写模型名称")
    return value


def sample_request(req):
    op = req["op"]
    key = req.get("id")
    rev = req.get("rev")
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key) or type(rev) is not int:
        raise ValueError("请重新选择错题")
    wire = dict(op=op, id=key, rev=rev)
    if op in ("sample_save", "sample_submit", "rubric_save", "rubric_submit") and "assist" in req:
        assist = req["assist"]
        if assist is not None:
            if not isinstance(assist, dict) or assist.get("provider") not in (
                "deepseek",
                "qwen",
                "local",
            ):
                raise ValueError("无效的模型来源")
            assist = dict(provider=assist["provider"], model=model_label(assist.get("model")))
        wire["assist"] = assist
    if op in ("sample_save", "sample_submit"):
        wire["sample"] = sample_data(req.get("sample"))
    elif op == "sample_pass":
        checks = req.get("checks")
        if not isinstance(checks, dict) or any(checks.get(k) is not True for k in ATTESTATIONS):
            raise ValueError("请逐项完成内部复核")
        wire["checks"] = dict.fromkeys(ATTESTATIONS, True)
    elif op == "sample_return":
        wire["reason"] = sample_text(req.get("reason"), "退回原因", 500)
        if not wire["reason"]:
            raise ValueError("请说明退回原因")
    return wire


def sample_tokens(value):
    items = re.split(r"[\s,，、]+", value.strip(" \n\t,，、"))
    if not items[0] or len(items) > 100:
        raise ValueError("每组请提供 1–100 个合成观测")
    return items


def sample_pairs(value):
    pairs = {}
    for item in sample_tokens(value):
        key, _, number = item.partition("=")
        if not key or not re.fullmatch(r"[+-]?\d{1,12}(?:\.\d{1,10})?", number):
            raise ValueError("请按 A=2 B=6 填写，使用普通小数")
        if key in pairs:
            raise ValueError("配对 ID 必须唯一")
        pairs[key] = Decimal(number)
    return pairs


def useful(s):
    return (
        bool(re.search(r"\w", s))
        and normalized_key(s)
        not in {"todo", "tbd", "na", "n/a", "none", "待填", "未知", "略", "无", "待补充", "待核实"}
        and "AI 回复摘录" not in s
    )


def sample_evidence(data):
    method = data["method"]
    if method == "人工复算":
        if not all(useful(data[k]) for k in ("test", "observed", "expected")):
            raise ValueError("补齐验证步骤与两组复算结果")
        if normalized_key(data["observed"]) == normalized_key(data["expected"]):
            raise ValueError("复算结果相同，请找能区分方案的反例")
        return "人工记录，未自动验证"
    if method == "配对检查":
        if data["error_type"] != "样本错配":
            raise ValueError("配对检查适用于样本错配")
        a, b = (sample_pairs(data[k]) for k in ("left", "right"))
        if a.keys() != b.keys():
            raise ValueError("前后测 ID 集合不同")
        wrong = sum(y > x for x, y in zip(a.values(), b.values()))
        right = sum(b[k] > x for k, x in a.items())
        if wrong == right:
            raise ValueError("两种上升数相同，请调整合成反例")
        return f"按行相减有 {wrong} 个上升，按 ID 对齐有 {right} 个上升（共 {len(a)} 对）"
    if method == "分组泄漏检查":
        if data["error_type"] != "分组泄漏":
            raise ValueError("分组检查适用于分组泄漏")
        a, b, c, d = (sample_tokens(data[k]) for k in ("left", "right", "new_left", "new_right"))
        overlap = set(a) & set(b)
        if not overlap:
            raise ValueError("原始分组没有重叠对象")
        if Counter(a + b) != Counter(c + d):
            raise ValueError("修正前后各对象观测数必须一致")
        if set(c) & set(d):
            raise ValueError("修正后仍有跨组对象")
        return f"原分组有 {len(overlap)} 个重叠 ID，修正后 0 个，保留全部 {len(a+b)} 条观测"
    raise ValueError("请选择验证方法")


def sample_quality(data, same_python):
    issues = []
    if not all(data[k] for k in ("domain", "error_type", "origin")):
        issues.append("选择领域、错误类型和来源")
    if not useful(data["task"]):
        issues.append("补充独立题面与必要条件")
    a, b = data["wrong"], data["fixed"]
    if (
        not useful(a)
        or not useful(b)
        or normalized_key(a) == normalized_key(b)
        or same_python(a, b)
    ):
        issues.append("给出有实质差异的错解和修正")
    if not useful(data["cause"]) or normalized_key(data["cause"]) in map(normalized_key, (a, b)):
        issues.append("独立解释错误原因")
    evidence = ""
    try:
        evidence = sample_evidence(data)
    except ValueError as exc:
        issues.append(str(exc))
    return dict(score=100 - 20 * len(issues), issues=issues, evidence=evidence)


RUBRIC_OPS = ("rubric_save", "rubric_submit", "rubric_pass", "rubric_return", "rubric_reopen")
RUBRIC_LEVELS = ("否决项", "核心项", "规范项")
RUBRIC_BASES = ("领域建议", "方案差异", "题面约束", "复算证据", "新增要求")
RUBRIC_FIELDS = dict(
    criterion="通过条件", check="判定依据", counter="失败反例", alternative="可接受的等价解"
)


def rubric_items(raw, complete):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        raise ValueError("请保留 1–12 个评分项")
    result, seen = [], set()
    for i, item in enumerate(raw, 1):
        label = f"R{i} "
        if not isinstance(item, dict) or item.get("level") not in RUBRIC_LEVELS:
            raise ValueError(label + "请选择评分等级")
        if item.get("basis") not in RUBRIC_BASES:
            raise ValueError(label + "请选择规则来源")
        points = item.get("points")
        if type(points) is not int or not 0 <= points <= 100:
            raise ValueError(label + "分值应为 0–100 的整数")
        veto = item["level"] == "否决项"
        if veto and points:
            raise ValueError(label + "否决项不计分")
        if complete and not veto and not points:
            raise ValueError(label + "请设置正整数分值")
        row = dict(level=item["level"], basis=item["basis"], points=points)
        for key, name in RUBRIC_FIELDS.items():
            row[key] = sample_text(item.get(key, ""), label + name, 1000)
            if complete and not useful(row[key]):
                raise ValueError(label + "请补充" + name)
        identity = normalized_key(row["criterion"])
        if complete and identity in seen:
            raise ValueError(label + "通过条件重复")
        if complete and identity == normalized_key(row["counter"]):
            raise ValueError(label + "反例与通过条件相同")
        seen.add(identity)
        result.append(row)
    if complete:
        if not any(r["level"] == "核心项" for r in result):
            raise ValueError("至少保留一条核心项")
        if sum(r["points"] for r in result) != 100:
            raise ValueError("核心项和规范项的总分须为 100")
    return result


def rubric_request(req):
    wire = sample_request(req)
    op = wire["op"]
    scope = req.get("scope")
    if scope not in ("note", "sample"):
        raise ValueError("请选择评分细则的来源")
    wire["scope"] = scope
    if op in ("rubric_save", "rubric_submit"):
        wire["items"] = rubric_items(req.get("items"), op == "rubric_submit")
    elif op == "rubric_return":
        wire["reason"] = sample_text(req.get("reason"), "退回原因", 500)
        if not useful(wire["reason"]):
            raise ValueError("请说明退回原因")
    elif op == "rubric_pass":
        checks = req.get("checks")
        if (
            not isinstance(checks, list)
            or not 1 <= len(checks) <= 12
            or not all(c is True for c in checks)
            or req.get("approved") is not True
        ):
            raise ValueError("请逐条核对评分项，并确认来源与隐私")
        wire.update(checks=checks, approved=True)
    return wire
