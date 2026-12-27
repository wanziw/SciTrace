# How we checked the grading rules

[Back to SciTrace](../README.md) · [中文导览](zh-CN.md) · [BioEval-Harness](https://github.com/wanziw/BioEval-Harness)

These are observations from three research pilots on public material. The public app demonstrates the review workflow on fictional conversations. The pilots used additional orchestration and task-specific verification code outside the release. The summaries below preserve the method and its limits without redistributing source posts, data tables or agent transcripts.

## One reference changed the rubric

We selected 15 public questions with accepted answers, eight from Bioinformatics and seven from Cross Validated. Each question received two fresh Codex attempts without tools or search. We sealed both before exposing the accepted answer to the comparison step.

A model-assisted review proposed 45 criteria. Among the 30 responses, it classified eight as aligned, 20 as alternative approaches and two as conflicting. **Both conflicts involved the same question.** These labels describe the reviewer's first pass.

The dispute concerned which samples contributed to a reported mean. The [question by bli and the accepted answer by Devon Ryan](https://bioinformatics.stackexchange.com/questions/193/how-can-i-extract-normalized-read-count-values-from-deseq2-results/201) appeared in May 2017. We checked the [Bioconductor archive for DESeq2 1.16.1](https://bioconductor.org/packages/3.5/bioc/src/contrib/DESeq2_1.16.1.tar.gz), a version from that month.

In that version's ordinary analysis path, the calculation in `R/core.R` lines 1790–1795 uses the normalized count matrix across samples. The result construction in `R/results.R` reads the corresponding field. This supported both attempts on the narrow question of averaging scope. The original poster's exact software version and analysis object were unavailable.

| Review step | What changed |
| --- | --- |
| Initial criterion | Compare the all-sample mean with the reference-group mean. |
| Weakness | If both values coincide, the comparison cannot tell the interpretations apart. |
| Proposed revision | Require a case in which the candidate means differ, align the results by identifier and compare them. Alternatively, accept version-matched source evidence. |
| Limit | The check covers one implementation path. It leaves the rest of the answer open for review. |

The source check was selected by a person. The proposed change remained a draft. No historical grades were overwritten. The reviewer came from the same model family as the respondents. Public questions may also have been seen during pretraining.

## Same data, different definitions of importance

We used a [published freshwater-fish training task from DiscoveryBench](https://github.com/allenai/discoverybench/tree/c31fcf011e070f021a5f5b906896d0821f6880e8/discoverybench/real/train/evolution_freshwater_fish/) to ask what makes a predictor important. Three blind proposals chose the same set of predictors, so we report one distinct model specification alongside the published workflow.

After freezing the proposed predictor lists, a dedicated calculation fitted each linear regression with an intercept on the **same 460 complete records**. The outcome was `BAMM_speciation` and the predictor under review was `MBL_evol`.

| Specification | Predictors | Raw coefficient · rank | Standardized coefficient · rank | Drop in R² on removal · rank |
| --- | ---: | ---: | ---: | ---: |
| Published workflow | 10 | 0.82248 · 3rd | 0.96932 · 1st | 0.22729 · 1st |
| Model proposals | 15 | 0.51923 · 4th | 0.61193 · 1st | 0.04479 · 1st |

The two models ranked the predictor first by standardized coefficient magnitude and by the in-sample loss of explained variance when removed. The size of that loss depended on the other variables. Raw coefficients with different units do not establish a fair ranking.

A useful grading rule should ask which definition of importance the solver chose, what changed across specifications and what additional validation would be needed. The calculation does not establish causality or out-of-sample performance. This was a single training example, separate from official benchmark scoring.

## Scaling up question review

![Question, claim, evidence and three review outcomes](figures/verification.svg)

A separate public-question pilot first collected an attempt on each original question. A fresh authoring session could see the source material and available reference, but could not see that attempt. A new solver received the original material and extra deliverables, with the solution and rubric withheld. Both attempts were made without tools.

| Checkpoint | What the run recorded |
| --- | --- |
| Source material | 2,000 original questions. The authoring stage rejected 116 and one additional draft missed the depth threshold. |
| Paired review | 1,883 questions had both an original and a rewritten attempt. The two prompts asked for different deliverables. |
| Claim checks | Review identified local errors on 50 questions. It separately flagged 29 problematic grading references. Three questions were in both groups. |
| Repeat checks | 48 of the 50 received both planned retests. The same error recurred at least once on 17 and at both settings on four. |
| Decision impact | Six cases combined recurrence with a change to a research decision or design. |

Follow-up checks targeted selected claims. A reviewer could inspect a calculation, a counterexample or a source table. A repeated mistake only counted when it concerned the same claim. A timeout was recorded separately. An unresolved claim was left open.

**These counts cannot be used to estimate model accuracy.** Checks were selective, the source questions varied in completeness, and the original and rewritten tasks differed. The paired attempts are useful for finding claims worth testing further.

## What we would validate next

A proposed rubric change should be tested on answers that were not used to write it. The most informative cases include a correct alternative solution, a correct number reached by a faulty method and a justified refusal to draw a conclusion. We would track false acceptance and false rejection separately, alongside how often the evidence remains inconclusive.

For a runnable example of tool traces and field-level checks, see the [BioEval-Harness synthetic benchmark](https://github.com/wanziw/BioEval-Harness). The cases on this page remain research reports. No training dataset accompanies this release.
