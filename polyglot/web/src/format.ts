import {useEffect, useState} from 'react';

const dateTime = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeStyle: 'short'});
const dayLabel = new Intl.DateTimeFormat(undefined, {month: 'short', day: 'numeric'});
export const number = new Intl.NumberFormat();
export const exact = (ms: number) => dateTime.format(ms);
/** Parse YYYY-MM-DD as a local date; new Date(string) would read it as UTC. */
export const day = (iso: string) => {
  const [y, m, d] = iso.split('-').map(Number);
  return dayLabel.format(new Date(y, m - 1, d));
};

function span(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}
export const ago = (ms: number, now: number) => {
  const seconds = Math.floor((now - ms) / 1000);
  return seconds < 5 ? 'just now' : `${span(seconds)} ago`;
};
export const until = (ms: number, now: number) => ms <= now ? 'expired' : `in ${span(Math.ceil((ms - now) / 1000))}`;

/** A clock for relative times. Only the components that use it re-render. */
export function useNow(everyMs = 1000): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(timer);
  }, [everyMs]);
  return now;
}
