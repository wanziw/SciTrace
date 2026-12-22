"""Offline rubric proposals. Compare text and Python syntax without running it."""

import ast
import difflib
import re
from os.path import commonprefix

from scitrace_quality import (
    normalized_key,
    sample_data,
    sample_evidence,
    sample_text,
    rubric_items,
)


def excerpt(text, limit=140):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def changed_lines(a, b):
    # Line order matters for operations such as split and fit. Include moved lines.
    left, right = a.splitlines(), b.splitlines()
    matcher = difflib.SequenceMatcher(None, left, right)
    removed, added = [], []
    for tag, i, j, k, end in matcher.get_opcodes():
        if tag != "equal":
            removed.extend(left[i:j])
            added.extend(right[k:end])
    old, new = "\n".join(removed), "\n".join(added)
    if old and new and old != new:
        # Keep enough context to read a change buried in a long sentence.
        offset = len(commonprefix((old, new))) - 40
        if offset > 0:
            old, new = "…" + old[offset:], "…" + new[offset:]
    return old, new


def parameters(text):
    """Only compare named arguments of unambiguous, single calls."""
    if len(text) > 8000 or text.count("\n") > 150:
        return {}
    try:
        tree = ast.parse(text)
        calls = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                calls[name] = (
                    None
                    if name in calls
                    else {kw.arg: ast.unparse(kw.value) for kw in node.keywords if kw.arg}
                )
        return {k: v for k, v in calls.items() if v}
    except (SyntaxError, RecursionError, ValueError, OverflowError, AttributeError):
        return {}


def parameter_change(a, b):
    old, new = parameters(a), parameters(b)
    changes = []
    for name, params in new.items():
        for key, value in params.items():
            if key in old.get(name, {}) and old[name][key] != value:
                changes.append(
                    f"{excerpt(name,36)} 的 {excerpt(key,32)} 从 {excerpt(old[name][key],32)} 改为 {excerpt(value,32)}"
                )
                if len(changes) == 4:
                    return "，".join(changes)
    return "，".join(changes)


# A domain rule describes the invariant, a probe, a failing variant and alternatives.
PROBES = {
    "样本错配": (
        "同一对象的观测按唯一标识一一配对，输入行序不影响对应关系。",
        "打乱一侧行序，按 ID 逐一核对配对和差值，另查重复及缺失 ID。",
        "两侧行序不同仍按位置相减，均值相同但对象差值错误。",
        "按键关联、按索引重排或显式构造 ID 映射均可。",
    ),
    "分组泄漏": (
        "同一对象的所有观测只属于一个集合，训练与测试的对象交集为空。",
        "用含重复对象的输入，分别提取训练和测试对象 ID，检查交集。",
        "按行随机划分，重复对象同时出现在训练和测试中。",
        "按对象分组留出、分组交叉验证或预先指定互斥对象集合均可。",
    ),
    "特征泄漏": (
        "先确定数据划分，特征选择器只在训练集上拟合，测试数据不能影响训练侧选择。",
        "核查拟合输入，固定训练集仅改变测试侧数值，所选训练特征及投影应保持不变。",
        "先在全量数据选特征再切分，测试侧的高方差特征进入训练选择结果。",
        "每折独立拟合的流水线或显式拆分后仅在训练侧拟合均可。",
    ),
    "多重比较": (
        "按题设定义检验族和错误率，结论使用相应校正后的判据。",
        "构造原始与校正后显著性不同的例子，独立复算校正结果并核对拒绝集合。",
        "对一族检验逐个按未校正的阈值宣布显著。",
        "可直接计算或调用等价实现，检验族、校正方法和阈值须满足题意。",
    ),
    "重复测量": (
        "同一对象的重复观测保持关联，推断时正确区分观测数与独立单位数。",
        "加入同一对象的重复测量，核查独立单位数及相关性处理。",
        "把同一对象的多次测量全部当作独立样本。",
        "符合目标估计量和设计假设的对象级汇总或相关性建模均可。",
    ),
    "统计检验误用": (
        "检验的零假设、分析单位及独立性假设与题设的设计一致。",
        "列出假设和独立单位，在小例子上复核统计量及决策方向。",
        "仅凭检验能返回数值就采用结果，忽略样本间的依赖关系。",
        "满足同一假设并对同一目标作出有效推断的其他检验也可接受。",
    ),
    "混杂因素": (
        "按题设识别并控制会同时影响解释变量和结局的混杂因素。",
        "构造分层构成不同的两组，比较层内效应与总体估计，核对调整依据。",
        "只报告组间粗差异，将构成差异解释为目标因素的效应。",
        "只要目标量和适用假设一致，可采用分层或适当的调整模型。",
    ),
    "归一化错误": (
        "归一化的作用维度、参考量和输出尺度与题意一致。",
        "用行列和明显不同的矩阵手算一行一列，核对分母与输出。",
        "将行与列的参考量互换，形状不变但结果尺度错误。",
        "显式计算与等价的库函数均可，核对同一维度及数值容差。",
    ),
    "结果误读": (
        "结论的方向、适用范围和不确定性均有结果与研究设计支持。",
        "逐项将结论对照估计量、参照组和不确定性，检查有无过度推断。",
        "换了参照组仍沿用原方向，或将观察到的相关性直接解释为因果。",
        "用表格、图或文字表达均可，须保留方向、范围和限制。",
    ),
}


def infer_type(wrong, fixed):
    # Only infer a domain for notes. Structured samples carry the author's label.
    if re.search(
        r"highly_variable_genes|selectkbest|特征选择|筛选特征|高变基因", wrong + fixed, re.I
    ) and re.search(r"split|train|训练|切分|划分", fixed, re.I):
        return "特征泄漏"
    if re.search(
        r"group(?:kfold|shuffle|s\s*=)|isdisjoint|按(?:供体|对象|患者|组).{0,24}划分|按组切分",
        fixed,
        re.I,
    ):
        return "分组泄漏"
    if re.search(r"reindex\(|按.{0,20}(?:id|标识).{0,12}(?:对齐|配对)|by id", fixed, re.I):
        return "样本错配"
    if re.search(r"multipletests|p\.adjust|benjamini|bonferroni|多重校正", fixed, re.I):
        return "多重比较"
    if re.search(r"ttest_rel|wilcoxon|配对检验|配对\s*t\s*检验", fixed, re.I):
        return "统计检验误用"
    if re.search(r"mixedlm|混合效应|重复测量", fixed, re.I):
        return "重复测量"
    if re.search(r"按(?:行|列).{0,10}归一化", fixed):
        return "归一化错误"
    if re.search(r"控制混杂|调整混杂|校正混杂", fixed):
        return "混杂因素"
    if re.search(r"不能推断因果|不能证明因果|相关不等于因果", fixed):
        return "结果误读"
    return ""


def rule(level, points, basis, criterion, check, counter, alternative):
    return dict(
        level=level,
        points=points,
        basis=basis,
        criterion=criterion,
        check=check,
        counter=counter,
        alternative=alternative,
    )


def generate(req):
    scope = req.get("scope")
    raw = req.get("source")
    if not isinstance(raw, dict) or scope not in ("sample", "note"):
        raise ValueError("请选择评分来源")
    method = ""
    if scope == "sample":
        data = sample_data(raw)
        wrong, fixed, cause = (data[k] for k in ("wrong", "fixed", "cause"))
        evidence = sample_evidence(data)
        kind, method = data["error_type"], data["method"]
        if method == "人工复算":
            evidence = f'{excerpt(data["test"])}。错误结果「{excerpt(data["observed"])}」，预期「{excerpt(data["expected"])}」'
    else:
        wrong, fixed, cause, evidence = (
            sample_text(raw.get(k), label, limit)
            for k, label, limit in (
                ("before", "AI 原方案", 32000),
                ("after", "修正方案", 32000),
                ("reason", "错误原因", 4000),
                ("evidence", "验证证据", 4000),
            )
        )
        kind = infer_type(wrong, fixed)
    if not all((wrong, fixed, cause, evidence)) or normalized_key(wrong) == normalized_key(fixed):
        raise ValueError("请先核对两版方案、归因和验证证据")
    if "AI 回复摘录" in evidence:
        evidence = "原记录仅有待核实的模型回复，请独立复算后判定。"
    removed, added = changed_lines(wrong, fixed)
    old, new = excerpt(removed or wrong), excerpt(added or fixed)
    delta = parameter_change(wrong, fixed)
    moved = removed == added and bool(added)
    if moved:
        old, new = excerpt(wrong), excerpt(fixed)
    if delta:
        focus = delta
    elif not added:
        focus = f"移除「{old}」"
    elif not removed:
        focus = f"新增「{new}」"
    else:
        focus = ("调整顺序 · " if moved else "") + f"「{old}」→「{new}」"
    probe = PROBES.get(kind)
    items = []
    if probe:
        items.append(rule("否决项", 0, "领域建议", *probe))
    basis = "方案差异"
    if kind == "特征泄漏":
        basis = "领域建议"
        core = (
            "测试集与训练集使用相同的有序特征标识，且各列数值对应正确。",
            "打乱测试列顺序，按训练特征 ID 逐列核对投影结果。",
            "测试集自行重选特征，或按原列位置误取不同特征。",
            "名称索引、映射重排或复用已拟合的变换器均可。",
        )
    elif kind == "分组泄漏" and (scope == "note" or method == "分组泄漏检查"):
        basis = "领域建议" if scope == "note" else "复算证据"
        core = (
            "两组均非空，保留每个对象的全部观测，不能通过删行消除交集。",
            "核对划分前后逐对象观测次数和总数，另查每行是否恰好分配一次。",
            "将跨组对象从测试集直接删除，交集为零但观测丢失。",
            "允许不同的互斥划分，无需复刻示例的具体分组。",
        )
    elif kind == "样本错配" and (
        method == "配对检查" or (scope == "note" and re.search(r">\s*0\s*\)\.sum|上升数", fixed))
    ):
        basis = "方案差异" if scope == "note" else "复算证据"
        core = (
            "逐对象计算后测减前测，只统计差值严格大于零的对象。",
            "以 ID 为键独立手算，并加入前后值相等的对象核对边界。",
            "用大于等于零统计上升，把未变化对象也计入。",
            "逐条循环或向量化比较均可，差值方向和计数一致即可。",
        )
    elif delta and re.search(r" 的 axis 从 [01] 改为 [01]", delta):
        core = (
            f"按目标维度计算，确保每个输出都对应正确的输入行或列（{delta}）。",
            "构造 2 行 3 列、行列统计量不同的矩阵，独立核对输出形状和逐项结果。",
            f"沿用「{old}」的维度，检查是否混淆行和列。",
            "可先转置再计算，或显式遍历目标维度，结果及标签对应关系须一致。",
        )
    elif delta:
        core = (
            f"参数设置应实现修正所需的计算语义（{delta}）。",
            "构造能区分两种设置的输入，手算并核对中间量、输出形状与数值。",
            f"沿用「{old}」，复查是否出现「{excerpt(cause)}」。",
            "可用不同的调用方式或直接计算，须与所需参数语义及独立复算结果一致。",
        )
    else:
        core = (
            (
                f"满足修正所体现的约束「{new}」，避免「{excerpt(cause)}」。"
                if added
                else f"排除「{old}」所导致的错误「{excerpt(cause)}」。"
            ),
            "用同一输入独立复算，核对关键中间量与最终结果。",
            (
                f"复用原方案中的「{old}」，检查能否重现原错误。"
                if removed
                else f"省略「{new}」，检查能否重现原错误。"
            ),
            "可更换算法或接口，须满足相同前提、关键约束及复算结果。",
        )
    items.append(
        rule(
            "核心项",
            80,
            basis,
            core[0],
            core[1]
            + "\n差异线索 · "
            + excerpt(focus, 260)
            + "\n对照记录 · "
            + excerpt(evidence, 460),
            *core[2:],
        )
    )
    items.append(
        rule(
            "规范项",
            20,
            "新增要求",
            "给出可复算的输入、配置与关键步骤，说明允许的数值误差。",
            "固定输入与配置重复计算，比较关键结果。涉及随机性时记录种子或复现实验条件。",
            "缺少影响结论的参数，导致相同输入无法复现报告结果。",
            "确定性方法可直接复算，无需额外设置随机种子。",
        )
    )
    return dict(items=rubric_items(items, True), focus=focus, kind=kind if probe else "通用差异")
