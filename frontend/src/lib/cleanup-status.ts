import { AlertTriangle, CheckCircle2, Clock, MinusCircle, type LucideIcon } from 'lucide-react';

/** Cleanup artifact statuses (backend CleanupStatus) in workflow order. The
 *  one source for every cleanup-status select, badge and chart. */
export const CLEANUP_STATUSES: { value: string; label: string; short: string }[] = [
    { value: 'PENDING',           label: 'Pending',           short: 'Pending' },
    { value: 'CLEANED',           label: 'Cleaned',           short: 'Cleaned' },
    { value: 'PARTIALLY_CLEANED', label: 'Partially Cleaned', short: 'Partial' },
    { value: 'NOT_APPLICABLE',    label: 'Not Applicable',    short: 'N/A' },
];

export interface CleanupStatusStyle {
    label: string;
    short: string;
    icon: LucideIcon;
    /** text colour */
    color: string;
    bg: string;
    border: string;
    /** one-class badge (bg + text + border) */
    badge: string;
}

const STYLE: Record<string, Omit<CleanupStatusStyle, 'label' | 'short' | 'badge'>> = {
    PENDING:           { icon: Clock,         color: 'text-amber-400',   bg: 'bg-amber-500/10',   border: 'border-amber-500/30' },
    CLEANED:           { icon: CheckCircle2,  color: 'text-emerald-400', bg: 'bg-emerald-500/10', border: 'border-emerald-500/30' },
    PARTIALLY_CLEANED: { icon: AlertTriangle, color: 'text-orange-400',  bg: 'bg-orange-500/10',  border: 'border-orange-500/30' },
    NOT_APPLICABLE:    { icon: MinusCircle,   color: 'text-slate-400',   bg: 'bg-slate-500/10',   border: 'border-slate-500/30' },
};

export const CLEANUP_STATUS_STYLE: Record<string, CleanupStatusStyle> = Object.fromEntries(
    CLEANUP_STATUSES.map(s => {
        const st = STYLE[s.value];
        return [s.value, { ...st, label: s.label, short: s.short, badge: `${st.bg} ${st.color} ${st.border}` }];
    }),
);

/** Style for a status, falling back to Pending's for an unknown value. */
export function cleanupStatusStyle(status: string | null | undefined): CleanupStatusStyle {
    return CLEANUP_STATUS_STYLE[status || ''] || CLEANUP_STATUS_STYLE.PENDING;
}

/** Chart colours (dashboard widgets, analytics). */
export const CLEANUP_STATUS_HEX: Record<string, string> = {
    PENDING: '#f97316', CLEANED: '#10b981', PARTIALLY_CLEANED: '#f59e0b', NOT_APPLICABLE: '#64748b',
};
