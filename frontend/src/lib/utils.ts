import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
    return twMerge(clsx(inputs));
}

/**
 * A calendar date ("YYYY-MM-DD", e.g. from <input type="date"> or a by-day
 * series) as local midnight. new Date("YYYY-MM-DD") is UTC midnight, which is
 * the previous day anywhere west of UTC. Other strings parse as new Date(),
 * which reads a zone-less datetime as local: right for the backend's
 * WallClock values (engagement / phase dates, calendar times), which have no
 * zone by design. Never pass those to parseUTCDate.
 */
export function parseDateOnly(dateStr: string): Date {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateStr);
    return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : new Date(dateStr);
}

/**
 * Parse a backend instant (created_at, updated_at, ...: schemas/base.py
 * Instant) as UTC. Response models always send these with Z; the Z is added
 * here only for strings that skip them (WebSocket payloads, JSON blobs).
 * Wall-clock values (engagement dates, calendar times) are NOT instants:
 * use parseDateOnly, or they shift by the viewer's UTC offset.
 */
export function parseUTCDate(dateStr: string): Date {
    // If it already has timezone info, parse as-is
    if (dateStr.endsWith('Z') || /[+-]\d{2}:\d{2}$/.test(dateStr)) {
        return new Date(dateStr);
    }
    // Otherwise append Z to force UTC interpretation
    return new Date(dateStr + 'Z');
}

/**
 * "just now" / "5m ago" / "3h ago" / "4d ago" for a backend instant, then
 * the local date once it's `absoluteAfterDays` old. Empty for no value.
 */
export function timeAgo(value?: string | Date | null, absoluteAfterDays = 30): string {
    if (!value) return '';
    const date = value instanceof Date ? value : parseUTCDate(value);
    const mins = Math.floor(Math.max(0, Date.now() - date.getTime()) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    const days = Math.floor(hours / 24);
    if (days < absoluteAfterDays) return `${days}d ago`;
    return date.toLocaleDateString();
}

/** Compact relative time for narrow columns: "now", "5m", "3h", "2d" ('—' for none). */
export function timeAgoShort(value?: string | Date | null): string {
    if (!value) return '—';
    const date = value instanceof Date ? value : parseUTCDate(value);
    const secs = Math.max(0, (Date.now() - date.getTime()) / 1000);
    if (secs < 60) return 'now';
    if (secs < 3600) return `${Math.floor(secs / 60)}m`;
    if (secs < 86400) return `${Math.floor(secs / 3600)}h`;
    return `${Math.floor(secs / 86400)}d`;
}

/**
 * A byte count for display: "512 B", "1.5 KB", "3.2 MB", "1.0 GB" (binary,
 * 1024-based; '—' when unknown).
 */
export function formatBytes(bytes?: number | null): string {
    if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return '—';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let value = bytes;
    let i = 0;
    while (value >= 1024 && i < units.length - 1) {
        value /= 1024;
        i++;
    }
    return i === 0 ? `${value} B` : `${value.toFixed(1)} ${units[i]}`;
}

/**
 * The word for a count: pluralize(1, 'finding') → "finding",
 * pluralize(3, 'finding') → "findings", pluralize(2, 'entry', 'entries').
 * Returns the word only, so callers write `${n} ${pluralize(n, 'item')}`.
 */
export function pluralize(count: number, word: string, plural?: string): string {
    return count === 1 ? word : (plural ?? `${word}s`);
}
