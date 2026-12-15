import { useCallback, useEffect, useState } from 'react';
import { api, errorMessage } from '../services/api';
import type { HistoryResponse } from '../types';
import { useWorkflow } from './useWorkflow';

/** Processing history; reloads after every processing run. */
export function useHistory() {
  const { historyVersion } = useWorkflow();
  const [data, setData] = useState<HistoryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    setLoading(true);
    api
      .history()
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) => setError(errorMessage(e)))
      .finally(() => setLoading(false));
  }, []);

  useEffect(reload, [reload, historyVersion]);
  return { data, loading, error, reload };
}
