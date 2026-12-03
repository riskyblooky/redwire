import { CheckCircle2, Circle, Eye, Lock, Wrench, type LucideIcon } from 'lucide-react';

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

/** Status picker options: label plus icon (finding page and panel). */
export const FINDING_STATUS_OPTIONS: { value: string; label: string; Icon: LucideIcon; iconClass: string }[] = [
    { value: 'OPEN',       label: 'Open',       Icon: Circle,       iconClass: 'text-primary' },
    { value: 'IN_REVIEW',  label: 'In Review',  Icon: Eye,          iconClass: 'text-blue-400' },
    { value: 'VERIFIED',   label: 'Verified',   Icon: CheckCircle2, iconClass: 'text-green-400' },
    { value: 'REMEDIATED', label: 'Remediated', Icon: Wrench,       iconClass: 'text-teal-400' },
    { value: 'CLOSED',     label: 'Closed',     Icon: Lock,         iconClass: 'text-slate-400' },
];

// ── Roles: what each status means (mirrors backend/utils/status_roles.py; the
// backend enforces, these only drive prompts and greyed-out options). Ask for
// a role, not a status value, so configurable statuses don't need a hunt.

/** Still being worked on by the team. */
export const FINDING_OUTSTANDING: ReadonlySet<string> = new Set(['OPEN', 'IN_REVIEW']);
/** Entering it needs the peer-review approvals (when enabled). */
export const FINDING_NEEDS_PEER_REVIEW: ReadonlySet<string> = new Set(['VERIFIED']);
/** Evidence can't be added, changed or removed (chain of custody). */
export const FINDING_EVIDENCE_LOCKED: ReadonlySet<string> = new Set(['VERIFIED']);
/** Finished with; and actually fixed (retest passed). */
export const FINDING_RESOLVED: ReadonlySet<string> = new Set(['CLOSED']);
export const FINDING_FIXED: ReadonlySet<string> = new Set(['CLOSED']);
/** Where "every affected asset is remediated" suggests moving the finding. */
export const FINDING_REMEDIATION_TARGET = 'REMEDIATED';
