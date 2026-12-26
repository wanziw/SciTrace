# SciTrace

**Turn a research correction into a test another scientist can run.**

SciTrace helps researchers review mistakes in AI-assisted analysis. Start with a local Codex or Antigravity conversation, or write a note from memory. Keep the evidence that changed your mind. If the correction is worth testing again, turn it into a self-contained question and a scoring rubric.

**科研纠错与评测工作台**　从日常排错中找出让你改变判断的证据。可以只留一张私人笔记，也可以把它整理成同行能独立作答、复核和评分的科研题。

[v0.4.1 demo](#try-the-demo) · [Worked example](#the-mean-was-right) · [Privacy](#what-leaves-your-machine) · [中文快速上手](#中文快速上手)

## The mean was right

An assistant reports that one sample improved. The script ran. The mean change matched an independent check. **Would you sign off?**

| Row | Before | After |
| --- | --- | --- |
| 1 | A = 2 | C = 13 |
| 2 | B = 6 | A = 3 |
| 3 | C = 10 | B = 5 |

<details>
<summary><strong>Check the result and see how to grade it</strong></summary>

Subtracting by row gives +11, −3 and −5. Matching by identity gives A +1, B −1 and C +3. **Two samples improved.** Both methods give a mean change of +1 because reordering the values preserves their sum.

| What to keep | What it looks like in this case |
| --- | --- |
| Private correction | The script treated row position as sample identity. |
| Question for a fresh solver | Given the two tables, report the change for each sample and the number of strictly positive changes. |
| Evidence for the reviewer | The IDs agree across visits, but the orders differ. The positive changes belong to A and C. |
| Scoring rule | Accept any method that preserves identity. Reorder either input and check that every per-ID change stays the same. |
| Counterexample | A solution that checks only the mean passes even with the wrong pairs. |

The example is synthetic. It tests a specific failure mode. Its difficulty for any model remains unmeasured.

</details>

## Try the demo

From the repository root, use Python 3.9+ with SQLite and a modern browser. The interface is in Chinese. The demo uses only the standard library and two fictional conversations in memory. No model key, SSH account or agent installation is required.

```sh
python3 -I -B scitrace.py --demo
```

1. **Reproduce** — Select **配对分析 → 复算示例**. Compare the two counts above. The second card checks whether a donor appears in both training and test sets.
2. **Review** — Choose **编辑审核**, check the two approaches and replace the evidence with your own calculation. Select **确认并存入内存**.
3. **Author** — Open **纠错样本 → 开始制题**. Inspect the prefilled synthetic example. Separate the solver's question from the correction and review evidence.
4. **Grade** — Select **提交内审 → 开始内审**. Review each check before approving. Under **纠错样本 · Rubric**, select **生成 Rubric**. Edit the criteria, counterexamples, alternatives and weights.

Stop the server with Ctrl+C to discard the demo session. Run the tests separately with `python3 -I -B -m unittest discover -s tests -q`.

## From a trace to a task

```mermaid
flowchart LR
    T[Local traces] --> I[Candidate inbox]
    I -->|Review| N[Private note]
    M[Manual entry] --> N
    N -->|Optional| Q[Independent question]
    Q --> R[Reference and evidence]
    R --> G[Reviewed rubric]
```

A useful correction records **what was known, what went wrong, what changed and how someone else can check it**. Saving the note is a useful stopping point. When writing an evaluation, keep later findings out of the initial question. A reviewer should be able to accept another valid solution.

| Available in this checkout | Where to look |
| --- | --- |
| Read-only JSONL scanning, candidate detection and review | [Trace readers](scitrace_traces.py) · [Detection rules](scitrace_detect.py) |
| Private notes, diffs, revisions and internal review | [App](scitrace.py) · [Notebook](scitrace_store.py) |
| Paired observations, donor overlap and sample checks | [Quality checks](scitrace_quality.py) · [Synthetic demo](scitrace_demo.py) |
| Editable scoring criteria and optional model-assisted drafts | [Rubrics](scitrace_rubric.py) · [Model requests](scitrace_model.py) |

**Under development outside this checkout.** We are testing how to replay decisions across sessions, verify numerical answers and distinguish a genuine correction from a change of goal. Training-format previews are experimental. This repository ships a review tool. It contains no private research corpus, trained weights or model leaderboard.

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

## 中文快速上手

在仓库根目录运行 `python3 -I -B scitrace.py --demo`。先点 **配对分析 → 复算示例**。为什么两种算法的平均变化都是 +1，上升样本数却不同？

在 **编辑审核** 中写下自己的复算依据，确认存入内存。进入 **纠错样本 → 开始制题**，检查题面有没有提前说出答案，再提交内审。通过后生成 Rubric，写清哪些证据能推翻原判断，哪些不同解法同样得分。

想试自己的对话，可用 `python3 -I -B scitrace.py --memory --traces`。扫描和候选审核在本机进行，关闭服务后临时笔记清空。只做个人复盘也可以。录入前请检查隐私，使用远端存储或调用模型前请确认接收方及发送内容。
