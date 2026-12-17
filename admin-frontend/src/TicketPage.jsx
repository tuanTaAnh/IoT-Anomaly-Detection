import React, { useEffect, useState } from 'react';
import { ExplanationDetails } from './ExplanationDetails.jsx';
import { IncidentEvidence } from './IncidentEvidence.jsx';
import { DetectorSummary, SensorReadingItems } from './SensorReadings.jsx';
import { ticketHref } from './ticketRoutes.js';
import { formatTime } from './utils/formatters.js';

const STATUS_LABELS = {
  pending: 'LLM explanation in progress',
  ready: 'Explanation ready',
  failed: 'Explanation unavailable',
};

/** Show the current explanation status for a simulated ticket. */
function TicketStatus({ result, announce = false }) {
  const status = result?.status ?? 'pending';
  return (
    <span className={`ticket-state ticket-state--${status}`} role={announce ? 'status' : undefined}>
      {STATUS_LABELS[status]}
    </span>
  );
}

/** Display the original sensor reading and any explanation received for it. */
function TicketDetails({ alert, result }) {
  const [activity, setActivity] = useState(null);
  useEffect(() => {
    if (!alert.experiment_id) return;
    const controller = new AbortController();
    async function refresh() {
      try {
        const response = await fetch(`/api/incidents/${alert.event_id}`, { signal: controller.signal });
        if (response.ok) setActivity((await response.json()).incident_activity);
      } catch {
        // The live alert remains visible during an interrupted activity request.
      }
    }
    refresh();
    const timer = setInterval(refresh, 10000);
    return () => { controller.abort(); clearInterval(timer); };
  }, [alert.event_id, alert.experiment_id]);
  return (
    <>
      <header className="page-heading">
        <a className="ticket-back" href="#tickets">‹ All tickets</a>
        <h1>Ticket · {alert.machine_id}</h1>
        <p>{alert.fault_label || 'Unclassified'} · {formatTime(alert.timestamp)}
          {alert.recording_id && ` · ${alert.recording_id}`}</p>
        <DetectorSummary detector={alert.detector} />
        <ModelProvenance provenance={alert.detector?.provenance} />
        {activity && <p>{activity.resolved ? 'Recovered' : 'Recovery pending'} · {activity.abnormal_windows} abnormal windows linked to this ticket</p>}
      </header>
      <section className="log-panel ticket-panel" aria-label="Ticket details">
        <div className="ticket-panel-heading">
          <h2>Readings at detection</h2>
          <TicketStatus result={result} announce />
        </div>
        <dl className="ticket-readings">
          <SensorReadingItems reading={alert} />
          <div><dt>Sample ID</dt><dd className="reference" title={alert.sensor_event_id}>
            {alert.sensor_event_id?.slice(0, 8) ?? '—'}
          </dd></div>
        </dl>
        {result?.status === 'ready' && (
          <div className="ticket-explanation">
            <div className="ticket-explanation-toolbar"><IncidentEvidence key={alert.event_id} incidentId={alert.event_id} /></div>
            <ExplanationDetails result={result} />
          </div>
        )}
      </section>
    </>
  );
}

function ModelProvenance({ provenance }) {
  if (!provenance) return null;
  const fields = [
    ['Registered model', provenance.registered_model_name],
    ['Registry version', provenance.registry_version],
    ['MLflow run ID', provenance.mlflow_run_id],
    ['Evaluation Git commit', provenance.evaluation_git_commit],
    ['SKAB revision', provenance.skab_revision],
  ];
  return (
    <details className="model-provenance">
      <summary>Detector provenance · Registry version {provenance.registry_version}</summary>
      <dl>
        {fields.map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd className="reference">{value}</dd></div>
        ))}
      </dl>
      {provenance.evaluation_worktree_dirty && <p>The evaluation included uncommitted changes.</p>}
    </details>
  );
}

function SavedTicket({ incidentPath, explanations }) {
  const [ticket, setTicket] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/incidents/${incidentPath}`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(response.status === 404
          ? 'This ticket was not found.' : 'This ticket is temporarily unavailable.');
        return response.json();
      })
      .then(setTicket)
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [incidentPath]);

  if (ticket) {
    return <TicketDetails alert={ticket.alert} result={explanations.get(ticket.alert.event_id) ?? ticket.result} />;
  }
  return (
    <header className="page-heading">
      <a className="ticket-back" href="#tickets">‹ All tickets</a>
      <h1>Ticket</h1>
      <p role="status">{error || 'Loading ticket…'}</p>
    </header>
  );
}

/** Show recent tickets or the ticket selected in the URL. */
export function TicketPage({ tickets, explanations, selected, incidentPath }) {
  if (selected) return <TicketDetails alert={selected.alert} result={explanations.get(selected.alert.event_id)} />;
  if (incidentPath) return <SavedTicket key={incidentPath} incidentPath={incidentPath} explanations={explanations} />;

  return (
    <>
      <header className="page-heading">
        <h1>Tickets</h1>
        <p>Alerts recorded in this monitoring session.</p>
      </header>
      <section className="log-panel ticket-panel" aria-label="Ticket list">
        {tickets.length === 0 ? <p className="ticket-empty">No alerts yet.</p> : (
          <ul className="ticket-list">
            {tickets.map(({ alert, unread }) => (
              <li key={alert.event_id}>
                <a href={ticketHref(alert.event_id)}>
                  <div>
                    <strong>{alert.machine_id}</strong>
                    <span className="ticket-list-time">{alert.fault_label || 'Unclassified'}</span>
                    <span className="ticket-list-time">{formatTime(alert.timestamp)}</span>
                    {unread && <span className="ticket-new">New</span>}
                  </div>
                  <TicketStatus result={explanations.get(alert.event_id)} />
                </a>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
