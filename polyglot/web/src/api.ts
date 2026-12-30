import {useCallback, useEffect, useRef, useState} from 'react';

export type Action = 'forge' | 'correct' | 'invalidate';
export type Day = {day: string} & Record<Action, number>;
export interface LedgerEvent {
  id: number; namespace: string; subject: string; action: Action; claim: string; truncated: boolean; reason: string;
  reviewer: string; event_hash: string; at_ms: number; governed: boolean; evaluators: string[]; artifacts: number;
}
export interface ChangeRequest {
  digest: string; state: 'authorized' | 'committed' | 'rejected'; kind: string; namespace: string; subject: string;
  owner: string | null; detail: string; event_id: number | null; created_ms: number; at_ms: number;
}
export interface Score {agent: string; domain: string; revision: string; score: number; samples: number; benchmarks: number}
export interface Source {file: string; state: 'ok' | 'missing' | 'unreadable'; detail?: string}
export interface Snapshot {
  version: 1;
  sources: Record<string, Source>;
  integrity: {
    state: 'checking' | 'ok' | 'failed' | 'error' | 'missing'; checked_ms?: number; detail?: string; changes?: number;
    failure_count?: number; ledger?: {ok: boolean; entries?: number; failed_id?: number};
  };
  alerts: {level: 'critical' | 'serious' | 'warning'; title: string; action: string}[];
  ledger: {active_claims: number; entries: number; namespaces: string[]; activity: Day[]; events: LedgerEvent[]} | null;
  governance: {
    requests: ChangeRequest[]; states: Partial<Record<ChangeRequest['state'], number>>; interrupted: number;
    approvals: {id: string; owner: string; subject_hash: string; expires_ms: number}[];
    benchmarks: {suite: string; revision: string; samples: number; accuracy: number; at_ms: number}[];
  } | null;
  identities: {id: string; label: string; role: string; enabled: number; revoked_ms: number | null; revocation_reason: string | null}[] | null;
  working: {active: number; sessions: number; next_expiry_ms: number | null} | null;
  journal: {id: number; namespace: string; source: string; topic: string; at_ms: number}[] | null;
  cognition: {namespace: string; domain: string; samples: number; brier: number}[] | null;
  knowledge: {states: Record<string, number>; open: {id: number; namespace: string; subject: string; reason: string; state: string; attempts: number}[]} | null;
  observer: {scanned_ms: number | null; findings: Finding[]} | null;
  regressions: {scores: Score[]; proposals: {id: number; agent: string; domain: string; baseline_revision: string; candidate_revision: string}[]} | null;
}

export interface Finding {id: number; kind: string; level: 'serious' | 'warning' | 'info'; namespace: string; subject: string; detail: string; action: string; since_ms: number}

export type Status = 'connecting' | 'live' | 'paused' | 'offline' | 'locked';
export interface Filter {days: 7 | 30 | 90; namespace: string}

const POLL_MS = 5000;
const TOKEN_KEY = 'poi-dashboard-token';

/** Take the token from the link once, then drop it from the address bar and history. */
export function initialToken(): string {
  const token = new URLSearchParams(location.hash.slice(1)).get('token');
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
    history.replaceState(null, '', location.pathname);
  }
  return token ?? sessionStorage.getItem(TOKEN_KEY) ?? '';
}

export function useSnapshot(filter: Filter) {
  const [token, setToken] = useState(initialToken);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [status, setStatus] = useState<Status>(token ? 'connecting' : 'locked');
  const [syncedAt, setSyncedAt] = useState(0);
  const [stale, setStale] = useState(false); // showing the previous filter's data
  const [paused, setPaused] = useState(false);
  const [manual, setManual] = useState(0);
  const etag = useRef('');

  useEffect(() => {
    etag.current = '';
    setStale(true);
  }, [filter.days, filter.namespace, token]);

  useEffect(() => {
    if (!token) return;
    const abort = new AbortController();
    let timer = 0;
    const load = async () => {
      window.clearTimeout(timer);
      if (document.hidden) return; // resumes on visibilitychange
      try {
        const query = new URLSearchParams({days: String(filter.days)});
        if (filter.namespace) query.set('namespace', filter.namespace);
        const headers: Record<string, string> = {Authorization: `Bearer ${token}`};
        if (etag.current) headers['If-None-Match'] = etag.current;
        const response = await fetch(`/api/v1/state?${query}`, {headers, cache: 'no-store', signal: abort.signal});
        if (response.status === 401) {
          sessionStorage.removeItem(TOKEN_KEY);
          setToken('');
          setStatus('locked');
          return;
        }
        if (response.status !== 304) {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          const next = await response.json() as Snapshot;
          if (abort.signal.aborted) return;
          etag.current = response.headers.get('ETag') ?? '';
          setSnapshot(next);
        }
        setStale(false);
        setSyncedAt(Date.now());
        setStatus(paused ? 'paused' : 'live');
      } catch {
        if (abort.signal.aborted) return;
        setStatus('offline');
      }
      if (!paused) timer = window.setTimeout(load, POLL_MS);
    };
    void load();
    document.addEventListener('visibilitychange', load);
    return () => {
      abort.abort();
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', load);
    };
  }, [token, filter.days, filter.namespace, paused, manual]);

  const unlock = useCallback((value: string) => {
    sessionStorage.setItem(TOKEN_KEY, value);
    setStatus('connecting');
    setToken(value);
  }, []);
  return {
    snapshot, status, syncedAt, stale, paused, unlock,
    togglePause: useCallback(() => setPaused(value => !value), []),
    refresh: useCallback(() => setManual(value => value + 1), []),
  };
}
