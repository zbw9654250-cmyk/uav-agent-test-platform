# Benchmark and evaluation

The repository publishes the public part of the Mixed120 benchmark. The benchmark is a synthetic UAV G3 ground-test dataset for fault diagnosis.

## Dataset split

Mixed120 has 120 cases. The historical single-fault split includes 12 normal controls and 48 single-fault cases (12 each for bias, jam, saturation and travel gain loss). The multiple-fault group has 60 cases, split into sequential distinct faults, repeated faults, and simultaneous two-fault cases.

The public package includes task JSON files and observation CSV files. The manifest records relative paths and SHA-256 hashes. Truth labels, truth event intervals, and evaluator-only run records stay outside the repository.

## Evaluation design

The benchmark compares two input conditions. `RAW64_RAG` uses 64 uniformly sampled public observations with the frozen public RAG snapshot. `T2_RAG` uses structured tool input with the same RAG snapshot. The case set therefore produces 240 case-condition cells.

The recorded ablation contains eight arms and 960 records. The evaluator checks report schema, public references, terminal workflow state, tool budget, strict replay success, single-fault classification, and multiple-fault event detection.

## Frozen public evaluation

All 960 records passed completion, schema, report, and public reference checks. The highest recorded single-fault accuracy is 0.65. Multiple-fault event F1 is 0 for every recorded arm. Completion and schema checks measure workflow integrity. They do not establish correct fault localization.

The aggregate result in the repository is [aggregate_summary.json](../benchmark/mixed120/results/aggregate_summary.json). It contains no per-case truth or model output.

## Research evaluations

The following figures summarize separate research runs. The public aggregate above covers only the frozen evaluation. It cannot reproduce these figures. Per-case labels and run logs remain with the evaluator.

### Model selection on 116 online simulation tasks

The [SFT split](../sft/README.md) contains 25,789 examples grouped by task. The online suite scores complete tasks. The dataset stores historical references for held-out tasks. The GLM selection runs below include live simulation completion and trajectory checks. Reading a stored trace alone cannot reproduce those runs. The six-model study compared the base and three adapter checkpoints for each model. For GLM-4-32B the selected adapter was the step-5,500 checkpoint.

| GLM-4-32B | Strict successes | Mean score across five roles | Diagnosis macro F1 |
| --- | ---: | ---: | ---: |
| Base | 80/116 (68.97%) | 93.32% | 94.77% |
| QLoRA | 110/116 (94.83%) | 98.95% | 94.77% |

A task can fail verification with a correct diagnosis. The unchanged diagnosis score limits the conclusion to workflow improvement on the selection set. In a separate orchestration comparison, the staged Qwen3-4B workflow also reached 110/116 strict successes and a composite precision score of 97.26%. The composite score has a different definition from the five-role mean.

### Windowed diagnosis on Mixed120

The later V5R Safe study summarized observations by time window and passed candidates, evidence, counterevidence and constraints between stages. It used different inputs and prompts from the frozen RAW64/T2 study.

| Configuration | Strict successes | Diagnosis macro F1 | Event micro F1 | Multi-fault recall |
| --- | ---: | ---: | ---: | ---: |
| Combined windows and handoffs (B0_AB) | 70/120 | 61.17% | 77.81% | 74.17% |

Strict success counts complete cases. Diagnosis macro F1 averages the per-class F1 scores for the primary case label. Event micro F1 pools detections over **all 120 cases**. There were 128 matches, 33 false positives and 40 missed events, giving 256 / (256 + 33 + 40) = 77.81%. Multi-fault recall uses **only the 60 multi-fault cases**, with 89 of 120 true events detected (74.17%). Prompt differences limit attribution to an individual component. A controlled comparison should keep prompts, tool budgets and candidate generation fixed.

## Commands

```bash
python scripts/verify_mixed120.py benchmark/mixed120
python -m unittest discover -s tests -v
```

Maintainers with access to the evaluator environment can rebuild the public package with `scripts/prepare_mixed120.py`. The source manifest and private truth directory are intentionally not part of the release repository.
