# Industrial IoT Anomaly Detection

## 1. Project Overview

### 1.1. Introduction

When a pump starts an unusual behavior, maintenance teams need to know what changed and what to inspect. This project replays eight sensor signals from pump experiments in order to an operator can follow an incident from its first reading and automatically create an alert ticket. An Isolation Forest scores the readings in 30-second windows. When several consecutive windows cross the alert threshold, the dashboard opens a ticket. A local language model, which is now Qwen 3.5 in this Demo, explains the alert using sensor evidence, maintenance history and retrieved technical references. Operators could inspect that evidence before acting. Engineers can use the same recordings to compare detector settings and measure how often the system catches a fault.

### 1.2. Key Features

- Monitor live sensor readings, receives notifications and open anomaly tickets.
- Inspect the detector score, model version, LLM explanation and supporting evidence for each alert.
- View alert statistics, compare detectors in the MLflow and review explanation benchmarks.

## 2. Project Structure

### 2.1. Repository Structure

```text
IoT-Anomaly-Detection/
├── admin-backend/
├── admin-frontend/
├── machine-simulator/
├── iot-processor/
├── llm-explainer/
│   ├── prompt/
│   ├── rag/
│   └── src/
├── training/
│   ├── train_anomaly_detectors.ipynb
│   ├── config.py
│   └── mlflow_tools/
├── evaluation/llm/
├── postgres/init/
└── deployment/compose.yaml
```

### 2.2. System Architecture

![Pump telemetry, anomaly detection and alert explanations in the admin dashboard](Diagram.png)

### 2.3. Main Modules

| Module | Responsibility | Technologies |
| --- | --- | --- |
| Machine Simulator | Replay held-out pump recordings | Python, Kafka |
| IoT Processor | Score sensor windows and issue alerts | Python, Isolation Forest |
| LLM Explainer | Retrieve evidence and explain alerts | PostgreSQL, pgvector, Ollama |
| Admin Backend | Stream events and serve tickets and statistics | FastAPI, WebSocket |
| Admin Frontend | Display live readings, tickets and benchmark reviews | React |
| Training | Fit, evaluate and register detectors | Jupyter, scikit-learn, MLflow |
| Evaluation | Benchmark retrieval and generated explanations | Python |

## 3. Getting Started

### 3.1. Prerequisites

Install Git, Conda, Docker Desktop with Compose, and Ollama. Start Docker Desktop and Ollama. The first run needs internet access for images, models and the dataset.

### 3.2. Environment Setup

Run these commands in a terminal. Keep this terminal at the repository root for the remaining steps.

```bash
git clone https://github.com/tuanTaAnh/IoT-Anomaly-Detection.git
cd IoT-Anomaly-Detection
conda create -n industrial-iot python=3.13 pip -y
conda activate industrial-iot
python -m pip install -r training/requirements.txt notebook
export COMPOSE_FILE=deployment/compose.yaml
```

### 3.3. Dataset Preparation

The notebook reads the pinned SKAB archive from `training/data/skab-source/skab.zip` or downloads it into memory. The split uses whole recordings:

| Dataset | Recordings | Purpose |
| --- | ---: | --- |
| Training | 1 | Fit models and preprocessing on healthy windows |
| Validation | 6 | Choose each algorithm’s parameters, threshold and alert streak |
| Offline Test | 14 | Compare the frozen valve detectors and select registry roles |
| Streaming Evaluation | 14 | Evaluate deployment on the separate SKAB `other` group |

<a id="train-and-register-the-isolation-forest"></a>

### 3.4. Model Training and Registration

```bash
docker compose up -d mlflow
curl --retry 20 --retry-connrefused --retry-delay 2 -fsS http://localhost:5050/health
jupyter notebook training/train_anomaly_detectors.ipynb
```

Select **Run → Run All Cells**. The notebook tunes Isolation Forest and One-Class SVM on validation, freezes the finalists on validation, selects their roles on the offline recordings and registers both models in MLflow.

Stop Jupyter with Ctrl+C and confirm to return to the terminal. Initialize the legacy streaming assets on a fresh checkout before building Docker:

```bash
python -m training.train_skab
```

### 3.5. LLM and Embedding Models

```bash
ollama pull qwen3.5:4b
ollama pull all-minilm:22m
```

Qwen generates explanations. All-MiniLM embeds the technical references for retrieval.

### 3.6. Running the Application

Start the database and index the references before starting the replay.

```bash
docker compose up -d --wait postgres
docker compose build llm-explainer
docker compose run --rm --no-deps llm-explainer python src/ingest.py
docker compose up -d --build
```

### 3.7. Accessing the Dashboard

Open the [dashboard](http://localhost:8080). In **Live Monitor**, wait for sensor readings, then open an alert from the notification bell. Once its explanation arrives, select **View LLM evidence**. **Statistics** shows alert counts over time. **Statistics → Model Performance** shows live and completed model evaluations.

### 3.8. Stopping the Application

Use **Stop streaming** to pause the replay. To stop the application and MLflow while keeping their database volumes, run:

```bash
docker compose --profile mlflow down
```

## 4. Experiments and Evaluation

### 4.1. Anomaly Detection Evaluation

Rerun the [training notebook](training/train_anomaly_detectors.ipynb) with MLflow running. It fits eight configurations per algorithm, compares their alert rules on validation and compares both frozen finalists on the offline model selection set. Detection rate ranks first, followed by false plus duplicate alerts, delay on jointly detected incidents, F1 and inference latency. This set participates in model selection. The streaming group is reserved for deployment evaluation. The notebook includes data quality checks, sensor plots, the confusion matrix and missed-incident examples.

### 4.2. MLflow Experiment Tracking

Open [MLflow](http://localhost:5050), select **skab-anomaly-detection** and filter by the notebook’s comparison ID. Compare false alerts, duplicate alerts and detection delay across runs. Both finalists include offline metrics, the split manifest and the role decision. Under **Models**, open **skab-anomaly-detector** to find the `champion` and `challenger` aliases. Each version accepts the same 16 ordered features and returns an anomaly score and a threshold decision.

### 4.3. RAG and LLM Evaluation

With PostgreSQL, the indexed corpus and Ollama ready, run the 20-case test benchmark from the repository root:

```bash
mkdir -p evaluation/llm/runs
docker compose run --rm --no-deps -T \
  -w /workspace -v "$PWD:/workspace:ro" \
  -v "$PWD/evaluation/llm/runs:/workspace/evaluation/llm/runs" \
  -e 'PGOPTIONS=-c default_transaction_read_only=on' \
  llm-explainer sh -c 'python -m pip install -q openpyxl==3.1.5 &&
    python -B -u evaluation/llm/benchmark.py rag-run --split test'
```

Each run writes automatic metrics to `summary.json`. Complete its `review.csv` using the [benchmark workbook](evaluation/llm/benchmark/llm_explanation_benchmark.xlsx), then select **Benchmark → Refresh runs** in the dashboard.

#### Live and completed model evaluation

Open **Statistics → Model Performance** for the live evaluation or choose a
completed replay from the dropdown. New deployments score 30-second windows on a
10-second stride after the 90-second reference period. A seeded draw routes
each eligible window to one model with a target split of 70/30. The same
recording can therefore contribute windows to both models. Earlier replay
results retain their original recording-level allocation and episode metrics.

The Admin Backend consumes the existing `model.predictions` topic and stores
deduplicated events in the existing PostgreSQL database. The Backend mounts ground truth read-only and evaluates each routed prediction
against its source-time label. Inference latency covers model scoring and
any model-specific scaling. Ticket confirmation uses three consecutive
abnormal predictions on the same machine. Further positive windows link to
the open ticket until three consecutive normal windows confirm recovery.
Each replay cycle has separate metrics and its own model versions.

If a completed Kafka capture is available locally, import it idempotently:

```bash
docker compose -f deployment/compose.yaml exec -T -w /app/src admin-backend \
  python -m services.import_evaluation "/app/evaluation/runtime/$EXPERIMENT_ID/kafka.ndjson"
```

### 4.4. Evaluation Results

| Reference run | Result |
| --- | --- |
| Validation tuning | Both finalists detected 6/6 incidents. One-Class SVM had zero false or duplicate alerts. Isolation Forest had one duplicate. |
| Offline Test, Isolation Forest (Champion) | F1 68.19% across 503 windows. Detected 11/14 episodes with 3 false alerts, 6 duplicates and 120 s median delay. |
| Offline Test, One-Class SVM (Challenger) | F1 51.47% across 503 windows. Detected 8/14 episodes with 4 false alerts, 0 duplicates and 150 s median delay. |
| Retrieval on 18 cases with an expected source | Found an expected source in the top three for 6/18 cases (33.33%). |
| Explanations on 20 test cases | 20/20 met the output schema. 15/20 passed human review in the reference run. |

## 5. Additional Notes

### 5.1. Configuration

Detector parameters, artifact paths and registry settings are in [training/config.py](training/config.py). The [Compose file](deployment/compose.yaml) sets the dashboard port, replay speed and Ollama connection. For a demo at approximately 20× speed:

```bash
SAMPLE_INTERVAL_SECONDS=0.05 docker compose up -d --no-deps machine-simulator
```

### 5.2. Model Deployment and Rollback

Pause streaming in the dashboard. With MLflow running and the Conda environment active, deploy the legacy Isolation Forest from `skab-isolation-forest` with `python -m training.mlflow_tools.deploy_skab --alias champion`. To roll back, use `python -m training.mlflow_tools.deploy_skab --version N` with the previous version number. Resume streaming and check **Detector provenance** on the next ticket.

The notebook stages simulator-compatible readings in `evaluation/time_series/sensor_readings.json` and source-time labels in `evaluation/time_series/ground_truth.csv`. The current Docker demo continues to use its original fixture.

#### Window-level A/B replay

With the stack and MLflow available, stage both registry aliases and start the
simulator paused. The command pins exact model versions, calibrates their deployment thresholds using
validation windows, and records the routing settings in `evaluation/time_series/runtime/<experiment-id>/manifest.json`.

```bash
python -m training.mlflow_tools.deploy_skab --mode ab --ratio 0.7 --seed 516 --interval 1 --once
curl -fsS -X PUT http://127.0.0.1:8080/api/streaming \
  -H 'Content-Type: application/json' -d '{"running":true}'
docker compose -f deployment/compose.yaml exec -T iot-processor python - \
  < evaluation/time_series/capture.py > /tmp/skab-replay.ndjson
```

Evaluate the captured replay with the experiment's immutable manifest:

```bash
python -m evaluation.time_series.replay_evaluation \
  evaluation/time_series/runtime/<experiment-id>/manifest.json /tmp/skab-replay.ndjson
```

Use `--mode production` for 100% Champion traffic. Change `--ratio` to change the
A/B allocation. Replay intervals `1`, `0.1`, `0.02` and `0.01` correspond to
1×, 10×, 50× and 100× source speed. Use 1× for the final demo and accelerated speeds for verification. Use `--recording-id SKAB-S01` to replay one
recording. Re-run deployment to start a new experiment, or restart only
`machine-simulator` to replay with the same pinned assignment. Capture can
select a specific replay with `--cycle-id` (when piping the script to Python, use `python - --cycle-id ID`). Restore a prior deployment with `--restore-experiment ID`, or pin exact versions with
`--champion-version N --challenger-version M` and the desired mode.

### 5.3. Known Limitations

The demo replays a single pump testbed and uses synthetic maintenance records. Short faults can end before three consecutive windows trigger an alert. Explanations suggest checks for an operator to verify. Dashboard statistics reset when the backend restarts.

### 5.4. Troubleshooting

| Symptom | What to check |
| --- | --- |
| Compose cannot find its configuration | From the repository root, run `export COMPOSE_FILE=deployment/compose.yaml` in each new terminal. |
| Docker build reports a missing detector or replay file | Run `python -m training.train_skab`, then rebuild. |
| MLflow comparison cannot connect | Start `mlflow` with Compose and rerun the notebook. |
| Explanation is pending or has no retrieved evidence | Check `docker compose logs --tail=50 llm-explainer`, verify both models with `ollama list`, and rerun corpus ingestion if needed. |
| An older PostgreSQL volume lacks tables or columns | Apply the missing [initialization scripts](postgres/init/) in numeric order, then rerun ingestion. |

### 5.5. Data Sources and References

- Pump data and dataset version used for reproduction. [SKAB dataset](https://doi.org/10.34740/KAGGLE/DSV/1693952) · [Pinned recordings](https://github.com/waico/SKAB/tree/b2c0d46c2971dcbfe71e26087b6d231998bb91c2/data)
- Technical sources used in alert explanations. [RAG corpus manifest](llm-explainer/rag/manifest.json)
- Synthetic incidents used to evaluate retrieval and explanation quality. [Benchmark inputs](evaluation/llm/benchmark/benchmark_inputs.jsonl)
