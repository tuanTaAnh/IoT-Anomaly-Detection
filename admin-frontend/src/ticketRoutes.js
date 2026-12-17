import { useEffect, useState } from 'react';

/** Build an in-app link without reloading the live WebSocket connection. */
export function ticketHref(alertId) {
  return `#tickets/${encodeURIComponent(alertId)}`;
}

/** Keep the selected view in sync with links and browser navigation. */
export function useDashboardLocation() {
  const [hash, setHash] = useState(() => window.location.hash);

  useEffect(() => {
    function onHashChange() {
      setHash(window.location.hash);
      window.scrollTo(0, 0);
    }

    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  return hash;
}
