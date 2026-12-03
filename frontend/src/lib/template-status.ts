import type { CSSProperties } from 'react';
import type { TemplateStatus } from './types';

/**
 * Template / runbook review states (backend TemplateStatus) in workflow order.
 * The workflow is fixed; admins rename and recolour the states
 * (Admin → Policies → Template workflow, docs/configurable-statuses.md §4).
 * These are the built-in names, used until the settings load.
 */
export const TEMPLATE_STATUS_ORDER: TemplateStatus[] = ['DRAFT', 'SUBMITTED', 'PUBLISHED', 'ARCHIVED'];

export interface TemplateStatusDisplay { label: string; color: string }

export const DEFAULT_TEMPLATE_STATUS_DISPLAY: Record<TemplateStatus, TemplateStatusDisplay> = {
    DRAFT: { label: 'Draft', color: '#64748b' },
    SUBMITTED: { label: 'Submitted', color: '#eab308' },
    PUBLISHED: { label: 'Published', color: '#22c55e' },
    ARCHIVED: { label: 'Archived', color: '#94a3b8' },
};

export type TemplateLibrary = 'finding' | 'testcase' | 'runbook';

export interface TemplateWorkflow {
    statuses: Record<TemplateStatus, TemplateStatusDisplay>;
    require_review: Record<TemplateLibrary, boolean>;
}

export const DEFAULT_TEMPLATE_WORKFLOW: TemplateWorkflow = {
    statuses: DEFAULT_TEMPLATE_STATUS_DISPLAY,
    require_review: { finding: true, testcase: true, runbook: true },
};

/** Badge colours for a configured status colour. */
export function templateStatusStyle(color: string): CSSProperties {
    return { color, backgroundColor: `${color}1a`, borderColor: `${color}4d` };
}
