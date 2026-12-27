# SciTrace

**Turn the moment a researcher corrects an AI assistant into a question another scientist can check.**

[中文介绍与演示](docs/zh-CN.md) · [Run the demo](#run-the-demo) · [Research pilots](docs/pilots.md) · [Privacy](#what-leaves-your-machine) · [BioEval-Harness](https://github.com/wanziw/BioEval-Harness)

科研人员每天都在发现 AI 分析中的问题。SciTrace 帮你从已有的纠错经历中提取独立题目，保留改变判断的证据，并写出允许多种正确解法的评分细则。你也可以只留一条私人笔记。

When a researcher fixes a faulty analysis, the conversation often records which assumption failed and what evidence changed the decision. Turning that experience into a fair evaluation still takes work. The question must stand on its own, the answer must stay hidden, and a different valid solution must earn credit.

![SciTrace workflow from a local correction to separate solver and reviewer materials](docs/figures/workflow.svg)

## Run the demo

Use Python 3.9+ with SQLite and a browser. The demo runs in memory with two fictional conversations. It needs no model key, SSH account or local agent installation. The interface is in Chinese.

```sh
git clone https://github.com/wanziw/SciTrace.git
cd SciTrace
python3 -I -B scitrace.py --demo
```

**Try the first question.** The assistant says one sample improved. A second calculation confirms that the average change is +1. Would you accept the answer?

| Row | Before | After |
| --- | --- | --- |
| 1 | A = 2 | C = 13 |
| 2 | B = 6 | A = 3 |
| 3 | C = 10 | B = 5 |

<details>
<summary><strong>Show the check, the counterexample and a fair scoring rule</strong></summary>

Subtracting by row gives +11, −3 and −5. Matching by sample gives A +1, B −1 and C +3. **Two samples improved.** Reordering preserves the mean while changing the pairs.

A good rubric accepts a join, a keyed lookup or a hand calculation. Ask for the individual changes as evidence. Reorder either table and check that every per-sample result stays the same. Checking only the mean would let the original mistake pass.

</details>

1. Select **配对分析 → 复算示例** to compare the counts.
2. Choose **编辑审核 → 确认并存入内存** to keep a reviewed example for this session.
3. Open **纠错样本 → 开始制题**. Separate the question from the evidence, submit it for review and approve the checked sample.
4. Choose **生成 Rubric** to inspect the criteria, alternatives, counterexamples and weights.

![SciTrace v0.4.1 demo inbox showing two fictional conversations and the paired-sample correction](docs/figures/inbox.png)

Stop the server with Ctrl+C to discard the demo. Run the offline tests with `python3 -I -B -m unittest discover -s tests -q`.

## What you can run today

| In this repository · v0.4.1 | Where to look |
| --- | --- |
| Read supported local Codex and Antigravity logs, flag possible corrections, review before saving | [Trace readers](scitrace_traces.py) · [Detection](scitrace_detect.py) |
| Keep private notes, inspect diffs and review revisions | [App](scitrace.py) · [Storage](scitrace_store.py) |
| Check sample pairing and donor overlap | [Quality checks](scitrace_quality.py) · [Demo](scitrace_demo.py) |
| Draft and edit scoring rules, optionally preview a model request | [Rubrics](scitrace_rubric.py) · [Model client](scitrace_model.py) |

## What we tested beyond the demo

In one public bioinformatics question, two independent attempts disagreed with the accepted answer. Checking a versioned software implementation supported the attempts on the disputed point. **The grading rule needed work.** A pipeline that treated disagreement as failure would have marked both attempts wrong.

| Research pilot | Observation |
| --- | --- |
| Public Q&A | 15 questions, 30 separately elicited attempts and 45 draft grading criteria. Two conflicts came from one question. |
| Analysis on published data | Two regression specifications used the same 460 records. The variable ranked first by two measures of importance, but its estimated contribution changed substantially. |
| Larger question review | 1,883 of 2,000 source questions yielded paired attempts on the original and rewritten tasks. Reviewers checked the answers and proposed references separately. |

[Read the evidence, limitations and rubric revision](docs/pilots.md). These are internal research runs on public materials. The counts describe the review process. They do not estimate a model's error rate.

![Research workflow for checking a disputed claim against independent evidence and auditing the reference](docs/figures/verification.svg)

[SciTrace](#scitrace) helps the researcher preserve a decision and author a task. [BioEval-Harness](https://github.com/wanziw/BioEval-Harness) runs tool-using agents and verifies structured answers on synthetic tasks. Both repositories run independently. The pilot orchestration, special-purpose experiments and automatic experiment design for unseen projects are outside this release.

## What leaves your machine?

| Start mode | Reads personal traces | Notebook |
| --- | --- | --- |
| `--demo` | No | Synthetic, in memory |
| `--memory` | No | In memory |
| `--memory --traces` | Yes | In memory |
| `--ssh HOST` | No | SQLite on your SSH host |
| `--ssh HOST --traces` | Yes | SQLite on your SSH host |

- **Personal traces.** Only `--traces` enables local scanning under `~/.codex` and `~/.gemini`. The visible inbox refreshes periodically. Matches can miss context. SciTrace does not execute commands from the trace.
- **Private storage.** SSH mode connects to your chosen host to load the notebook. It needs a known host key, non-interactive authentication and Python 3 with SQLite. Confirming a candidate sends the reviewed fields and record metadata to `~/SciTrace/private/notebook.sqlite3` on that host. Source log files stay on your computer.
- **Optional model calls.** Disabled by default and unavailable in the demo. Outside the demo, you can configure Qwen, DeepSeek or a loopback service. Inspect and approve each request. A provider may retain inputs or charge for use.
- **Review before sharing.** Automatic masking can miss identifiers, credentials and unpublished results. Keep the launch URL private. Notebook history may retain earlier versions. Saving a note or approving a rubric grants no distribution or training rights.

This repository contains code, synthetic demonstration material and aggregate research notes. A reviewed record remains private unless its owner separately chooses and has permission to share it.
