import { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { apiErrorMessage, get } from '../services/api';

const Context = createContext(null);
const STORAGE_KEY = 'wattwise.activeConnectionId';
const readSaved = () => {
  try { return globalThis.localStorage?.getItem(STORAGE_KEY) || ''; }
  catch { return ''; }
};
const writeSaved = (value) => {
  try {
    if (!globalThis.localStorage) return;
    if (value) globalThis.localStorage.setItem(STORAGE_KEY, value);
    else globalThis.localStorage.removeItem(STORAGE_KEY);
  } catch { /* Storage can be unavailable in private or test contexts. */ }
};

export function ConnectionProvider({ children }) {
  const [connections, setConnections] = useState([]);
  const [selectedId, setSelectedIdState] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const setSelectedId = (value) => {
    const next = value == null ? '' : String(value);
    setSelectedIdState(next);
    writeSaved(next);
  };

  const refresh = async () => {
    setLoading(true);
    try {
      const items = await get('/connections');
      setConnections(items);
      setError('');
      const saved = readSaved();
      if (saved && items.some((item) => String(item.id) === saved)) {
        setSelectedIdState(saved);
      } else if (items.length) {
        const next = String(items[0].id);
        setSelectedIdState(next);
        writeSaved(next);
      } else {
        setSelectedId('');
      }
    } catch (requestError) {
      setConnections([]);
      setSelectedIdState('');
      setError(apiErrorMessage(requestError, 'Could not load electricity connections. Check the backend connection.'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { refresh(); }, []);
  const activeConnection = connections.find((item) => String(item.id) === selectedId) || null;
  const value = useMemo(() => ({ connections, selectedId, setSelectedId, activeConnection, loading, error, refresh }), [connections, selectedId, activeConnection, loading, error]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useConnections() {
  const value = useContext(Context);
  if (!value) throw new Error('useConnections must be used inside ConnectionProvider.');
  return value;
}
