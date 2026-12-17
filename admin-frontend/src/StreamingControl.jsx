import React, { useEffect, useState } from 'react';

/** Read the simulator state or request a new state through the dashboard API. */
async function requestStreaming(options = {}) {
  const response = await fetch('/api/streaming', { cache: 'no-store', ...options });
  if (!response.ok) throw new Error('Machine Simulator is unavailable');
  const { running } = await response.json();
  return running;
}

/** Stop and resume machine replay from the Live Monitor. */
export function StreamingControl() {
  const [running, setRunning] = useState(null);
  const [changing, setChanging] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (changing) return;
    const controller = new AbortController();
    let timer;

    async function checkStreaming() {
      try {
        const current = await requestStreaming({ signal: controller.signal });
        if (!controller.signal.aborted) setRunning(current);
      } catch {
        if (!controller.signal.aborted) setRunning(null);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(checkStreaming, 3000);
      }
    }

    checkStreaming();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [changing]);

  async function toggleStreaming() {
    setChanging(true);
    setError('');
    try {
      setRunning(await requestStreaming({
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ running: !running }),
      }));
    } catch {
      setError('Could not change streaming. Try again.');
    } finally {
      setChanging(false);
    }
  }

  const label = running === null ? 'Streaming unavailable' : running ? 'Stop streaming' : 'Resume streaming';

  return (
    <div className="stream-control">
      <button type="button" className="stream-toggle" disabled={changing || running === null}
        onClick={toggleStreaming}>
        {changing ? 'Updating…' : label}
      </button>
      <p role="status">{error || (running === false ? 'Machine Simulator paused' : '')}</p>
    </div>
  );
}
