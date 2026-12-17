import { useCallback, useEffect, useState } from 'react';

const MAX_EVENTS = 100;
const MAX_TICKETS = 100;

/** Subscribe to the live stream and retain logs, tickets, and explanations. */
export function useLiveStream() {
  const [status, setStatus] = useState('connecting');
  const [performance, setPerformance] = useState(null);
  const [sensorReadingsReceived, setSensorReadingsReceived] = useState(0);
  const [events, setEvents] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [explanations, setExplanations] = useState(() => new Map());

  /** Clear the unread badge for a ticket when it is opened. */
  const markTicketRead = useCallback((id) => {
    setTickets((current) => current.map((ticket) =>
      ticket.alert.event_id === id && ticket.unread ? { ...ticket, unread: false } : ticket
    ));
  }, []);

  useEffect(() => {
    let socket;
    let retry;
    let disposed = false;

    /** Open the same-origin socket and retry after a disconnect. */
    function connect() {
      const url = new URL('/ws', window.location.href);
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
      socket = new WebSocket(url);
      socket.onopen = () => setStatus('connected');
      socket.onmessage = (message) => {
        try {
          const event = JSON.parse(message.data);
          if (event?.type === 'model.performance.updated') {
            setPerformance(event.payload);
          } else if (event?.type === 'explanation' && event.payload?.alert_event_id) {
            setExplanations((current) => {
              const next = new Map(current);
              next.delete(event.payload.alert_event_id);
              next.set(event.payload.alert_event_id, event.payload);
              if (next.size > MAX_EVENTS) next.delete(next.keys().next().value);
              return next;
            });
          } else if (event?.payload?.event_id && ['sensor', 'alert'].includes(event.type)) {
            setEvents((current) => [event, ...current.filter(
              (row) => row.payload.event_id !== event.payload.event_id
            )].slice(0, MAX_EVENTS));
            if (event.type === 'sensor') {
              setSensorReadingsReceived((total) => total + 1);
            } else {
              const alert = event.payload;
              setTickets((current) => current.some((ticket) => ticket.alert.event_id === alert.event_id)
                ? current
                : [{ alert, unread: true }, ...current].slice(0, MAX_TICKETS));
            }
          }
        } catch (error) {
          console.warn('Ignoring an invalid WebSocket event', error);
        }
      };
      socket.onclose = () => {
        if (disposed) return;
        setStatus('reconnecting');
        retry = window.setTimeout(connect, 2000);
      };
    }

    connect();
    return () => {
      disposed = true;
      window.clearTimeout(retry);
      socket.onopen = null;
      socket.onmessage = null;
      socket.onclose = null;
      socket.close();
    };
  }, []);

  return { status, events, tickets, explanations, markTicketRead, performance, sensorReadingsReceived };
}
