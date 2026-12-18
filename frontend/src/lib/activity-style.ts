import {
    Target, Bug, Server, CheckSquare, FileText as FileIcon, Shield, MessageSquare, Sparkles,
    FileBarChart, KeyRound, Upload, Network, Wrench, Globe, HardDrive, Link2, Tag, type LucideIcon,
} from 'lucide-react';

/** Activity-log resource types (lowercase resource_type) → icon. The one map
 *  the engagement logs / activity feed / overview and the dashboard
 *  activity widget share. */
export const resourceTypeIcons: Record<string, LucideIcon> = {
    engagement: Target,
    finding: Bug,
    asset: Server,
    testcase: CheckSquare,
    evidence: FileIcon,
    comment: MessageSquare,
    thread: MessageSquare,
    note: FileIcon,
    vault_item: Shield,
    cleanup_artifact: Sparkles,
    report: FileBarChart,
    report_layout: FileBarChart,
    report_section: FileBarChart,
    engagement_report: FileBarChart,
    attacker_node: Network,
    finding_remediation: Wrench,
    spray: KeyRound,
    import: Upload,
    infra_item: HardDrive,
    infra_domain: Globe,
    infra_assignment: Link2,
    tag: Tag,
};

/** Activity-log resource types → tinted badge classes (bg, text, border). */
export const resourceTypeColors: Record<string, string> = {
    engagement: 'bg-indigo-500/10 text-indigo-400 border-indigo-500/20',
    finding: 'bg-red-500/10 text-red-400 border-red-500/20',
    asset: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
    testcase: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    evidence: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
    comment: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
    thread: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
    note: 'bg-violet-500/10 text-violet-400 border-violet-500/20',
    vault_item: 'bg-orange-500/10 text-orange-400 border-orange-500/20',
    cleanup_artifact: 'bg-lime-500/10 text-lime-400 border-lime-500/20',
    report: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
    report_layout: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
    report_section: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
    engagement_report: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
    attacker_node: 'bg-rose-500/10 text-rose-400 border-rose-500/20',
    finding_remediation: 'bg-green-500/10 text-green-400 border-green-500/20',
    spray: 'bg-orange-500/10 text-orange-400 border-orange-500/20',
    import: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
    infra_item: 'bg-teal-500/10 text-teal-400 border-teal-500/20',
    infra_domain: 'bg-teal-500/10 text-teal-400 border-teal-500/20',
    infra_assignment: 'bg-teal-500/10 text-teal-400 border-teal-500/20',
    tag: 'bg-violet-500/10 text-violet-400 border-violet-500/20',
};

/** One class out of a resource type's badge classes: the text colour
 *  (`text-red-400`) or the border (`border-red-500/20`), for places that
 *  draw the type as a coloured icon rather than a badge. */
export function resourceTypeClass(type: string, part: 'text' | 'border'): string {
    const cls = (resourceTypeColors[type] ?? resourceTypeColors.comment).split(' ');
    return cls.find((c) => c.startsWith(`${part}-`)) ?? '';
}

/** An activity-log action ("created", "linked_vault_item") or another
 *  snake_case key as words: every underscore becomes a space. */
export function actionLabel(action: string | null | undefined): string {
    return (action || '').replace(/_/g, ' ');
}
