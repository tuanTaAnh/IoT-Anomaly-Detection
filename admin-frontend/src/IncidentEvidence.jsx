import React, { useEffect, useRef, useState } from 'react';
import { DetectorSummary, SensorReadingItems } from './SensorReadings.jsx';
import './incident-evidence.css';

/** Display the captured sensor reading, machine records, and retrieved documents. */
function EvidenceSummary({ evidence }) {
  const { asset, maintenance_history: tickets } = evidence.database_context;
  const { reading, rag_documents: documents = [] } = evidence;

  return (
    <div className="evidence-summary">
      <section>
        <h3>Sensor and detector</h3>
        <dl className="ticket-readings"><SensorReadingItems reading={reading} /></dl>
        <p><time dateTime={reading.timestamp}>{reading.timestamp}</time> · <span className="reference">{reading.evidence_id}</span></p>
        {reading.source_timestamp && <p>SKAB source time: {reading.source_timestamp}</p>}
        <p>{evidence.alert_category ?? evidence.simulated_fault_category}</p>
        {typeof evidence.detector === 'string' ? <p>{evidence.detector}</p> : <DetectorSummary detector={evidence.detector} />}
      </section>
      <section>
        <h3>Machine and production line</h3>
        <p><strong>{asset.machine_name}</strong> ({evidence.machine_id}) · {asset.machine_type}</p>
        {asset.model_name && <p>{asset.manufacturer} {asset.model_name} · Revision {asset.model_revision} · {asset.production_year}</p>}
        <p>{asset.line_name} ({asset.line_id}) · {asset.factory_name} · <span className="reference">{asset.evidence_id}</span></p>
      </section>
      <section>
        <h3>PostgreSQL maintenance history ({tickets.length})</h3>
        {tickets.length === 0 && <p>No maintenance records in this input.</p>}
        {tickets.map((ticket) => (
          <details key={ticket.evidence_id}>
            <summary><span className="reference">{ticket.evidence_id}</span> · {ticket.symptom}</summary>
            <p>Historical finding: {ticket.confirmed_cause}</p>
            {ticket.resolution && <p>Resolution: {ticket.resolution}</p>}
            <p>Closed {ticket.closed_at}{ticket.source_ref && ` · ${ticket.source_ref}`}</p>
          </details>
        ))}
      </section>
      <section>
        <h3>Retrieved RAG documents ({documents.length})</h3>
        {documents.length === 0 && <p>No RAG documents in this input.</p>}
        {documents.map((document) => (
          <details key={document.evidence_id}>
            <summary><span className="reference">{document.evidence_id}</span> · {document.source_file} · {document.document_date}</summary>
            <p className="evidence-document">{document.content}</p>
          </details>
        ))}
      </section>
      <details>
        <summary>Raw evidence JSON</summary>
        <pre>{JSON.stringify(evidence, null, 2)}</pre>
      </details>
    </div>
  );
}

/** Load this ticket's saved evidence when the modal opens. */
export function IncidentEvidence({ incidentId }) {
  const dialog = useRef(null);
  const [isOpen, setIsOpen] = useState(false);
  const [snapshot, setSnapshot] = useState(null);

  useEffect(() => {
    if (!isOpen) return;
    const controller = new AbortController();

    async function loadSnapshot() {
      try {
        const response = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/evidence`, {
          signal: controller.signal, cache: 'no-store',
        });
        if (response.status === 404) return setSnapshot({ message: 'No evidence snapshot was saved for this ticket.' });
        if (!response.ok) throw new Error('Evidence request failed');
        const evidence = await response.json();
        if (!controller.signal.aborted) setSnapshot({ evidence });
      } catch {
        if (!controller.signal.aborted) setSnapshot({ message: 'Could not load evidence. Close this window and try again.' });
      }
    }

    loadSnapshot();
    return () => controller.abort();
  }, [incidentId, isOpen]);

  function openEvidence() {
    setSnapshot(null);
    setIsOpen(true);
    dialog.current.showModal();
  }

  return (
    <>
      <button className="evidence-button" type="button" onClick={openEvidence}>View LLM evidence</button>
      <dialog ref={dialog} className="evidence-dialog" aria-labelledby="evidence-title" onClose={() => setIsOpen(false)}>
        <header>
          <h2 id="evidence-title">LLM evidence</h2>
          <form method="dialog"><button className="evidence-button" type="submit">Close</button></form>
        </header>
        {snapshot?.evidence ? <EvidenceSummary evidence={snapshot.evidence} /> : (
          <p className="evidence-message" role="status">{snapshot?.message ?? 'Loading evidence…'}</p>
        )}
      </dialog>
    </>
  );
}
