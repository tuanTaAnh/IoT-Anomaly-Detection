import React, { useEffect, useState } from 'react';
import { AlertNotifications } from './AlertNotifications.jsx';
import { BenchmarkPage } from './BenchmarkPage.jsx';
import { EventLog } from './EventLog.jsx';
import { ModelPerformance } from './ModelPerformance.jsx';
import { MonitorSummary } from './MonitorSummary.jsx';
import { StatisticsPage } from './StatisticsPage.jsx';
import { StreamingControl } from './StreamingControl.jsx';
import { TicketPage } from './TicketPage.jsx';
import { ticketHref, useDashboardLocation } from './ticketRoutes.js';
import { useLiveStream } from './useLiveStream.js';

const STATUS_LABEL = {
  connecting: 'Connecting',
  connected: 'Connected',
  reconnecting: 'Reconnecting',
};

/** Render the live workspace and filter its retained events locally. */
export function LiveMonitor() {
  const { status, events, tickets, explanations, markTicketRead, performance, sensorReadingsReceived } = useLiveStream();
  const hash = useDashboardLocation();
  const detailRequested = hash.startsWith('#tickets/');
  const showTickets = hash === '#tickets' || detailRequested;
  const showPerformance = ['#model-performance', '#statistics/model-performance'].includes(hash);
  const showStatistics = hash === '#statistics' || showPerformance;
  const showBenchmark = hash === '#benchmark';
  const selected = detailRequested
    ? tickets.find(({ alert }) => ticketHref(alert.event_id) === hash)
    : undefined;
  const selectedId = selected?.alert.event_id;
  const [machine, setMachine] = useState('');
  const [eventType, setEventType] = useState('');
  const machines = [...new Set(events.map(({ payload }) => payload.machine_id))].sort();
  const machineOptions = machine && !machines.includes(machine) ? [...machines, machine] : machines;
  const visibleEvents = events.filter(({ type, payload }) =>
    (!machine || payload.machine_id === machine) && (!eventType || type === eventType)
  );

  useEffect(() => {
    if (selectedId) markTicketRead(selectedId);
  }, [selectedId, markTicketRead]);

  return (
    <div className="dashboard">
      <header className="topbar">
        <a className="brand" href="#monitor">
          <span className="brand-mark" aria-hidden="true">II</span>
          Industrial IoT
        </a>
        <div className="topbar-actions">
          <span className={`status ${status}`} role="status">{STATUS_LABEL[status]}</span>
          <AlertNotifications tickets={tickets} />
        </div>
      </header>
      <aside className="sidebar">
        <nav aria-label="Main navigation">
          <a className="nav-link" href="#monitor" aria-current={showTickets || showStatistics || showPerformance || showBenchmark ? undefined : 'page'}>
            <span className="monitor-icon" aria-hidden="true" /> Monitor
          </a>
          <a className="nav-link" href="#statistics" aria-current={showStatistics ? 'page' : undefined}>
            <span className="statistics-icon" aria-hidden="true">▥</span> Statistics
          </a>
          <a className="nav-link" href="#tickets" aria-current={showTickets ? 'page' : undefined}>
            <span className="ticket-icon" aria-hidden="true" /> Ticket
          </a>
          <a className="nav-link" href="#benchmark" aria-current={showBenchmark ? 'page' : undefined}>
            <span className="benchmark-icon" aria-hidden="true">☷</span> Benchmark
          </a>
        </nav>
      </aside>
      <main id={showPerformance ? 'model-performance' : showBenchmark ? 'benchmark' : showStatistics ? 'statistics' : showTickets ? 'tickets' : 'monitor'} className="workspace">
        {showStatistics ? <>
          <nav className="statistics-tabs" aria-label="Statistics views">
            <a href="#statistics" aria-current={!showPerformance ? 'page' : undefined}>System Activity</a>
            <a href="#statistics/model-performance" aria-current={showPerformance ? 'page' : undefined}>Model Performance</a>
          </nav>
          {showPerformance ? <ModelPerformance connection={status} liveUpdate={performance}
            latestReading={events.find(({ type }) => type === 'sensor')?.payload} /> : <StatisticsPage />}
        </> : showBenchmark ? <BenchmarkPage /> : showTickets ? (
          <TicketPage tickets={tickets} explanations={explanations} selected={selected}
            incidentPath={detailRequested ? hash.slice("#tickets/".length) : null} />
        ) : (
          <>
            <header className="page-heading monitor-heading">
              <div>
                <h1>Live Monitor</h1>
                <p>Replayed SKAB pump measurements and live anomaly alerts.</p>
              </div>
              <StreamingControl />
            </header>
            <MonitorSummary events={events} sensorReadingsReceived={sensorReadingsReceived} machine={machine || machines[0]} />
            <EventLog
              events={visibleEvents}
              explanations={explanations}
              totalEvents={events.length}
              machines={machineOptions}
              machine={machine}
              onMachineChange={setMachine}
              eventType={eventType}
              onEventTypeChange={setEventType}
            />
          </>
        )}
      </main>
    </div>
  );
}
