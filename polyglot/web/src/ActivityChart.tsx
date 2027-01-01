import {useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent} from 'react';
import type {Action, Day} from './api';
import {day as dayLabel, number} from './format';

export const ACTIONS: {key: Action; label: string}[] = [
  {key: 'forge', label: 'Added'}, {key: 'correct', label: 'Corrected'}, {key: 'invalidate', label: 'Invalidated'},
];
const HEIGHT = 220, TOP = 12, BOTTOM = 26, LEFT = 40, GAP = 2, RADIUS = 4;

function ticks(max: number): number[] {
  const rough = Math.max(max, 1) / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(1, [1, 2, 5, 10].map(n => n * power).find(n => n >= rough) ?? 1);
  return Array.from({length: Math.ceil(Math.max(max, 1) / step) + 1}, (_, i) => i * step);
}

/** A bar segment; only the top of a stack has rounded corners. */
function segment(x: number, y: number, width: number, height: number, top: boolean): string {
  const r = top ? Math.min(RADIUS, width / 2, height) : 0;
  return `M${x} ${y + height}V${y + r}Q${x} ${y} ${x + r} ${y}H${x + width - r}Q${x + width} ${y} ${x + width} ${y + r}V${y + height}Z`;
}

export function ActivityChart({days}: {days: Day[]}) {
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  const [active, setActive] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  useEffect(() => {
    if (!frame.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(260, Math.round(entry.contentRect.width))));
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, [table]);

  const totals = useMemo(() => days.map(d => d.forge + d.correct + d.invalidate), [days]);
  const total = totals.reduce((a, b) => a + b, 0);
  const scale = ticks(Math.max(0, ...totals));
  const top = scale[scale.length - 1];
  const band = (width - LEFT) / days.length;
  const bar = Math.min(24, Math.max(2, band - Math.max(2, band * .3)));
  const y = (value: number) => TOP + (HEIGHT - TOP - BOTTOM) * (1 - value / top);
  const every = Math.ceil(days.length / Math.max(2, Math.floor((width - LEFT) / 72)));
  const current = active === null ? null : days[Math.min(active, days.length - 1)];

  const point = (event: PointerEvent<SVGSVGElement>) => {
    const x = event.clientX - event.currentTarget.getBoundingClientRect().left - LEFT;
    setActive(Math.min(days.length - 1, Math.max(0, Math.floor(x / band))));
  };
  const keys = (event: KeyboardEvent) => {
    const from = active ?? days.length;
    const to = {ArrowLeft: from - 1, ArrowRight: active === null ? 0 : from + 1, Home: 0, End: days.length - 1}[event.key];
    if (event.key === 'Escape') setActive(null);
    if (to === undefined) return;
    event.preventDefault();
    setActive(Math.min(days.length - 1, Math.max(0, to)));
  };

  return <figure className="chart">
    <figcaption>
      <h3>Ledger events per day</h3>
      <ul className="legend">{ACTIONS.map(a => <li key={a.key}><i className={`swatch ${a.key}`}/>{a.label}</li>)}</ul>
      <button type="button" className="quiet" aria-pressed={table} onClick={() => setTable(!table)}>{table ? 'Show chart' : 'Show table'}</button>
    </figcaption>
    {table ? <div className="scroll"><table><thead><tr><th>Day</th>{ACTIONS.map(a => <th key={a.key} className="num">{a.label}</th>)}</tr></thead>
      <tbody>{days.map((d, i) => ({d, n: totals[i]})).filter(r => r.n > 0).reverse().map(({d}) => <tr key={d.day}><td>{dayLabel(d.day)}</td>{ACTIONS.map(a => <td key={a.key} className="num">{number.format(d[a.key])}</td>)}</tr>)}
        {total === 0 && <tr><td colSpan={4} className="muted">No events in this range.</td></tr>}</tbody></table></div>
      : <div ref={frame} className="plot" tabIndex={0} role="group" onKeyDown={keys} onBlur={() => setActive(null)}
          aria-label={`${number.format(total)} ledger events over ${days.length} days. Use the arrow keys to read each day.`}>
        <svg width={width} height={HEIGHT} aria-hidden="true" onPointerMove={point} onPointerLeave={() => setActive(null)}>
          {scale.map(value => <g key={value}>
            <line className={value === 0 ? 'baseline' : 'grid'} x1={LEFT} x2={width} y1={y(value)} y2={y(value)}/>
            <text x={LEFT - 8} y={y(value)} dy=".32em" textAnchor="end">{number.format(value)}</text>
          </g>)}
          {days.map((d, i) => {
            const x = LEFT + band * i + (band - bar) / 2;
            const shown = ACTIONS.filter(a => d[a.key] > 0);
            let base = 0;
            return <g key={d.day} className={active === i ? 'bar on' : 'bar'}>
              {active === i && <rect className="hover" x={LEFT + band * i} y={TOP} width={band} height={HEIGHT - TOP - BOTTOM}/>}
              {shown.map((a, n) => {
                const from = y(base) - (n ? GAP : 0);
                base += d[a.key];
                return <path key={a.key} className={a.key} d={segment(x, y(base), bar, Math.max(1, from - y(base)), n === shown.length - 1)}/>;
              })}
              {(days.length - 1 - i) % every === 0 && <text x={x + bar / 2} y={HEIGHT - 8} textAnchor={i === days.length - 1 && band < 40 ? 'end' : 'middle'}>{dayLabel(d.day)}</text>}
            </g>;
          })}
        </svg>
        {total === 0 && <p className="overlay">No ledger events in this range.</p>}
        <div aria-live="polite">{current && active !== null && <div className="tooltip" style={{left: Math.min(width - 168, Math.max(LEFT, LEFT + band * (active + .5) - 80))}}>
          <b>{dayLabel(current.day)}</b>
          {ACTIONS.map(a => <div key={a.key}><i className={`key ${a.key}`}/><strong>{number.format(current[a.key])}</strong> {a.label.toLowerCase()}</div>)}
        </div>}</div>
      </div>}
  </figure>;
}
