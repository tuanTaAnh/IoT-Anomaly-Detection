import { useEffect, useState } from 'react';

/** Poll the selected server-side window without mixing responses from different windows. */
export function useStatistics(window) {
  const [result, setResult] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer;

    async function refresh() {
      try {
        const response = await fetch(`/api/statistics?window=${window}`, { signal: controller.signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (!controller.signal.aborted) setResult({ window, data });
      } catch {
        if (!controller.signal.aborted) setResult((previous) => ({
          window, data: previous?.window === window ? previous.data : null, error: true,
        }));
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 5000);
      }
    }

    refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [window]);

  return result?.window === window ? result : null;
}
