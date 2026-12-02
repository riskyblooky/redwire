import type { TemplateStatus } from './types';

/** Template / runbook review states (backend TemplateStatus) in workflow
 *  order, with their labels and badge classes. */
export const TEMPLATE_STATUSES: { value: TemplateStatus; label: string; badge: string }[] = [
    { value: 'DRAFT',     label: 'Draft',     badge: 'bg-slate-500/10 text-slate-400 border-slate-500/30' },
    { value: 'SUBMITTED', label: 'Submitted', badge: 'bg-yellow-500/10 text-yellow-400 border-yellow-500/30' },
    { value: 'PUBLISHED', label: 'Published', badge: 'bg-green-500/10 text-green-400 border-green-500/30' },
];

export const TEMPLATE_STATUS = {
    DRAFT: TEMPLATE_STATUSES[0],
    SUBMITTED: TEMPLATE_STATUSES[1],
    PUBLISHED: TEMPLATE_STATUSES[2],
} satisfies Record<TemplateStatus, { label: string; badge: string }>;
