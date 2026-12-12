import {
    Briefcase, AlertTriangle, Monitor, ClipboardCheck, Building2, StickyNote, MessageSquare,
    Radar, Server, Globe, GitBranch, FileText, ClipboardList, FileQuestion, type LucideIcon,
} from 'lucide-react';
import { resourceTypeClass, resourceTypeIcons } from '@/lib/activity-style';

/** How each global-search result kind is labelled and drawn: the search
 *  page and the command palette's results share it. */
export interface SearchCategoryMeta { label: string; singularLabel: string; icon: LucideIcon; color: string; borderColor: string }

/** Kinds that are also activity-log resource types draw with the activity
 *  map's icon and colour (lib/activity-style.ts), so a vault item looks the
 *  same in search, the activity feed and the overview. */
function fromActivity(type: string, label: string, singularLabel: string): SearchCategoryMeta {
    return {
        label, singularLabel, icon: resourceTypeIcons[type],
        color: resourceTypeClass(type, 'text'), borderColor: resourceTypeClass(type, 'border'),
    };
}

export const SEARCH_CATEGORY_META: Record<string, SearchCategoryMeta> = {
    engagements: { label: 'Engagements', singularLabel: 'Engagement', icon: Briefcase, color: 'text-purple-400', borderColor: 'border-purple-500/20' },
    findings:    { label: 'Findings',    singularLabel: 'Finding',    icon: AlertTriangle, color: 'text-red-400',    borderColor: 'border-red-500/20' },
    assets:      { label: 'Assets',      singularLabel: 'Asset',      icon: Monitor,       color: 'text-cyan-400',   borderColor: 'border-cyan-500/20' },
    testcases:   { label: 'Test Cases',  singularLabel: 'Test Case',  icon: ClipboardCheck, color: 'text-amber-400', borderColor: 'border-amber-500/20' },
    clients:     { label: 'Clients',     singularLabel: 'Client',     icon: Building2,     color: 'text-emerald-400', borderColor: 'border-emerald-500/20' },
    vault:       fromActivity('vault_item', 'Vault Items', 'Vault Item'),
    notes:       { label: 'Notes',       singularLabel: 'Note',       icon: StickyNote,    color: 'text-teal-400',   borderColor: 'border-teal-500/20' },
    comments:    { label: 'Comments',    singularLabel: 'Comment',    icon: MessageSquare, color: 'text-indigo-400', borderColor: 'border-indigo-500/20' },
    cleanup:     fromActivity('cleanup_artifact', 'Cleanup Artifacts', 'Cleanup Artifact'),
    evidence:    fromActivity('evidence', 'Evidence', 'Evidence'),
    intel:       { label: 'Threat Intel', singularLabel: 'Intel Item', icon: Radar,        color: 'text-rose-400',   borderColor: 'border-rose-500/20' },
    infra:       { label: 'Infrastructure', singularLabel: 'Infra Item', icon: Server,     color: 'text-slate-300',  borderColor: 'border-slate-600/40' },
    domains:     { label: 'Domains',     singularLabel: 'Domain',     icon: Globe,         color: 'text-teal-400',   borderColor: 'border-teal-500/20' },
    runbooks:    { label: 'Runbooks',    singularLabel: 'Runbook',    icon: GitBranch,     color: 'text-fuchsia-400', borderColor: 'border-fuchsia-500/20' },
    finding_templates:  { label: 'Finding Templates',   singularLabel: 'Finding Template',   icon: FileText,      color: 'text-pink-400',   borderColor: 'border-pink-500/20' },
    testcase_templates: { label: 'Test Case Templates', singularLabel: 'Test Case Template', icon: ClipboardList, color: 'text-yellow-400', borderColor: 'border-yellow-500/20' },
};

export function searchCategoryMeta(category: string): SearchCategoryMeta {
    return SEARCH_CATEGORY_META[category]
        ?? { label: category, singularLabel: category, icon: FileQuestion, color: 'text-slate-400', borderColor: 'border-slate-700' };
}
