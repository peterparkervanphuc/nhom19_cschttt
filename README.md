# ProcessTransformer

### Explaining next-activity predictions through attention

An independent PyTorch implementation of the research pipeline in **Explaining Transformer-Based Next Activity Prediction by Using Attention Scores**. The project connects event-log preprocessing, next-activity prediction, three attention studies, and the Backward Explainer (BE) and Attention Exploration (AE) algorithms.

A local Streamlit application lets you inspect a test prefix, run checkpoint inference, explore attention, and compare input masking with attention masking.

[Research paper](https://doi.org/10.1007/s44311-025-00018-4) · [Author implementation](https://github.com/mkaep/transformer-explainability) · [Quick start](#quick-start) · [Interactive demo](#interactive-demo) · [Research pipeline](#research-pipeline)

![Model Explorer showing checkpoint inference on a Helpdesk test prefix](assets/readme/model-explorer.png)

*Model Explorer on Helpdesk. The interface shows the observed sequence, next-activity probabilities, and the actual target.*

## Research pipeline

| Component | Question | Output |
| --- | --- | --- |
| **Next-activity prediction** | What activity follows the observed prefix? | Class probabilities and predictive metrics |
| **E1 · Feature correlation** | Does attention rank activities similarly to input perturbations? | Kendall rank correlation and valid-observation counts |
| **E2 · Attention parameter manipulation** | How do attention and predictions vary across seeds and attention configurations? | Attention JSD and prediction TVD |
| **E3 · Attention score masking** | How do input masking and attention masking differ on a fixed model? | Prediction TVD by prefix and occurrence |
| **BE · Backward Explainer** | Which attention-selected activities explain likely next activities? | Aggregated explanation graph with shortcut pruning |
| **AE · Attention Exploration** | Which relations survive subset-based masking interventions? | Graphs from signed relevance scores and two masking scenarios |
| **Evaluation** | How faithful, stable, and compact are the explanations? | Predictive metrics and nine explanation outputs |

~~~mermaid
flowchart LR
    A["Event log"] --> B["Case split and preprocessing"]
    B --> C["ProcessTransformer"]
    C --> D["Predictive evaluation"]
    C --> E["Attention studies · E1 / E2 / E3"]
    C --> F["BE / AE explanation graphs"]
    F --> G["Explanation evaluation"]
    E --> H["Checksummed results"]
    D --> H
    G --> H
~~~

### Model architecture

![ProcessTransformer encoder, masked pooling and classification head, reconstructed from this repository](assets/readme/architecture.png)

The default implementation uses activity and positional embeddings of width **36**, **four attention heads of width 9**, a feed-forward hidden width of **64**, and dropout **0.1**. The classification head reads the masked mean of the encoder outputs. The model exposes both raw and effective attention tensors for controlled interventions.

The diagram follows [model/transformer.py](src/nhom19_process_xai/model/transformer.py). Per-head dimensions and intervention choices require alignment when comparing against the author's implementation. The repository includes both post-softmax (`E3-PAPER`) and pre-softmax (`E3-AUTHOR`) masking profiles.

## Quick start

The documented local setup uses **Windows x64, Python 3.11, and PyTorch 2.6 CPU**. Run commands from the repository root. The demo has a separate environment.

### 1. Install the research environment

~~~powershell
git clone https://github.com/peterparkervanphuc/nhom19_cschttt.git
cd nhom19_cschttt

py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install --extra-index-url https://download.pytorch.org/whl/cpu --require-hashes -r requirements-cpu.lock
.venv\Scripts\python.exe -m pip install --no-deps -e .
~~~

If `py` is unavailable, use the path to your Python 3.11 executable for the environment-creation command. The CPU lockfile pins dependency versions and package hashes.

### 2. Run the included fixture

~~~powershell
.venv\Scripts\python.exe -m nhom19_process_xai pipeline --dataset-config configs/fixture/dataset.json --training-config configs/fixture/training.json --output artifacts/fixture-run
~~~

This runs preprocessing, training, prediction, E1–E3, BE/AE, evaluation, and graph export on the included five-case software fixture. Inspect the generated files under `artifacts/fixture-run/`.

The fixture checks the software workflow. Research comparisons use the configured event logs and their recorded experimental settings.

## Interactive demo

![Attention Lab comparing prediction distributions under masking](assets/readme/attention-lab.png)

*Attention Lab showing a head-specific heatmap for the selected test prefix. Additional controls compare the prediction distributions under masking.*

~~~powershell
py -3.11 -m venv .venv-demo
.venv-demo\Scripts\python.exe -m pip install -r demo/requirements.txt
.\demo\run.cmd
~~~

Open **http://127.0.0.1:8501**. The interface is in Vietnamese.

| Page | What you can explore | Required local files |
| --- | --- | --- |
| **Tổng quan / Kiến trúc** | Conceptual information flow and the six-stage architecture explorer | Included application assets |
| **Mô hình** | Test cases, prefix lengths, top predictions, and actual next activity | Prepared dataset and matching checkpoint |
| **Giải thích** | Attention heads, input masking, attention masking, and TVD | Prepared dataset and matching checkpoint |
| **Dẫn giải** | Recorded examples with a step-by-step walkthrough | Included `demo/examples.json` |
| **Kết quả** | Exported research tables and descriptive comparisons | Local report tables |

Live inference expects these matching files:

~~~text
data/processed/<dataset>.json
artifacts/<dataset>/base/checkpoint.pt
~~~

For example, the Helpdesk dataset identifier used by the demo is `helpdesk-v1`. The results page reads `reports/final-academic-v6.1-style/tables/`.

**A fresh clone includes the fixture, application code, and recorded walkthrough examples.** Research datasets, trained checkpoints, experiment ledgers, and report tables are maintained locally and excluded from Git. To use live inference, prepare the corresponding dataset and train or restore its compatible checkpoint.

The opening animation illustrates information flow conceptually. Attention heatmaps in the live workspace use checkpoint outputs.

## Data and experimental scope

Dataset definitions in [configs/datasets/](configs/datasets/) record source locations, preprocessing inputs, and expected identities. They cover BPIC12 and its filtered variants, BPIC13, Helpdesk, Sepsis, and four synthetic process logs.

- Keep raw logs under the paths specified by the dataset configurations.
- Preserve the configured case splits and target convention when reproducing a run.
- Compare results under aligned checkpoints, intervention profiles, metric definitions, and observation sets.
- Report prefix-level and occurrence-level aggregation explicitly.

Record the dataset, checkpoint, execution scope, and valid-observation counts alongside each result. Attention scores, model fidelity, agreement with a reference process, and human interpretability have distinct evaluation requirements.

## Command reference

Use the research interpreter for these commands:

~~~powershell
.venv\Scripts\python.exe -m nhom19_process_xai --help
.venv\Scripts\python.exe -m nhom19_process_xai experiment --help
~~~

| Command | Responsibility |
| --- | --- |
| `prepare` | Read a configured event log and write sealed prepared data |
| `train` | Train a checkpoint; `--resume` continues a compatible run |
| `predict` | Evaluate test-prefix predictions |
| `experiment E1/E2/E3` | Run an attention study; `--streaming` saves resumable records |
| `explain` | Construct BE and AE graphs; `--be-only` limits execution to BE |
| `evaluate` | Compute explanation metrics with baseline/candidate comparisons |
| `graph` | Export explanation graphs as JSON, GraphML, and SVG |
| `pilot` | Estimate bounded explanation workload |
| `pipeline` | Execute the integrated workflow and validate stage receipts |

<details>
<summary>Run individual stages</summary>

~~~powershell
.venv\Scripts\python.exe -m nhom19_process_xai prepare --config configs/fixture/dataset.json --output artifacts/prepared.json

.venv\Scripts\python.exe -m nhom19_process_xai train --prepared artifacts/prepared.json --config configs/fixture/training.json --output artifacts/base

.venv\Scripts\python.exe -m nhom19_process_xai predict --prepared artifacts/prepared.json --checkpoint artifacts/base/checkpoint.pt --output artifacts/predictions.json

.venv\Scripts\python.exe -m nhom19_process_xai experiment E1 --prepared artifacts/prepared.json --checkpoint artifacts/base/checkpoint.pt --output artifacts/E1.json

.venv\Scripts\python.exe -m nhom19_process_xai explain --prepared artifacts/prepared.json --checkpoint artifacts/base/checkpoint.pt --output artifacts/explanation

.venv\Scripts\python.exe -m nhom19_process_xai evaluate --prepared artifacts/prepared.json --checkpoint artifacts/base/checkpoint.pt --output artifacts/evaluation

.venv\Scripts\python.exe -m nhom19_process_xai graph --explanation artifacts/evaluation/baseline-graphs/BE.json --output artifacts/graphs/BE

.venv\Scripts\python.exe -m nhom19_process_xai pilot --prepared artifacts/prepared.json --checkpoint artifacts/base/checkpoint.pt --output artifacts/pilot --sample-size 12 --contexts-per-prefix 32 --max-seconds 120
~~~

</details>

<details>
<summary>Streaming execution and lock recovery</summary>

~~~powershell
.venv\Scripts\python.exe -m nhom19_process_xai pipeline --dataset-config configs/fixture/dataset.json --training-config configs/fixture/training.json --output artifacts/fixture-streaming --streaming --study-max-seconds 3600
~~~

Streaming studies keep detailed records in SQLite and validate identities when resuming. AE enumerates subsets of relevant positions, so workload can grow exponentially. Use `pilot` to inspect the workload before starting a large run.

If a process exits unexpectedly, confirm that it has stopped before inspecting its lock:

~~~powershell
.venv\Scripts\python.exe scripts/recover_run_lock.py artifacts/fixture-streaming
~~~

The utility reports whether the lock is stale. Add `--remove` only after confirming that no live process owns the run.

</details>

## Verification and reproducibility

~~~powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m pytest --cov=nhom19_process_xai --cov-report=term-missing
~~~

Training seeds Python, NumPy, and PyTorch and requests deterministic algorithms. Output directories use writer locks. JSON is written atomically and sealed with SHA-256 fingerprints. Dataset, checkpoint, class-order, and source identities are checked where required for resume and comparison.

Keep prepared data, checkpoints, configuration, and detailed run records together when archiving experiments.

## Repository map

~~~text
assets/readme/          Architecture diagram and application screenshots
configs/               Dataset definitions and training settings
demo/                  Streamlit application, visualizations, recorded examples
src/nhom19_process_xai/
  data/                Event-log loading, case splits, prefix preparation
  model/               Transformer, training, checkpoint inference
  experiments/         E1–E3, perturbations, streaming execution
  explain/             BE/AE algorithms and graph construction
  evaluate/            Predictive and explanation metrics
  graphs/              Graph relations and export
scripts/               Auditing and recovery utilities
tests/                 Unit/integration tests and software fixtures
~~~

Local generated material lives in `data/raw/`, `data/processed/`, `artifacts/`, `docs/`, and `reports/`, as configured in `.gitignore`.

## Research reference

Martin Käppel, Lars Ackermann, Stefan Jablonski, and Simon Härtl. *Explaining Transformer-Based Next Activity Prediction by Using Attention Scores*. **Process Science**, 2, Article 11, 2025. [DOI](https://doi.org/10.1007/s44311-025-00018-4)

This repository is an independently maintained implementation by **Đào Ngọc Duy**. The author's reference code is available in a [separate repository](https://github.com/mkaep/transformer-explainability).

## License

Project code is released under the [MIT License](LICENSE). External datasets and referenced materials retain their respective licenses.
