import type { CSSProperties } from 'react';
import { Ban, CheckCircle2, Circle, CircleDot, Eye, Lock, ShieldCheck, Wrench, type LucideIcon } from 'lucide-react';
import { typeBadgeStyle, TYPE_FALLBACK_HEX } from './type-style';

/** Finding statuses are admin-configurable (Admin → Finding statuses,
 *  docs/configurable-statuses.md). A status has an immutable `key` (what a
 *  finding stores) and an editable label, colour and order; behaviour binds
 *  to its `roles`, never to a key. Components get the live list from
 *  `useFindingStatuses()` (lib/hooks/use-finding-statuses.ts) and ask it
 *  for roles: `statuses.has(finding.status, 'evidence_locked')`. */

export type FindingStatusRole =
    | 'initial' | 'outstanding' | 'needs_peer_review' | 'no_self_attest' | 'evidence_locked'
    | 'resolved' | 'fixed' | 'remediation_target' | 'excluded' | 'notify_reviewers';

export type FindingReportGroup = 'open' | 'progress' | 'remediated' | 'accepted';

export interface FindingStatusDef {
    key: string;
    label: string;
    color: string;
    sort_order: number;
    roles: FindingStatusRole[];
    report_group: FindingReportGroup;
    /** Findings in this status (status administrators only; null otherwise). */
    usage?: number | null;
}

/** The built-in statuses (mirror of backend utils/status_roles
 *  FINDING_STATUS_DEFAULTS): what renders before the list has loaded. */
export const DEFAULT_FINDING_STATUSES: FindingStatusDef[] = [
    { key: 'OPEN',          label: 'Draft',              color: '#64748b', report_group: 'open',       roles: ['initial', 'outstanding'] },
    { key: 'IN_REVIEW',     label: 'In Review',          color: '#3b82f6', report_group: 'open',       roles: ['outstanding', 'notify_reviewers'] },
    { key: 'VERIFIED',      label: 'Confirmed',          color: '#8b5cf6', report_group: 'open',       roles: ['needs_peer_review', 'no_self_attest', 'evidence_locked'] },
    { key: 'REPORTED',      label: 'Reported',           color: '#6366f1', report_group: 'open',       roles: ['no_self_attest', 'evidence_locked'] },
    { key: 'REMEDIATED',    label: 'Fix Pending Retest', color: '#f59e0b', report_group: 'progress',   roles: ['no_self_attest', 'remediation_target'] },
    { key: 'CLOSED',        label: 'Closed – Fixed',     color: '#10b981', report_group: 'remediated', roles: ['no_self_attest', 'resolved', 'fixed'] },
    { key: 'RISK_ACCEPTED', label: 'Risk Accepted',      color: '#14b8a6', report_group: 'accepted',   roles: ['resolved'] },
    { key: 'WITHDRAWN',     label: 'Withdrawn',          color: '#94a3b8', report_group: 'open',       roles: ['excluded'] },
].map((s, i) => ({ ...s, sort_order: i + 1 })) as FindingStatusDef[];

/** An icon that says what a status does, picked by its roles. */
export function findingStatusIcon(roles: readonly string[]): LucideIcon {
    const has = (r: string) => roles.includes(r);
    if (has('excluded')) return Ban;
    if (has('fixed')) return CheckCircle2;
    if (has('resolved')) return ShieldCheck;
    if (has('remediation_target')) return Wrench;
    if (has('evidence_locked')) return Lock;
    if (has('initial')) return Circle;
    if (has('outstanding')) return Eye;
    return CircleDot;
}

export interface FindingStatuses {
    /** In display order. */
    list: FindingStatusDef[];
    get(key: string | null | undefined): FindingStatusDef | undefined;
    label(key: string | null | undefined): string;
    color(key: string | null | undefined): string;
    /** Badge colours (tinted fill, coloured text and border). */
    badgeStyle(key: string | null | undefined): CSSProperties;
    icon(key: string | null | undefined): LucideIcon;
    has(key: string | null | undefined, role: FindingStatusRole): boolean;
    withRole(role: FindingStatusRole): string[];
    /** The one status holding the role, if any (initial, fixed, remediation_target). */
    one(role: FindingStatusRole): string | undefined;
}

export function buildFindingStatuses(defs: FindingStatusDef[]): FindingStatuses {
    const list = [...defs].sort((a, b) => a.sort_order - b.sort_order || a.key.localeCompare(b.key));
    const byKey = new Map(list.map(s => [s.key, s]));
    const get = (k: string | null | undefined) => (k ? byKey.get(k) : undefined);
    const withRole = (role: FindingStatusRole) => list.filter(s => s.roles.includes(role)).map(s => s.key);
    return {
        list,
        get,
        label: k => get(k)?.label ?? (k || ''),
        color: k => get(k)?.color ?? TYPE_FALLBACK_HEX,
        badgeStyle: k => typeBadgeStyle(get(k)?.color),
        icon: k => findingStatusIcon(get(k)?.roles ?? []),
        has: (k, role) => !!get(k)?.roles.includes(role),
        withRole,
        one: role => withRole(role)[0],
    };
}

export const DEFAULT_STATUSES: FindingStatuses = buildFindingStatuses(DEFAULT_FINDING_STATUSES);
