/**
 * Pure helpers for finding history across a client's engagements
 * (docs/finding-history.md): relation and outcome choices, how an older
 * finding is named, and the walk-through grouped by earlier engagement.
 */
import type { FindingLinkRelation, PreviousFindingRef } from './hooks/use-finding-links';
import type { ReviewItem, ReviewOutcome } from './hooks/use-previous-findings-review';

export const RELATIONS: { value: FindingLinkRelation; label: string; hint: string }[] = [
    { value: 'STILL_OPEN', label: 'Still open', hint: 'Never fixed; found again as it was.' },
    { value: 'REFOUND', label: 'Re-found', hint: 'Was fixed (or reported fixed) and came back.' },
    { value: 'PARTIALLY_FIXED', label: 'Partially fixed', hint: 'Fixed in part; some instances or paths remain.' },
    { value: 'RELATED', label: 'Related', hint: 'Same weakness or root cause, not the same issue.' },
];

export const RELATION_LABEL: Record<FindingLinkRelation, string> = Object.fromEntries(
    RELATIONS.map((r) => [r.value, r.label])) as Record<FindingLinkRelation, string>;

/** Walk-through outcomes, in the order the buttons show them. */
export const REVIEW_OUTCOMES: { value: ReviewOutcome; label: string; links: boolean }[] = [
    { value: 'STILL_OPEN', label: 'Still open', links: true },
    { value: 'REFOUND', label: 'Re-found', links: true },
    { value: 'PARTIALLY_FIXED', label: 'Partially fixed', links: true },
    { value: 'FIXED', label: 'Fixed', links: false },
    { value: 'NOT_TESTED', label: 'Not tested', links: false },
];

/** Tone classes for a relation / outcome chip (semantic + fixed hues that
 *  read on every palette, as the status pills do). */
export function outcomeTone(value: string | null | undefined): string {
    switch (value) {
        case 'STILL_OPEN':
        case 'REFOUND':
            return 'border-red-500/40 text-red-400 bg-red-500/10';
        case 'PARTIALLY_FIXED':
            return 'border-amber-500/40 text-amber-400 bg-amber-500/10';
        case 'FIXED':
            return 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10';
        default:
            return 'border-slate-700 text-slate-400 bg-slate-800/40';
    }
}

export const REASON_LABEL: Record<string, string> = {
    template: 'Same template',
    title: 'Similar title',
    assets: 'Shared assets',
};

/** "F04 · SQL injection", the title alone, or the hidden-engagement wording. */
export function previousLabel(ref: PreviousFindingRef): string {
    if (!ref.visible) return "A finding in an earlier engagement you can't open";
    const title = ref.title || 'Untitled finding';
    return ref.report_number ? `${ref.report_number} · ${title}` : title;
}

export interface ReviewGroup {
    engagementId: string;
    name: string;
    start: string | null;
    items: ReviewItem[];
    unreviewed: number;
}

/** The walk-through's items grouped by earlier engagement, in the order the
 *  server sent them (newest engagement first). */
export function groupReviewItems(items: ReviewItem[]): ReviewGroup[] {
    const groups: ReviewGroup[] = [];
    const byId = new Map<string, ReviewGroup>();
    for (const it of items) {
        const id = it.previous.engagement_id ?? '';
        let g = byId.get(id);
        if (!g) {
            g = { engagementId: id, name: it.previous.engagement_name ?? 'Earlier engagement',
                start: it.previous.engagement_start, items: [], unreviewed: 0 };
            byId.set(id, g);
            groups.push(g);
        }
        g.items.push(it);
        if (it.state === 'unreviewed') g.unreviewed += 1;
    }
    return groups;
}

/** What a reviewed item says it was recorded as ("Re-found → New finding"). */
export function reviewSummary(it: ReviewItem): string {
    if (it.verification) return it.verification.outcome_label;
    const real = it.links.filter((l) => l.relation !== 'RELATED');
    if (real.length) return real.map((l) => `${l.relation_label} → ${l.title}`).join('; ');
    return 'Not reviewed';
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
    'October', 'November', 'December'];

/** "June 2026" from an engagement's wall-clock start ("2026-06-01T00:00:00"),
 *  as the report line prints it; '' without one. */
export function monthYear(start: string | null | undefined): string {
    const m = /^(\d{4})-(\d{2})/.exec(start ?? '');
    if (!m) return '';
    const month = MONTHS[Number(m[2]) - 1];
    return month ? `${month} ${m[1]}` : '';
}
