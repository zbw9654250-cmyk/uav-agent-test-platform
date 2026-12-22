# Mixed120 benchmark

Mixed120 is a synthetic benchmark for UAV G3 ground-test fault diagnosis. It uses public test plans, synthetic encoder observations, and a frozen public RAG snapshot. The evaluator keeps the fault truth and per-case model reports outside the public package.

## Dataset

The benchmark has 120 cases.

| Group | Cases | Details |
| --- | ---: | --- |
| Normal and single fault | 60 | 12 normal, 12 bias, 12 jam, 12 saturation, and 12 travel gain loss |
| Multiple faults | 60 | 20 sequential distinct cases, 20 repeated-fault cases, and 20 simultaneous two-fault cases |

Each case has a JSON test plan and a CSV observation file. The two input conditions use the same frozen public RAG snapshot.

| Condition | Input |
| --- | --- |
| `RAW64_RAG` | 64 uniformly sampled public observations and the public RAG snapshot |
| `T2_RAG` | Structured tool input and the same public RAG snapshot |

The benchmark contains 120 cases and 240 case-condition evaluation cells. The 240 cells are not 240 independent cases.

## Package layout

```text
benchmark/mixed120/
├── manifest.public.json
├── public/cases/<case_id>/task.json
├── public/cases/<case_id>/observations.csv
├── public/rag_snapshot.json
├── results/aggregate_summary.json
└── README.md
```

The public manifest contains relative paths and SHA-256 hashes. The included RAG snapshot contains only public diagnostic rules and tool contracts. The manifest does not contain truth paths, fault labels, event counts, model prompts, or per-case reports.

## Verify the package

Run the following command from the repository root.

```bash
python scripts/verify_mixed120.py benchmark/mixed120
```

The command checks the 120 case count, task schemas, CSV headers, relative paths, RAG snapshot, and file hashes.

## Rebuild the package

The source manifest and evaluator-only truth remain outside the release repository. A maintainer with access to them can rebuild the public package.

```bash
python scripts/prepare_mixed120.py \
  --source-manifest /path/to/mixed120_ablation_full_manifest_v2.json \
  --aggregate-report /path/to/CONTENT2_MIXED120_ABLATION_FINAL_20261109.json \
  --rag-snapshot /path/to/rag_snapshot_v2i.json \
  --output-dir benchmark/mixed120 \
  --clean
```

The script copies only `task.json`, `observations.csv`, and the public RAG snapshot. It never copies the evaluator truth directory.

## Evaluation record

This section describes the frozen public evaluation. The [evaluation guide](../../docs/benchmark.md) separately reports a later windowed diagnosis study on Mixed120.

The frozen evaluation contains 960 records. It covers eight ablation arms with 120 records per arm. The public aggregate summary reports schema validity, completed runs, public reference checks, strict success, single-fault classification, and multi-fault event metrics.

The released aggregate result has valid schemas and references for all 960 records. The best single-fault accuracy in the recorded arms is 0.65. Multi-fault event F1 is 0 for every arm in this frozen run. The workflow completed, but these arms did not recover multi-fault events.

### Reading the later results

The windowed V5R Safe study used a different diagnosis pipeline. Its B0_AB configuration recorded the following counts. These figures are research summaries and are outside the frozen aggregate.

| Metric | Unit | Count |
| --- | --- | ---: |
| Strict task success | Complete cases | 70 of 120 |
| Event micro F1 | Pooled events across all cases | 128 matches, 33 false positives, 40 misses (77.81% F1) |
| Multi-fault recall | Events in 60 multi-fault cases | 89 of 120 (74.17%) |

The two denominators of 120 refer to different things: the number of tasks in the whole set and the number of events in the multi-fault subset.

## Data boundary

The public package is suitable for checking input loading, replay preparation, schema validation, and benchmark client code. A complete truth-based score requires the evaluator-only truth files and the frozen evaluation protocol. The benchmark is an evaluation set, not a training set.
