import React from 'react';
import { ticketHref } from './ticketRoutes.js';

/** Offer a direct link to the latest unread alert and a link to the ticket list. */
export function AlertNotifications({ tickets }) {
  const unread = tickets.filter((ticket) => ticket.unread);
  const latest = unread[0]?.alert;
  const count = unread.length;

  return (
    <div className="notification-controls">
      <div role="status">
        {latest && (
          <a className="new-alert-link" href={ticketHref(latest.event_id)}
            aria-label={`Open new alert ticket for machine ${latest.machine_id}`}>
            Alert · {latest.machine_id}
          </a>
        )}
      </div>
      <a className="notification-bell" href="#tickets"
        aria-label={`Open tickets, ${count} unread ${count === 1 ? 'alert' : 'alerts'}`}>
        <span className="bell-shape" aria-hidden="true" />
        {count > 0 && <span className="notification-count" aria-hidden="true">{count > 99 ? '99+' : count}</span>}
      </a>
    </div>
  );
}
