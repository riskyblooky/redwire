/**
 * Engagement phase colours — the one place they are defined. Phases are
 * distinct from engagement status colours (lib/engagement-status.ts).
 * Used by the calendar views, the planning gantt and the phase timeline.
 */

export interface EngagementPhaseStyle {
    label: string;
    /** Solid fill (gantt bars, dots). */
    bg: string;
    /** Calendar event tile: tinted fill, border, text, left-edge accent. */
    tile: string;
    /** Tinted badge (bg + text). */
    badge: string;
    /** Border tint. */
    border: string;
}

export const ENGAGEMENT_PHASE: Record<string, EngagementPhaseStyle> = {
    SCOPING: {
        label: 'Scoping', bg: 'bg-cyan-500',
        tile: 'bg-cyan-500/10 border-cyan-500/20 text-cyan-300 border-l-cyan-500',
        badge: 'bg-cyan-500/20 text-cyan-300', border: 'border-cyan-500/40',
    },
    PLANNING: {
        label: 'Planning', bg: 'bg-amber-500',
        tile: 'bg-amber-500/10 border-amber-500/20 text-amber-300 border-l-amber-500',
        badge: 'bg-amber-500/20 text-amber-300', border: 'border-amber-500/40',
    },
    IN_PROGRESS: {
        label: 'In Progress', bg: 'bg-purple-500',
        tile: 'bg-purple-500/10 border-purple-500/20 text-purple-300 border-l-purple-500',
        badge: 'bg-purple-500/20 text-purple-300', border: 'border-purple-500/40',
    },
    REPORTING: {
        label: 'Reporting', bg: 'bg-blue-500',
        tile: 'bg-blue-500/10 border-blue-500/20 text-blue-300 border-l-blue-500',
        badge: 'bg-blue-500/20 text-blue-300', border: 'border-blue-500/40',
    },
};

/** Calendar tile for an engagement with no (known) phase. */
export const ENGAGEMENT_DEFAULT_TILE = 'bg-purple-500/10 border-purple-500/20 text-purple-400 border-l-purple-500';
