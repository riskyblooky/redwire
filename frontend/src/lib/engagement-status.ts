/**
 * Engagement status transitions a non-admin may make — mirrors
 * backend/utils/engagement_status.py (the backend enforces; this only greys
 * out options). Admins and team leads may make any transition.
 */
/** Engagement statuses in lifecycle order (backend EngagementStatus), with
 *  their display labels. The one list every status select and label uses. */
export const ENGAGEMENT_STATUSES: { value: string; label: string }[] = [
    { value: 'PROPOSED',    label: 'Proposed'    },
    { value: 'SCOPING',     label: 'Scoping'     },
    { value: 'PLANNING',    label: 'Planning'    },
    { value: 'IN_PROGRESS', label: 'In Progress' },
    { value: 'REPORTING',   label: 'Reporting'   },
    { value: 'COMPLETED',   label: 'Completed'   },
    { value: 'ON_HOLD',     label: 'On Hold'     },
];

export const ENGAGEMENT_STATUS_LABELS: Record<string, string> =
    Object.fromEntries(ENGAGEMENT_STATUSES.map(s => [s.value, s.label]));

// ── Roles (mirror backend/utils/status_roles.py) ──
/** Work under way. */
export const ENGAGEMENT_ACTIVE: ReadonlySet<string> = new Set(['PLANNING', 'IN_PROGRESS', 'REPORTING']);
/** Not started yet. */
export const ENGAGEMENT_UPCOMING: ReadonlySet<string> = new Set(['PROPOSED', 'SCOPING']);
/** Sales pipeline: hidden from the list by default, shown on Planning. */
export const ENGAGEMENT_PIPELINE = 'PROPOSED';
/** Where an approved proposal moves to (Planning page "Approve"). */
export const ENGAGEMENT_APPROVED_TO = 'PLANNING';
/** Finished: locked to holders of override_engagement_workflow. */
export const ENGAGEMENT_TERMINAL = 'COMPLETED';
/** Paused: reachable from and back to any open stage. */
export const ENGAGEMENT_ON_HOLD = 'ON_HOLD';

// The forward sequence; the terminal and on-hold statuses are handled separately.
const STAGES = ENGAGEMENT_STATUSES.map(s => s.value).filter(v => v !== ENGAGEMENT_TERMINAL && v !== ENGAGEMENT_ON_HOLD);

export function canTransition(from: string | null | undefined, to: string): boolean {
    if (!from || from === to) return true;
    if (from === ENGAGEMENT_TERMINAL) return false;
    if (from === ENGAGEMENT_ON_HOLD) return STAGES.includes(to);
    const i = STAGES.indexOf(from);
    if (i < 0) return true;
    if (to === ENGAGEMENT_ON_HOLD) return true;
    if (to === ENGAGEMENT_TERMINAL) return from === STAGES[STAGES.length - 1];
    const j = STAGES.indexOf(to);
    return j > i || j === i - 1;
}

/** Position of each phase / status in the engagement lifecycle, for phase
 *  health (a phase is done once the status is past it). PROPOSED and
 *  ON_HOLD are outside the sequence. Same order as STAGES and the
 *  backend's EngagementPhase.DEFAULT_PHASES. */
export const STATUS_PHASE_INDEX: Record<string, number> = {
    PROPOSED: -1, SCOPING: 0, PLANNING: 1, IN_PROGRESS: 2, REPORTING: 3, COMPLETED: 4, ON_HOLD: -1,
};

/** Status badge classes — the one engagement-status palette (teal, cyan,
 *  amber, purple, blue, green, slate in lifecycle order). The calendar
 *  views use the same hues in their own tile shapes. */
export const ENGAGEMENT_STATUS_BADGE: Record<string, string> = {
    PROPOSED:    'bg-teal-500/10 text-teal-400 border-teal-500/20',
    SCOPING:     'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
    PLANNING:    'bg-amber-500/10 text-amber-400 border-amber-500/20',
    IN_PROGRESS: 'bg-purple-500/10 text-purple-400 border-purple-500/20',
    REPORTING:   'bg-blue-500/10 text-blue-400 border-blue-500/20',
    COMPLETED:   'bg-green-500/10 text-green-400 border-green-500/20',
    ON_HOLD:     'bg-slate-500/10 text-slate-400 border-slate-500/20',
};

export const ENGAGEMENT_STATUS_BADGE_FALLBACK = ENGAGEMENT_STATUS_BADGE.ON_HOLD;

/** The same palette as hex (Tailwind 500 shades), for charts. */
export const ENGAGEMENT_STATUS_HEX: Record<string, string> = {
    PROPOSED: '#14b8a6', SCOPING: '#06b6d4', PLANNING: '#f59e0b', IN_PROGRESS: '#a855f7',
    REPORTING: '#3b82f6', COMPLETED: '#22c55e', ON_HOLD: '#64748b',
};

/** The same palette as solid fills (bars, dots, legend swatches). */
export const ENGAGEMENT_STATUS_SOLID: Record<string, string> = {
    PROPOSED: 'bg-teal-500', SCOPING: 'bg-cyan-500', PLANNING: 'bg-amber-500', IN_PROGRESS: 'bg-purple-500',
    REPORTING: 'bg-blue-500', COMPLETED: 'bg-green-500', ON_HOLD: 'bg-slate-500',
};
