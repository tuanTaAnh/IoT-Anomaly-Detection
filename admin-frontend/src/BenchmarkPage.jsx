import React, { Fragment, useEffect, useState } from 'react';
import { SKAB_CHANNELS } from './SensorReadings.jsx';
import './benchmark.css';

const dateFormat = new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short' });
const promptLabel = (source) => source === 'production' ? 'Production prompt' : 'Workbook baseline';
const latencyLabel = (ms) => Number.isFinite(ms) ? `${(ms / 1000).toFixed(2)} s` : '—';
const percentFormat = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 2 });
const reviewLabels = { PASS: 'PASS', FAIL: 'FAIL', ERROR: 'ERROR', pending: 'Pending review' };
const criteria = { observation: 'Observation', cause: 'Cause', checks: 'Checks', limits: 'Limits' };

function useBenchmarkData(url, refresh) {
  const [state, setState] = useState({ data: null, error: '' });

  useEffect(() => {
    const controller = new AbortController();
    fetch(url, { signal: controller.signal, cache: 'no-store' })
      .then(async (response) => {
        if (!response.ok) {
          const body = await response.json().catch(() => null);
          throw new Error(body?.detail || 'Could not load benchmark results.');
        }
        return response.json();
      })
      .then((data) => setState({ data, error: '' }))
      .catch((error) => {
        if (!controller.signal.aborted) setState({ data: null, error: error.message });
      });
    return () => controller.abort();
  }, [url, refresh]);

  return state;
}

function GeneratedExplanation({ result }) {
  return (
    <dl>
      <dt>Observed readings</dt><dd>{result.observed_condition}</dd>
      <dt>Possible causes</dt>
      <dd>{result.possible_causes.length ? (
        <ul>{result.possible_causes.map(({ text, evidence_id }, index) => (
          <li key={index}>{text} <span className="reference">[{evidence_id}]</span></li>
        ))}</ul>
      ) : 'None proposed.'}</dd>
      <dt>Recommended checks</dt>
      <dd><ul>{result.next_steps.map(({ text, evidence_id }, index) => (
        <li key={index}>{text} <span className="reference">[{evidence_id}]</span></li>
      ))}</ul></dd>
      <dt>Missing information</dt><dd>{result.missing_information}</dd>
    </dl>
  );
}

function QwenInput({ evidence, request }) {
  const detector = evidence?.detector;
  const reading = evidence?.reading?.sensors;
  const context = evidence?.database_context;
  const measurement = (value, unit = '') => value == null ? '—' : `${value}${unit}`;

  return (
    <section>
      <h3>Qwen input</h3>
      {evidence && (
        <>
          <dl className="benchmark-run-info">
            <div><dt>Machine</dt><dd>{evidence.machine_id ?? '—'}</dd></div>
            <div><dt>Detector score</dt><dd>{measurement(detector?.score)}</dd></div>
            <div><dt>Threshold</dt><dd>{measurement(detector?.threshold)}</dd></div>
            <div><dt>Maintenance records</dt><dd>{context?.maintenance_history?.length ?? '—'}</dd></div>
          </dl>
          {reading && (
            <div className="benchmark-input-table">
              <table aria-label="Sensor inputs">
                <thead><tr>
                  <th scope="col">Sensor</th>
                  <th scope="col">Reference median</th>
                  <th scope="col">Alert-window median</th>
                  <th scope="col">Point reading</th>
                </tr></thead>
                <tbody>{SKAB_CHANNELS.map(([key, label, unit]) => (
                  <tr key={key}>
                    <th scope="row">{label}</th>
                    <td>{measurement(detector?.reference_median?.[key], unit)}</td>
                    <td>{measurement(detector?.median?.[key], unit)}</td>
                    <td>{measurement(reading[key], unit)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </>
      )}
      {request ? (
        <details>
          <summary>Raw Qwen request</summary>
          <pre>{JSON.stringify(request, null, 2)}</pre>
        </details>
      ) : (
        <>
          <p>No exact Qwen request was saved for this case.</p>
          {evidence && <details>
            <summary>Saved evidence JSON</summary>
            <pre>{JSON.stringify(evidence, null, 2)}</pre>
          </details>}
        </>
      )}
    </section>
  );
}

function RetrievalDetails({ retrieval }) {
  const { query, status, error, gold, documents } = retrieval;
  return (
    <section>
      <h3>Retrieval evidence</h3>
      <dl>
        <dt>Query</dt><dd>{query || 'No query recorded.'}</dd>
        <dt>Gold documents</dt>
        <dd>
          {gold?.relevant_evidence_ids.length ? (
            <ul>{gold.relevant_evidence_ids.map((id) => <li className="reference" key={id}>{id}</li>)}</ul>
          ) : gold ? 'No relevant documents expected.' : 'No gold recorded.'}
          {gold?.reason && <p>{gold.reason}</p>}
        </dd>
        <dt>Retrieved documents</dt>
        <dd>
          {error && <p><strong>Retrieval error.</strong> {error}</p>}
          {status && !error && !documents.length && <p>No documents retrieved.</p>}
          {documents.map((doc) => (
            <details className="benchmark-document" key={doc.rank}>
              <summary>{doc.rank}. {doc.evidence_id}</summary>
              <p className="reference">{doc.source_file}</p>
              <pre>{doc.content}</pre>
            </details>
          ))}
        </dd>
      </dl>
    </section>
  );
}

function ReviewDetails({ review }) {
  return (
    <section>
      <h3>Explanation review</h3>
      {review ? (
        <>
          <p><strong>{review.verdict}</strong></p>
          <dl className="benchmark-scores">
            {Object.entries(criteria).map(([field, label]) => (
              <div key={field}><dt>{label}</dt><dd>{review.scores[field] ?? '—'}</dd></div>
            ))}
          </dl>
          {review.comment && <p>{review.comment}</p>}
        </>
      ) : <p>Pending review</p>}
    </section>
  );
}

function CaseDetails({ item }) {
  return (
    <div className="benchmark-case-details" id={`benchmark-case-${item.case_id}`}>
      {item.retrieval && <QwenInput evidence={item.evidence} request={item.request} />}
      <section>
        <h3>Generated explanation</h3>
        {item.parsed && <GeneratedExplanation result={item.parsed} />}
        {item.generation_error && <p><strong>Generation error.</strong> {item.generation_error}</p>}
        {item.error && <p>{item.error}</p>}
        {!item.raw_output && !item.error && !item.generation_error && <p>No response recorded for this case.</p>}
        {item.raw_output && (
          <details open={!item.parsed}>
            <summary>Raw output</summary>
            <pre>{item.raw_output}</pre>
          </details>
        )}
      </section>
      {item.retrieval && <RetrievalDetails retrieval={item.retrieval} />}
      {item.retrieval ? <ReviewDetails review={item.review} /> : <section>
        <h3>Gold reference</h3>
        {Object.keys(item.reference).length ? (
          <dl>{Object.entries(item.reference).map(([label, value]) => (
            <Fragment key={label}><dt>{label}</dt><dd>{value}</dd></Fragment>
          ))}</dl>
        ) : <p>No reference available for this case.</p>}
      </section>}
    </div>
  );
}

function CaseStatus({ item }) {
  const pending = item.status === 'not_run';
  const tone = pending ? 'pending' : item.schema_pass ? 'ready' : 'failed';
  const label = pending ? 'Awaiting result' : item.schema_pass ? 'Schema passed' : item.status.replaceAll('_', ' ');
  return <span className={`ticket-state ticket-state--${tone}`}>{label}</span>;
}

function RetrievalHit({ retrieval }) {
  if (retrieval.status === 'retrieval_error') return 'Error';
  const hit = retrieval.metrics?.hit_at_3;
  if (hit === 1) return 'Hit';
  if (hit === 0) return 'Miss';
  return retrieval.metrics?.status === 'N/A' ? 'N/A' : 'Awaiting result';
}

function RunOverview({ run }) {
  const { retrieval, case_count, review } = run.summary;
  const records = [
    ['Hit@3', retrieval?.hit_at_3],
    ['Recall@3', retrieval?.recall_at_3],
    ['Context Precision@3', retrieval?.context_precision_at_3],
  ];
  return (
    <section className="log-panel benchmark-overview" aria-label="Run overview">
      <h2>Run overview</h2>
      <dl className="benchmark-run-info">
        <div><dt>Run ID</dt><dd className="reference">{run.id}</dd></div>
        <div><dt>Model</dt><dd>{run.model}</dd></div>
        <div><dt>Benchmark version</dt><dd>{run.workbook_version || '—'}</dd></div>
        <div><dt>{run.split === 'dev' ? 'Dev cases' : 'Test cases'}</dt><dd>{case_count}</dd></div>
      </dl>
      <h3>Retrieval</h3>
      {retrieval ? (
        <>
          <dl className="benchmark-metrics">
            {records.map(([label, value]) => (
              <div key={label}><dt>{label}</dt><dd>{Number.isFinite(value) ? percentFormat.format(value) : 'N/A'}</dd></div>
            ))}
          </dl>
          <p>
            {retrieval.retrieval_metric_denominator}/{case_count} scored · {retrieval.retrieval_metric_na} N/A
            {' · '}{retrieval.retrieval_errors} {retrieval.retrieval_errors === 1 ? 'error' : 'errors'}
          </p>
        </>
      ) : <p>No retrieval summary saved for this run.</p>}
      <h3>Explanation review</h3>
      <dl className="benchmark-metrics">
        {Object.entries(reviewLabels).map(([verdict, label]) => (
          <div key={verdict}><dt>{label}</dt><dd>{review[verdict]}</dd></div>
        ))}
      </dl>
    </section>
  );
}

function RunResults({ runId, refresh }) {
  const { data: run, error } = useBenchmarkData(`/api/benchmarks/${encodeURIComponent(runId)}`, refresh);
  const [expanded, setExpanded] = useState(null);
  const [family, setFamily] = useState('');
  if (error) return <p role="alert">{error}</p>;
  if (!run) return <p role="status">Loading test cases…</p>;

  const passed = run.cases.filter((item) => item.schema_pass).length;
  const families = [...new Set(run.cases.map((item) => item.family).filter(Boolean))];
  const visible = family ? run.cases.filter((item) => item.family === family) : run.cases;
  const isRag = run.mode === 'rag_and_llm';
  const columns = ['Case', 'Focus', 'Split / family', ...(isRag
    ? ['Retrieval Hit@3', 'Explanation verdict', 'Reviewer comment']
    : ['Technical status', 'Latency'])];
  return (
    <>
      {isRag && <RunOverview run={run} />}
      <section className="log-panel benchmark-results" aria-label="Benchmark cases">
        <div className="panel-heading">
          <div>
            <h2>{run.split === 'dev' ? 'Dev cases' : 'Test cases'}</h2>
            <p>{run.model} · {passed}/{run.case_count} passed schema validation</p>
          </div>
          {families.length > 1 && (
            <div className="filters">
              <label>
                Case family
                <select value={family} onChange={(event) => {
                  setFamily(event.target.value);
                  setExpanded(null);
                }}>
                  <option value="">All families</option>
                  {families.map((name) => <option value={name} key={name}>{name}</option>)}
                </select>
              </label>
            </div>
          )}
        </div>
        <div className="table-wrapper">
          <table>
            <thead><tr>{columns.map((label) => (
              <th key={label} scope="col">{label}</th>
            ))}</tr></thead>
            <tbody>{visible.map((item) => (
              <Fragment key={item.case_id}>
                <tr>
                  <td>
                    <button type="button" className="benchmark-case-toggle"
                      aria-expanded={expanded === item.case_id}
                      aria-controls={expanded === item.case_id ? `benchmark-case-${item.case_id}` : undefined}
                      onClick={() => setExpanded(expanded === item.case_id ? null : item.case_id)}>
                      <span className="benchmark-case-arrow" aria-hidden="true" />{item.case_id}
                    </button>
                  </td>
                  <td>{item.focus || '—'}</td>
                  <td className="benchmark-family">{[item.split, item.family].filter(Boolean).join(' / ') || '—'}</td>
                  {isRag ? (
                    <>
                      <td><RetrievalHit retrieval={item.retrieval} /></td>
                      <td><span className={`ticket-state ticket-state--${item.review?.verdict === 'PASS'
                        ? 'ready' : item.review ? 'failed' : 'pending'}`}>
                        {reviewLabels[item.review?.verdict ?? 'pending']}
                      </span></td>
                      <td className="benchmark-comment" title={item.review?.comment}>
                        <span>{item.review?.comment || '—'}</span>
                      </td>
                    </>
                  ) : <><td><CaseStatus item={item} /></td><td>{latencyLabel(item.latency_ms)}</td></>}
                </tr>
                {expanded === item.case_id && <tr><td className="explanation-cell" colSpan={columns.length}><CaseDetails item={item} /></td></tr>}
              </Fragment>
            ))}</tbody>
          </table>
        </div>
      </section>
    </>
  );
}

export function BenchmarkPage() {
  const [refresh, setRefresh] = useState(0);
  const { data, error } = useBenchmarkData('/api/benchmarks', refresh);
  const [selected, setSelected] = useState(null);
  const runs = data?.runs ?? [];
  const active = runs.find((run) => run.id === selected) ?? runs[0];
  return (
    <>
      <header className="page-heading monitor-heading">
        <div><h1>Benchmark</h1><p>Review saved retrieval results and LLM explanations.</p></div>
        <div className="filters benchmark-controls">
          {runs.length > 0 && (
            <label>
              Benchmark run
              <select value={active.id} onChange={(event) => setSelected(event.target.value)}>
                {runs.map((run) => (
                  <option value={run.id} key={run.id}>
                    {run.mode === 'rag_and_llm' ? `RAG + LLM (${run.split})` : promptLabel(run.prompt_source)} · {dateFormat.format(new Date(run.started_at))}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button type="button" className="stream-toggle" onClick={() => setRefresh(refresh + 1)}>Refresh runs</button>
        </div>
      </header>
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">Loading benchmark runs…</p>}
      {data && !active && <p>No saved benchmark runs are available.</p>}
      {active && <RunResults key={active.id} runId={active.id} refresh={refresh} />}
    </>
  );
}
