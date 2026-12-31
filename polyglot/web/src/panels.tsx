import type {ReactNode} from 'react';
import type {ChangeRequest, Finding, LedgerEvent, Score, Snapshot} from './api';
import {ACTIONS} from './ActivityChart';
import {ago, exact, number, until, useNow} from './format';

const actionLabel = Object.fromEntries(ACTIONS.map(a => [a.key, a.label])) as Record<LedgerEvent['action'], string>;
const ICONS = {good: '✓', warning: '!', serious: '!', critical: '✕', idle: '–'} as const;
type Tone = keyof typeof ICONS;

/** Status is always an icon and a word; colour only reinforces it. */
export function Badge({tone, children}: {tone: Tone; children: ReactNode}) {
  return <span className={`badge ${tone}`}><i aria-hidden="true">{ICONS[tone]}</i>{children}</span>;
}

export function Panel({title, note, children, wide}: {title: string; note?: ReactNode; children: ReactNode; wide?: boolean}) {
  return <section className={wide ? 'panel wide' : 'panel'}><header><h3>{title}</h3>{note && <span className="muted">{note}</span>}</header>{children}</section>;
}
export const Empty = ({children}: {children: ReactNode}) => <p className="empty">{children}</p>;

export function Alerts({snapshot}: {snapshot: Snapshot}) {
  const now = useNow();
  const {integrity, alerts} = snapshot;
  const checked = integrity.checked_ms ? `Checked ${ago(integrity.checked_ms, now)}.` : '';
  const [tone, title, detail]: [Tone, string, string] =
    integrity.state === 'ok' ? ['good', 'Ledger and evidence verified', `${number.format(integrity.ledger?.entries ?? 0)} events and ${number.format(integrity.changes ?? 0)} signed changes match. ${checked}`]
    : integrity.state === 'checking' ? ['idle', 'Checking the ledger', 'The first integrity check is running.']
    : ['idle', 'No ledger yet', 'It appears here after the first change is applied.'];
  const failed = integrity.state === 'failed' || integrity.state === 'error'; // already listed as an alert
  return <section className="alerts" aria-label="Status"><ul>
    {alerts.map(alert => <li key={alert.title} className={alert.level}><i aria-hidden="true">{ICONS[alert.level]}</i><div><strong>{alert.title}</strong><span>{alert.action}</span></div></li>)}
    {!failed && <li className={tone}><i aria-hidden="true">{ICONS[tone]}</i><div><strong>{title}</strong><span>{detail}</span></div></li>}
  </ul></section>;
}

export function Tiles({snapshot}: {snapshot: Snapshot}) {
  const now = useNow();
  const {ledger, governance, working} = snapshot;
  const next = governance?.approvals[0];
  const tiles: [string, number | undefined, string][] = [
    ['Active claims', ledger?.active_claims, ledger ? `${number.format(ledger.entries)} ledger events` : 'No ledger yet'],
    ['Signed changes applied', governance?.states.committed ?? (governance ? 0 : undefined), governance ? `${number.format(governance.states.rejected ?? 0)} rejected` : 'No requests yet'],
    ['Unused approvals', governance?.approvals.length, next ? `Next expires ${until(next.expires_ms, now)}` : 'None waiting'],
    ['Working memories', working?.active, working?.next_expiry_ms ? `Next expires ${until(working.next_expiry_ms, now)}` : 'None waiting'],
  ];
  return <dl className="tiles">{tiles.map(([label, value, note]) => <div key={label}><dt>{label}</dt><dd>{value === undefined ? '–' : number.format(value)}</dd><dd className="muted">{note}</dd></div>)}</dl>;
}

const When = ({ms, now}: {ms: number; now: number}) => <time dateTime={new Date(ms).toISOString()} title={exact(ms)}>{ago(ms, now)}</time>;

export function LedgerFeed({events}: {events: LedgerEvent[]}) {
  const now = useNow(10_000);
  if (!events.length) return <Empty>No ledger events in this range. Try a longer range or another namespace.</Empty>;
  return <div className="scroll tall"><table className="feed"><thead><tr><th className="num">Event</th><th>Change</th><th>Subject</th><th>Claim</th><th>Authorized by</th><th>When</th></tr></thead>
    <tbody>{events.map(event => <tr key={event.id}>
      <td className="num" title={`Event hash ${event.event_hash}`}>{event.id}</td>
      <td className="nowrap"><i className={`swatch ${event.action}`}/>{actionLabel[event.action]}</td>
      <td><strong>{event.subject}</strong><small>{event.namespace}</small></td>
      <td className="claim"><p className={event.action === 'invalidate' ? 'struck' : undefined}>{event.claim}{event.truncated && '…'}</p>{event.reason && <small>Reason: {event.reason}</small>}</td>
      <td>{event.governed ? <>{event.reviewer}<small>with {event.evaluators.join(', ')} · {event.artifacts} evidence {event.artifacts === 1 ? 'file' : 'files'}</small></> : <>{event.reviewer}<small>Not signed</small></>}</td>
      <td className="nowrap"><When ms={event.at_ms} now={now}/></td>
    </tr>)}</tbody></table></div>;
}

const STATES: Record<ChangeRequest['state'], [Tone, string]> = {committed: ['good', 'Applied'], rejected: ['critical', 'Rejected'], authorized: ['warning', 'In progress']};
const KINDS: Record<string, string> = {promotion: 'Add', correction: 'Correct', invalidation: 'Invalidate'};

const KIND_LABELS: Record<string, string> = {
  differs: 'Note and claim differ', 'unreviewed-change': 'Unreviewed change', contradiction: 'Contradicting evidence', gap: 'Unanswered question',
  regression: 'Regression', calibration: 'Poor calibration', proposal: 'Waiting for signatures',
};
const LEVELS: Record<Finding['level'], [Tone, string]> = {serious: ['serious', 'Serious'], warning: ['warning', 'Check'], info: ['idle', 'Note']};

export function Findings({observer}: {observer: Snapshot['observer']}) {
  const now = useNow(10_000);
  if (!observer?.scanned_ms) return <Empty>The observer has not run yet. Start it with the observe command.</Empty>;
  return <><p className="muted">Last checked {ago(observer.scanned_ms, now)}</p>{!observer.findings.length ? <Empty>Nothing needs a person.</Empty>
    : <div className="scroll"><table><thead><tr><th className="num">No.</th><th>Level</th><th>Finding</th><th>Detail</th></tr></thead><tbody>{observer.findings.map(finding => <tr key={finding.id}>
      <td className="num">{finding.id}</td><td><Badge tone={LEVELS[finding.level][0]}>{LEVELS[finding.level][1]}</Badge></td>
      <td><strong>{KIND_LABELS[finding.kind] ?? finding.kind}</strong><small>{finding.subject} · {finding.namespace}</small></td>
      <td className="claim">{finding.detail}<small>{finding.action}</small></td></tr>)}</tbody></table></div>}</>;
}

export function Requests({requests}: {requests: ChangeRequest[]}) {
  const now = useNow(10_000);
  if (!requests.length) return <Empty>No signed requests yet. They appear once apply has accepted the signatures.</Empty>;
  return <div className="scroll"><table><thead><tr><th>Request</th><th>State</th><th>Owner</th><th>Updated</th></tr></thead><tbody>{requests.map(request => <tr key={request.digest}>
    <td title={`Request digest ${request.digest}`}><strong>{KINDS[request.kind] ?? request.kind} {request.subject}</strong><small>{request.namespace}{request.event_id !== null && ` · event ${request.event_id}`}</small></td>
    <td><Badge tone={STATES[request.state][0]}>{STATES[request.state][1]}</Badge>{request.detail && <small>{request.detail}</small>}</td>
    <td>{request.owner ?? '–'}</td><td className="nowrap"><When ms={request.at_ms} now={now}/></td>
  </tr>)}</tbody></table></div>;
}

export function Identities({rows}: {rows: NonNullable<Snapshot['identities']>}) {
  if (!rows.length) return <Empty>No identities enrolled. Use the keygen and enroll commands.</Empty>;
  return <div className="scroll"><table><thead><tr><th>Identity</th><th>Role</th><th>State</th></tr></thead><tbody>{rows.map(row => <tr key={row.id}>
    <td><strong>{row.label}</strong><small>{row.id}</small></td><td>{row.role === 'owner' ? 'Owner' : 'Evaluator'}</td>
    <td>{row.enabled ? <Badge tone="good">Active</Badge> : <><Badge tone="idle">Revoked</Badge><small>{row.revoked_ms ? `${exact(row.revoked_ms)}: ` : ''}{row.revocation_reason}</small></>}</td>
  </tr>)}</tbody></table></div>;
}

export function Scores({scores}: {scores: Score[]}) {
  if (!scores.length) return <Empty>No held-out evaluations recorded.</Empty>;
  const groups = new Map<string, Score[]>();
  for (const score of scores) {
    const key = `${score.agent} · ${score.domain}`;
    groups.set(key, [...groups.get(key) ?? [], score]);
  }
  return <div className="scores">{[...groups].map(([name, rows]) => <div key={name}><h4>{name}</h4><ol>{rows.map(row =>
    <li key={row.revision} tabIndex={0} title={`${row.samples} evaluations across ${row.benchmarks} benchmarks`} aria-label={`${row.revision}: ${row.score.toFixed(3)}, ${row.samples} evaluations across ${row.benchmarks} benchmarks`}>
      <span>{row.revision}</span><svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true"><rect className="track" width="100" height="10"/><rect className="fill" width={row.score * 100} height="10"/></svg><b>{row.score.toFixed(3)}</b></li>)}</ol></div>)}
    <p className="muted">Mean score from 0 to 1, oldest revision first.</p></div>;
}

export function Quality({snapshot}: {snapshot: Snapshot}) {
  const calibration = snapshot.cognition ?? [], benchmarks = snapshot.governance?.benchmarks ?? [];
  if (!calibration.length && !benchmarks.length) return <Empty>No predictions or approved benchmark runs recorded.</Empty>;
  return <div className="scroll"><table><thead><tr><th>Measure</th><th className="num">Samples</th><th className="num">Value</th></tr></thead><tbody>
    {calibration.map(row => <tr key={`c${row.namespace}/${row.domain}`}><td><strong>{row.domain}</strong><small>{row.namespace} · Brier score, lower is better</small></td><td className="num">{number.format(row.samples)}</td><td className="num">{row.brier.toFixed(3)}</td></tr>)}
    {benchmarks.map(row => <tr key={`b${row.suite}/${row.revision}`}><td><strong>{row.suite}</strong><small>{row.revision} · exact-match accuracy</small></td><td className="num">{number.format(row.samples)}</td><td className="num">{(row.accuracy * 100).toFixed(1)}%</td></tr>)}
  </tbody></table></div>;
}

export function Learning({knowledge}: {knowledge: Snapshot['knowledge']}) {
  if (!knowledge?.open.length) return <Empty>No learning tasks are queued.</Empty>;
  return <div className="scroll"><table><thead><tr><th>Task</th><th>State</th><th className="num">Attempts</th></tr></thead><tbody>{knowledge.open.map(task => <tr key={task.id}>
    <td><strong>{task.subject}</strong><small>{task.reason}</small></td><td>{task.state === 'leased' ? 'Running' : 'Queued'}</td><td className="num">{task.attempts}</td></tr>)}</tbody></table></div>;
}

export function Journal({events}: {events: Snapshot['journal']}) {
  const now = useNow(10_000);
  if (!events?.length) return <Empty>No learning-cycle events yet.</Empty>;
  return <div className="scroll"><table><thead><tr><th>Event</th><th>Source</th><th>When</th></tr></thead><tbody>{events.map(event => <tr key={event.id}>
    <td><strong>{event.topic}</strong><small>{event.namespace}</small></td><td>{event.source}</td><td className="nowrap"><When ms={event.at_ms} now={now}/></td></tr>)}</tbody></table></div>;
}
