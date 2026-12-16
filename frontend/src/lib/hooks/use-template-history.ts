/**
 * Template revision history + diff, "where used", and "template changed
 * since this was created" (backend routers/template_history.py).
 *
 * Keys sit under each library's root ('finding-templates', ...) so a template
 * edit or publish (which invalidates that root) refreshes them too.
 */
import { useQuery } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import type { TemplateStatus } from '../types';

/** finding / test case template, or runbook. */
export type TemplateHistoryKind = 'finding' | 'testcase' | 'runbook';

const ROOT: Record<TemplateHistoryKind, string> = {
    finding: 'finding-templates',
    testcase: 'testcase-templates',
    runbook: 'runbooks',
};

export interface TemplateRevision {
    id: string;
    revision: number;
    /** published | edited | baseline (the version when history arrived). */
    event: string;
    changed_fields: string[];
    created_at: string;
    created_by: string | null;
    created_by_username: string | null;
    created_by_full_name: string | null;
    created_by_profile_photo: string | null;
}

export interface TemplateRevisionDetail extends TemplateRevision {
    snapshot: Record<string, unknown>;
}

export interface TemplateFieldChange {
    field: string;
    before: unknown;
    after: unknown;
}

export interface TemplateRevisionDiff {
    template_id: string;
    from_revision: TemplateRevisionDetail | null;
    to_revision: TemplateRevisionDetail;
    changes: TemplateFieldChange[];
}

export interface TemplateUseRecord {
    kind: 'finding' | 'testcase';
    id: string;
    title: string;
    engagement_id: string | null;
    engagement_name: string | null;
    client_id: string | null;
    client_name: string | null;
    severity: string | null;
    /** Finding status key, or a test case's detection result key. */
    status: string | null;
    created_at: string;
    created_by: string | null;
    created_by_username: string | null;
    created_by_full_name: string | null;
    created_by_profile_photo: string | null;
    /** The template's revision when this was made (a runbook's: derived
     *  from when the test case was created). */
    source_template_revision: number | null;
}

export interface TemplateDrift {
    template_id: string | null;
    template_title: string | null;
    template_status: TemplateStatus | null;
    visible: boolean;
    created_from_revision: number | null;
    current_revision: number | null;
    changed: boolean;
    changed_fields: string[];
    /** The template's current internal-only operator notes (when visible), read live. */
    internal_notes?: string | null;
}

/** A template's published versions, newest first (up to 200). */
export function useTemplateRevisions(kind: TemplateHistoryKind, id: string | null | undefined, enabled = true) {
    return useQuery({
        queryKey: [ROOT[kind], 'revisions', id],
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<TemplateRevision>>(`/${ROOT[kind]}/${id}/revisions`, {
                params: { limit: 200 },
            });
            return data;
        },
        enabled: !!id && enabled,
        staleTime: 30_000,
    });
}

/** Field-level diff between two revisions (defaults: the latest vs the one before it). */
export function useTemplateRevisionDiff(
    kind: TemplateHistoryKind, id: string | null | undefined,
    fromRevision: number | null | undefined, toRevision: number | null | undefined, enabled = true,
) {
    return useQuery({
        queryKey: [ROOT[kind], 'revision-diff', id, fromRevision ?? null, toRevision ?? null],
        queryFn: async () => {
            const { data } = await api.get<TemplateRevisionDiff>(`/${ROOT[kind]}/${id}/revisions/diff`, {
                params: { from_revision: fromRevision ?? undefined, to_revision: toRevision ?? undefined },
            });
            return data;
        },
        enabled: !!id && enabled,
        staleTime: 60_000,
    });
}

/** Where used: findings / test cases made from a template, or the test cases
 *  a runbook's applications created (grouped by engagement), in engagements
 *  the viewer can see (the total counts the same rows). */
export function useTemplateUsage(kind: TemplateHistoryKind, id: string | null | undefined,
    params: { q?: string; page?: number; pageSize?: number } = {}) {
    const { q, page = 1, pageSize = 25 } = params;
    return useQuery({
        queryKey: [ROOT[kind], 'usage', id, { q, page, pageSize }],
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<TemplateUseRecord>>(`/${ROOT[kind]}/${id}/usage`, {
                params: { q: q?.trim() || undefined, skip: (Math.max(1, page) - 1) * pageSize, limit: pageSize },
            });
            return data;
        },
        enabled: !!id,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

/** Whether the template a finding / test case was made from changed since. */
export function useTemplateDrift(kind: 'finding' | 'testcase', recordId: string | null | undefined, enabled = true) {
    const base = kind === 'finding' ? 'findings' : 'testcases';
    return useQuery({
        queryKey: [ROOT[kind], 'drift', kind, recordId],
        queryFn: async () => (await api.get<TemplateDrift>(`/${base}/${recordId}/template-drift`)).data,
        enabled: !!recordId && enabled,
        staleTime: 60_000,
    });
}
