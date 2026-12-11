import {
    Target, Bug, Server, CheckSquare, FileText as FileIcon, Shield, MessageSquare, Sparkles,
    FileBarChart, KeyRound, Upload, type LucideIcon,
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
    spray: KeyRound,
    import: Upload,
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
    spray: 'bg-orange-500/10 text-orange-400 border-orange-500/20',
    import: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
};
