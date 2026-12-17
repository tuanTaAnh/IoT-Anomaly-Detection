# Industrial IoT Anomaly Detection

[Watch the demo](https://www.youtube.com/watch?v=-DDdjNUU2vg) · [Run locally](#3-getting-started) · [View results](#4-experiments-and-results) · [Training notebook](training/train_anomaly_detectors.ipynb)

## 1. Project overview

This prototype helps maintenance teams investigate unusual pump behaviour. It replays sensor readings from the SKAB pump testbed, detects anomalies and opens maintenance tickets. Each ticket shows what changed, what to check next and which sources support the explanation.

| Feature | How it works |
| --- | --- |
| **Live monitoring** | Kafka streams eight sensor channels to the processor and dashboard. |
| **Model selection** | MLflow tracks experiments and registers Isolation Forest and One-Class SVM. |
| **A/B simulation** | The processor routes each valid window to one detector, targeting 70% Champion and 30% Challenger. |
| **Automatic tickets** | Three consecutive abnormal predictions for the same machine trigger an alert. The backend opens a ticket immediately. |
| **Alert explanations** | Qwen 3.5 4B uses sensor readings, maintenance history and technical references retrieved through pgvector. The ticket updates when the explanation is ready. |

**Reference replay:** The system detected **11 of 14 incidents** with **6 false alerts**. The median detection delay was **100 seconds** among detected incidents, measured on the original sensor timeline.

## 2. System architecture

![Sensor replay through Kafka, model inference, ticket creation and retrieval-based explanations](Diagram.png)

<details>
<summary>Repository structure and module responsibilities</summary>

| Directory | Responsibility |
| --- | --- |
| [machine-simulator](machine-simulator/) | Replay timestamped readings to the Kafka topic `telemetry`. |
| [iot-processor](iot-processor/) | Build windows, route predictions and publish `model.predictions` and `anomaly.detected`. |
| [llm-explainer](llm-explainer/) | Retrieve evidence and generate explanations locally through Ollama. |
| [admin-backend](admin-backend/) | Manage tickets and evaluation results through FastAPI, REST and WebSocket. |
| [admin-frontend](admin-frontend/) | Display live readings, model statistics, tickets and benchmark results in React. |
| [training](training/) | Train, calibrate, compare and deploy both detectors. |
| [evaluation](evaluation/) | Evaluate streaming predictions, document retrieval and generated explanations. |
| [postgres/init](postgres/init/) | Initialise PostgreSQL tables and pgvector. |
| [deployment](deployment/) | Configure the services in [Docker Compose](deployment/compose.yaml). |

</details>

## 3. Getting started

Use **macOS or Linux** with Bash or Zsh, Git, Conda, Docker Compose v2 and Ollama. Start Docker and Ollama first. The commands below assume Docker Desktop and a fresh clone. On Linux, ensure containers can reach the host's Ollama service at `host.docker.internal:11434`.

### 3.1 Set up the environment

Run all commands from the repository root in the same terminal after cloning.

```bash
git clone https://github.com/tuanTaAnh/IoT-Anomaly-Detection.git
cd IoT-Anomaly-Detection
conda create -n industrial-iot python=3.13 pip -y
conda activate industrial-iot
python -m pip install -r training/requirements.txt notebook
export COMPOSE_FILE=deployment/compose.yaml
```

### 3.2 Prepare the data

The notebook downloads the [pinned SKAB archive](https://codeload.github.com/waico/SKAB/zip/b2c0d46c2971dcbfe71e26087b6d231998bb91c2) automatically. To use a local copy, save the ZIP at `training/data/skab-source/skab.zip`. Each recording belongs to one split.

| Split | Recordings | Readings | Purpose |
| --- | ---: | ---: | --- |
| Training | 1 | 9,405 | Learn normal behaviour from a healthy pump run. |
| Validation | 6 | 6,645 | Tune each detector, its threshold and the alert rule. |
| Offline selection | 14 | 15,827 | Compare the finalists and assign registry roles. |
| Streaming evaluation | 14 | 14,929 | Test the deployed system on the held-out SKAB `other` group. |

<details>
<summary>Data dictionary and model inputs</summary>

| Field | Meaning |
| --- | --- |
| `machine_id`, `recording_id` | Pump and recording identifiers. |
| `timestamp`, `elapsed_seconds` | Measurement time and time since recording start. |
| `accel_1_rms_g`, `accel_2_rms_g` | Vibration on two channels (g). |
| `motor_current_a`, `motor_voltage_v` | Motor current (A) and voltage (V). |
| `outlet_pressure_bar`, `flow_rate_l_min` | Outlet pressure (bar) and flow rate (L/min). |
| `motor_temp_c`, `fluid_temp_c` | Motor and fluid temperatures (°C). |

Each valid 30-second window contains at least 15 readings. The processor calculates the relative median shift and relative interquartile range for each channel, producing 16 features. The initial 90 seconds establish reference values. The simulator sends sensor data only. Evaluation uses labels stored separately in `evaluation/time_series/ground_truth.csv`.

</details>

### 3.3 Train and register both models

```bash
docker compose up -d mlflow
curl --retry 20 --retry-connrefused --retry-delay 2 -fsS http://localhost:5050/health
jupyter notebook training/train_anomaly_detectors.ipynb
```

Select **Run → Run All Cells**. Wait for the final cell to finish. In [MLflow](http://localhost:5050), check **Models → skab-anomaly-detector** for the `champion` and `challenger` aliases. The notebook also exports replay readings and ground truth to `evaluation/time_series/`.

Stop Jupyter with **Ctrl+C** and confirm. Prepare the baseline files required by the simulator and processor Docker builds.

```bash
python -m training.train_skab
```

### 3.4 Set up Qwen and the retrieval index

```bash
ollama pull qwen3.5:4b
ollama pull all-minilm:22m
docker compose up -d --wait postgres
docker compose build llm-explainer
docker compose run --rm --no-deps llm-explainer python src/ingest.py
```

All-MiniLM embeds ten passages summarised from six published sources. PostgreSQL stores the embeddings with pgvector. The [source manifest](llm-explainer/rag/manifest.json) lists the original documents, URLs and page numbers.

### 3.5 Deploying the Streaming System

The complete system runs in 8 Docker containers:

- **Apache Kafka** – Sensor data and event streaming.
- **PostgreSQL + pgvector** – Data storage and vector similarity search.
- **MLflow** – Experiment tracking and model registry.
- **Machine Simulator** – Sensor data replay.
- **IoT Processor** – Anomaly detection and A/B testing.
- **LLM Explainer** – Alert explanations using Qwen and RAG.
- **Admin Backend** – REST APIs and WebSocket updates.
- **Admin Frontend** – Monitoring and evaluation dashboard.

Run the following commands to start the application and deploy both anomaly detection models:

```bash
STREAMING_START_PAUSED=true docker compose up -d --build
python -m training.mlflow_tools.deploy_skab --mode ab --ratio 0.7 --seed 516 --interval 1 --once
```

The system starts with streaming paused. The IoT Processor uses a target traffic allocation of 70% for the Champion and 30% for the Challenger.
### 3.6 Explore the dashboard

Open [http://localhost:8080](http://localhost:8080).

1. **Monitor** — Select **Resume streaming**. Readings arrive at approximately 1 Hz, preserving gaps in the source data.
2. **Statistics → Model Performance** — Check traffic allocation, accuracy, precision, recall, F1 and inference latency. The first prediction normally appears about two minutes into a recording.
3. **Ticket** — Open an alert and select **View LLM evidence** once the explanation arrives.
4. **Benchmark** — Run the [explanation benchmark](#43-retrieval-and-explanation-benchmark) to populate this page on a fresh installation.

A full replay takes about **4.5 hours at 1×**. Select a completed replay in **Model Performance** to inspect the final results.

### 3.7 Stop the application

```bash
docker compose --profile mlflow down
```

This preserves the database volumes.

## 4. Experiments and results

### 4.1 Model card and offline selection

Both detectors score pump sensor windows. Scores above the detector's threshold indicate an anomaly. Isolation Forest uses the 16 features directly. One-Class SVM standardises them using a scaler fitted on training data.

The notebook evaluates eight configurations per algorithm. Both finalists detected all six validation incidents. **Incident detection rate** determined the Champion on the offline selection set.

| Offline metric | Isolation Forest | One-Class SVM |
| --- | ---: | ---: |
| Role | Champion | Challenger |
| Incidents detected | **11/14** | 8/14 |
| Window F1 | **68.19%** | 51.47% |
| False alerts | 3 | 4 |
| Duplicate alerts | 6 | 0 |
| Median detection delay | 120 s | 150 s |

**Experiment tracking:** Open [MLflow](http://localhost:5050) → **skab-anomaly-detection** and filter by the `comparison_id` printed by the notebook. A new run generates new IDs and registry versions.

<details>
<summary>Run IDs from the saved notebook</summary>

| Identifier | Value |
| --- | --- |
| Comparison | `e8221785-c001-43e1-b7b5-707b6416bf61` |
| Isolation Forest (v13) | `465c99fbe55a45b2ad74d94220568023` |
| One-Class SVM (v14) | `409bc4e424384fd6b64a2e44abf7d541` |

The report's dashboard shows an earlier deployment (v7/v8). Use the aliases in your local registry to reproduce the workflow.

</details>

### 4.2 Streaming A/B evaluation

The live processor scores a 30-second window every 10 seconds after the reference period. A seeded draw assigns each valid window to one model. Each model is evaluated only on its assigned windows.

| Reference replay | Isolation Forest | One-Class SVM |
| --- | ---: | ---: |
| Windows scored | 974 (68.30%) | 452 (31.70%) |
| Precision | 82.90% | 79.02% |
| Recall | 39.90% | 59.47% |
| F1 | 53.87% | 67.87% |
| Mean inference latency | 14.29 ms | 4.04 ms |

One-Class SVM had higher recall on its assigned windows. The detectors saw different windows, so the replay alone cannot establish which detector would catch more incidents on identical data.

**System results:** The shared three-prediction rule produced 22 alerts across 14 recordings. Eleven matched distinct incidents, six were false alerts and five were duplicates. The system missed three incidents.

<details>
<summary>Reproduce incident-level metrics after a complete replay</summary>

Run these commands before shutting down the stack. Use the same deployment for capture and evaluation.

```bash
docker compose exec -T iot-processor python - < evaluation/time_series/capture.py > /tmp/skab-replay.ndjson
EXPERIMENT_ID=$(python -c 'import json; print(json.load(open("evaluation/time_series/runtime/active.json"))["experiment_id"])')
python -m evaluation.time_series.replay_evaluation \
  "evaluation/time_series/runtime/$EXPERIMENT_ID/manifest.json" /tmp/skab-replay.ndjson
```

</details>

### 4.3 Retrieval and explanation benchmark

<details>
<summary>Run the 20-case benchmark</summary>

Run the 20 test cases with PostgreSQL, Ollama and the retrieval index ready.

```bash
mkdir -p evaluation/llm/runs
docker compose run --rm --no-deps -T \
  -w /workspace -v "$PWD:/workspace:ro" \
  -v "$PWD/evaluation/llm/runs:/workspace/evaluation/llm/runs" \
  -e 'PGOPTIONS=-c default_transaction_read_only=on' \
  llm-explainer sh -c 'python -m pip install -q openpyxl==3.1.5 &&
    python -B -u evaluation/llm/benchmark.py rag-run --split test'
```

</details>

| Reference metric | Result |
| --- | ---: |
| Expected source retrieved in the top three | 6/18 |
| Valid output format | 20/20 |
| Explanations meeting all four review criteria | 15/20 |

Each run creates a folder under `evaluation/llm/runs/`. Check `summary.json` for automatic metrics. Complete `review.csv` using the [benchmark workbook](evaluation/llm/benchmark/llm_explanation_benchmark.xlsx), save it in its original directory, and select **Benchmark → Refresh runs** to display the reviewed results on the dashboard. The review covers observations, possible causes, suggested checks and missing information. Previous review files are stored locally and excluded from Git.
## 5. Limitations and troubleshooting

The demo uses one pump testbed and simulated maintenance history. Short faults may end before three abnormal predictions accumulate. Operators should verify the evidence behind Qwen's suggestions. The project has not measured downtime reduction on operating equipment.

<details>
<summary>Troubleshooting</summary>

| Symptom | First check |
| --- | --- |
| Compose cannot find its configuration | Run `export COMPOSE_FILE=deployment/compose.yaml` from the repository root in each new terminal. |
| Docker cannot find a model or replay file | Run `python -m training.train_skab` before building the images. |
| MLflow is unavailable | Check `docker compose logs mlflow` and port 5050. |
| No model statistics | Confirm the A/B deployment is active, resume streaming and wait for the first valid window. |
| Explanations are unavailable | Check `ollama list` and `docker compose logs --tail=50 llm-explainer`. |

</details>

**Sources:** [SKAB dataset](https://doi.org/10.34740/KAGGLE/DSV/1693952) · [Pinned recordings](https://github.com/waico/SKAB/tree/b2c0d46c2971dcbfe71e26087b6d231998bb91c2/data) · [RAG sources](llm-explainer/rag/manifest.json) · [Benchmark inputs](evaluation/llm/benchmark/benchmark_inputs.jsonl)
