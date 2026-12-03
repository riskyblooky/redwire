/**
 * Test case detection results (docs/configurable-statuses.md §3): whether the
 * blue team caught a test, separate from whether the attack worked. Admins
 * configure the list (label, colour, order); what a result means for stats
 * is its `outcome`. Mirrors backend/utils/status_roles.py DETECTION_*.
 */

import type { CSSProperties } from 'react';

export type DetectionOutcome = 'detected' | 'partial' | 'missed' | 'not_assessed';

export interface DetectionResultDef {
    key: string;
    label: string;
    color: string;
    sort_order: number;
    outcome: DetectionOutcome;
    /** NOT_ASSESSED: where every test case starts; renamable, not deletable. */
    is_default?: boolean;
    usage?: number | null;
}

export const DETECTION_DEFAULT_KEY = 'NOT_ASSESSED';

export const DEFAULT_DETECTION_RESULTS: DetectionResultDef[] = [
    { key: 'DETECTED', label: 'Detected', color: '#10b981', sort_order: 1, outcome: 'detected' },
    { key: 'PARTIAL', label: 'Partially Detected', color: '#f59e0b', sort_order: 2, outcome: 'partial' },
    { key: 'NOT_DETECTED', label: 'Not Detected', color: '#ef4444', sort_order: 3, outcome: 'missed' },
    { key: 'NOT_ASSESSED', label: 'Not Assessed', color: '#64748b', sort_order: 4, outcome: 'not_assessed', is_default: true },
];

export const DETECTION_OUTCOME_LABELS: Record<DetectionOutcome, string> = {
    detected: 'Detected',
    partial: 'Partial',
    missed: 'Missed',
    not_assessed: 'Not assessed',
};

export interface DetectionResults {
    list: DetectionResultDef[];
    get(key: string | null | undefined): DetectionResultDef | undefined;
    label(key: string | null | undefined): string;
    color(key: string | null | undefined): string;
    outcome(key: string | null | undefined): DetectionOutcome;
    badgeStyle(key: string | null | undefined): CSSProperties;
}

export function buildDetectionResults(rows: DetectionResultDef[]): DetectionResults {
    const list = [...rows].sort((a, b) => a.sort_order - b.sort_order || a.key.localeCompare(b.key));
    const by = new Map(list.map(r => [r.key, r]));
    const key = (k: string | null | undefined) => k || DETECTION_DEFAULT_KEY;
    const color = (k: string | null | undefined) => by.get(key(k))?.color ?? '#64748b';
    return {
        list,
        get: k => by.get(key(k)),
        label: k => by.get(key(k))?.label ?? key(k),
        color,
        outcome: k => by.get(key(k))?.outcome ?? 'not_assessed',
        badgeStyle: k => {
            const c = color(k);
            return { color: c, backgroundColor: `${c}1a`, borderColor: `${c}4d` };
        },
    };
}

export const DEFAULT_DETECTION = buildDetectionResults(DEFAULT_DETECTION_RESULTS);
