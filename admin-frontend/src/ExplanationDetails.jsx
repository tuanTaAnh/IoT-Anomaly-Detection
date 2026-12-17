import React from 'react';

const contextLabels = {
  hardcoded_demo: 'Simulated context',
  postgresql: 'PostgreSQL demo records',
};

/** Render a list of suggestions with the source ID for each item. */
function EvidenceList({ items }) {
  if (!items.length) return <p>There is not enough evidence to identify a cause.</p>;
  return (
    <ul>
      {items.map(({ text, evidence_id }, index) => (
        <li key={index}>{text} <span className="reference">[{evidence_id}]</span></li>
      ))}
    </ul>
  );
}

/** Show the generated explanation as text, with its model and context provenance. */
export function ExplanationDetails({ result }) {
  const explanation = result.explanation;
  return (
    <div className="explanation-details">
      <h3>Alert explanation</h3>
      <p className="explanation-state">
        {result.model} · {contextLabels[result.context_source] ?? 'Event context'}
      </p>
      <dl>
        <dt>Observed readings</dt><dd>{explanation.observed_condition}</dd>
        <dt>Possible causes</dt><dd><EvidenceList items={explanation.possible_causes} /></dd>
        <dt>Recommended checks</dt><dd><EvidenceList items={explanation.next_steps} /></dd>
        <dt>Missing information</dt><dd>{explanation.missing_information}</dd>
      </dl>
    </div>
  );
}
