# Benchmark and evaluation

The repository publishes the public part of the Mixed120 benchmark. The benchmark is a synthetic UAV G3 ground-test dataset for fault diagnosis.

## Dataset split

Mixed120 has 120 cases. The single-fault group has 60 cases, with 12 cases for each of five labels. The multiple-fault group has 60 cases, split into sequential distinct faults, repeated faults, and simultaneous two-fault cases.

The public package includes task JSON files and observation CSV files. The manifest records relative paths and SHA-256 hashes. Truth labels, truth event intervals, and evaluator-only run records stay outside the repository.

## Evaluation design

The benchmark compares two input conditions. `RAW64_RAG` uses 64 uniformly sampled public observations with the frozen public RAG snapshot. `T2_RAG` uses structured tool input with the same RAG snapshot. The case set therefore produces 240 case-condition cells.

The recorded ablation contains eight arms and 960 records. The evaluator checks report schema, public references, terminal workflow state, tool budget, strict replay success, single-fault classification, and multiple-fault event detection.

## Current result

All 960 records passed completion, schema, report, and public reference checks. The highest recorded single-fault accuracy is 0.65. Multiple-fault event F1 is 0 for every recorded arm. The project therefore reports the benchmark and workflow as complete, while multiple-fault diagnosis remains an open engineering problem.

The aggregate result in the repository is [aggregate_summary.json](../benchmark/mixed120/results/aggregate_summary.json). It contains no per-case truth or model output.

## Commands

```bash
python scripts/verify_mixed120.py benchmark/mixed120
python -m unittest discover -s tests -v
```

Maintainers with access to the evaluator environment can rebuild the public package with `scripts/prepare_mixed120.py`. The source manifest and private truth directory are intentionally not part of the release repository.
