import {memo, useEffect, useState, type FormEvent} from 'react';
import {useSnapshot, type Filter, type Snapshot, type Status} from './api';
import {ActivityChart} from './ActivityChart';
import {ago, useNow} from './format';
import {Alerts, Empty, Findings, Identities, Journal, Learning, LedgerFeed, Panel, Quality, Requests, Scores, Tiles} from './panels';

const LABELS: Record<Status, string> = {connecting: 'Connecting', live: 'Live', paused: 'Paused', offline: 'Reconnecting', locked: 'Locked'};

function Sync({status, syncedAt}: {status: Status; syncedAt: number}) {
  const now = useNow();
  return <span className={`sync ${status}`}><i aria-hidden="true"/><span role="status">{LABELS[status]}</span>{syncedAt > 0 && <span className="muted">Updated {ago(syncedAt, now)}</span>}</span>;
}

function Unlock({onSubmit}: {onSubmit: (token: string) => void}) {
  const [value, setValue] = useState('');
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const token = value.trim().split('#token=').pop() ?? '';
    if (token) onSubmit(token);
  };
  return <main className="unlock"><form onSubmit={submit}><h1>PoI Console is locked</h1>
    <p>Each run of the dashboard server has its own access link. Open the link shown in its terminal, or paste it here.</p>
    <label htmlFor="token">Access link or token</label><input id="token" type="password" autoComplete="off" autoFocus value={value} onChange={event => setValue(event.target.value)}/>
    <button type="submit">Unlock</button></form></main>;
}

// Memoized so a new filter value or status change does not redraw every table.
const Panels = memo(function Panels({snapshot}: {snapshot: Snapshot}) {
  const {governance, identities, regressions} = snapshot;
  return <div className="grid">
    <Panel title="Signed requests" wide>{governance ? <Requests requests={governance.requests}/> : <Empty>No signed requests yet.</Empty>}</Panel>
    <Panel title="Identities"><Identities rows={identities ?? []}/></Panel>
    <Panel title="Held-out scores by revision" wide><Scores scores={regressions?.scores ?? []}/></Panel>
    <Panel title="Calibration and benchmarks"><Quality snapshot={snapshot}/></Panel>
    <Panel title="Learning-cycle journal" note="Latest 20" wide><Journal events={snapshot.journal}/></Panel>
    <Panel title="Learning queue"><Learning knowledge={snapshot.knowledge}/></Panel>
  </div>;
});

export function App() {
  const [filter, setFilter] = useState<Filter>({days: 30, namespace: ''});
  const {snapshot, status, syncedAt, stale, paused, unlock, togglePause, refresh} = useSnapshot(filter);
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || (event.target as Element).closest('input,select,textarea')) return;
      if (event.key === 'r') refresh();
      if (event.key === 'p') togglePause();
    };
    document.addEventListener('keydown', keys);
    return () => document.removeEventListener('keydown', keys);
  }, [refresh, togglePause]);

  if (status === 'locked') return <Unlock onSubmit={unlock}/>;
  const ledger = snapshot?.ledger;
  const namespaces = ledger?.namespaces ?? [];
  return <>
    <header className="top"><div><h1>PoI Console</h1><Sync status={status} syncedAt={syncedAt}/></div>
      <div className="actions"><button type="button" onClick={refresh}>Refresh <kbd>R</kbd></button><button type="button" aria-pressed={paused} onClick={togglePause}>{paused ? 'Resume' : 'Pause'} <kbd>P</kbd></button></div></header>
    <main>{!snapshot ? <Empty>{status === 'offline' ? 'The dashboard server is not responding. Retrying every 5 seconds.' : 'Loading…'}</Empty> : <>
      <Alerts snapshot={snapshot}/>
      <Tiles snapshot={snapshot}/>
      <Panel title="Observer"><Findings observer={snapshot.observer}/></Panel>
      <section className={stale ? 'ledger stale' : 'ledger'} aria-busy={stale}>
        <div className="filters"><h2>Ledger</h2>
          <label>Range <select value={filter.days} onChange={event => setFilter({...filter, days: Number(event.target.value) as Filter['days']})}><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option></select></label>
          <label>Namespace <select value={filter.namespace} onChange={event => setFilter({...filter, namespace: event.target.value})}><option value="">All</option>{namespaces.map(name => <option key={name}>{name}</option>)}</select></label></div>
        {ledger ? <><div className="panel"><ActivityChart days={ledger.activity}/></div><Panel title="Events" note="Latest 50 in range"><LedgerFeed events={ledger.events}/></Panel></> : <div className="panel"><Empty>No ledger to show yet.</Empty></div>}
      </section>
      <h2>Governance and learning</h2>
      <Panels snapshot={snapshot}/>
      <footer>Signatures and hashes show who authorized a change and that it is intact, not that a claim is true. This view is read-only.</footer>
    </>}</main></>;
}
