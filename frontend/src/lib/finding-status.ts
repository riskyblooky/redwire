/** Finding statuses in workflow order (backend FindingStatus), with their
 *  display labels. The one list every finding-status select, filter and
 *  badge uses. */
export const FINDING_STATUSES: { value: string; label: string }[] = [
    { value: 'OPEN',       label: 'Open'       },
    { value: 'IN_REVIEW',  label: 'In Review'  },
    { value: 'VERIFIED',   label: 'Verified'   },
    { value: 'REMEDIATED', label: 'Remediated' },
    { value: 'CLOSED',     label: 'Closed'     },
];

export const FINDING_STATUS_LABELS: Record<string, string> =
    Object.fromEntries(FINDING_STATUSES.map(s => [s.value, s.label]));

/** Status badge classes (purple, blue, green, teal, slate in workflow order). */
export const FINDING_STATUS_BADGE: Record<string, string> = {
    OPEN:       'bg-purple-500/10 text-purple-400 border-purple-500/20',
    IN_REVIEW:  'bg-blue-500/10 text-blue-400 border-blue-500/20',
    VERIFIED:   'bg-green-500/10 text-green-400 border-green-500/20',
    REMEDIATED: 'bg-teal-500/10 text-teal-400 border-teal-500/20',
    CLOSED:     'bg-slate-500/10 text-slate-400 border-slate-500/20',
};

/** Chart colours for finding statuses (dashboard widgets, analytics). */
export const FINDING_STATUS_HEX: Record<string, string> = {
    OPEN: '#ef4444', IN_REVIEW: '#f59e0b', VERIFIED: '#3b82f6', REMEDIATED: '#10b981', CLOSED: '#64748b',
};
