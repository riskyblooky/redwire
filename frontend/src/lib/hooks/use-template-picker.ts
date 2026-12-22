/**
 * Template picker hooks, shared by the finding and test-case template
 * libraries (their CRUD hooks live in use-finding-templates.ts and
 * use-testcase-templates.ts). The picker keys sit under each library's root,
 * so template edits refresh an open picker.
 */
import { useInfiniteQuery, useMutation } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import type { TemplateStatus } from '../types';

export type TemplatePickerResource = 'finding' | 'testcase';

/**
 * The picker fetches full template rows; onSelect hands the caller the whole
 * object. A finding template (FindingTemplate) or a test-case template
 * (TestCaseTemplate): the fields only one of them has are optional.
 */
export interface PickerTemplate {
    id: string;
    title: string;
    category: string | null;
    description: string;
    status?: TemplateStatus;
    usage_count: number;
    attack_technique_ids: string[];
    // Finding templates
    impact?: string | null;
    mitigations?: string | null;
    fix_verification?: string | null;
    references?: string | null;
    // Finding template defaults (null: keep the form's own).
    default_severity?: string | null;
    default_cvss_score?: number | null;
    default_cvss_vector?: string | null;
    default_score_model?: string | null;
    default_score_inputs?: Record<string, unknown> | null;
    default_tag_ids?: string[];
    // Test-case templates
    steps?: string | null;
    expected_result?: string | null;
    /** Internal-only operator notes: shown to the operator, never applied to the record. */
    internal_notes?: string | null;
}

export interface TemplatePickerFilters {
    q: string;
    /** [] = every category. */
    categories: string[];
    /** Off = PUBLISHED only. */
    includeNonPublished: boolean;
    /** Most-used first instead of A–Z. */
    sortPopular: boolean;
}

const TEMPLATE_PICKER_PAGE_SIZE = 25;

const templateRoot = (resource: TemplatePickerResource) =>
    resource === 'finding' ? 'finding-templates' : 'testcase-templates';
const templateEndpoint = (resource: TemplatePickerResource) => `/${templateRoot(resource)}`;

/** Server-side search + infinite scroll over one template library. */
export function useTemplatePicker(resource: TemplatePickerResource, filters: TemplatePickerFilters, enabled: boolean) {
    const { q, categories, includeNonPublished, sortPopular } = filters;
    return useInfiniteQuery({
        queryKey: [templateRoot(resource), 'picker', { q, categories, includeNonPublished, sortPopular }],
        queryFn: async ({ pageParam }) => {
            // URLSearchParams so multi-category serializes as repeated ?category=A&category=B
            const params = new URLSearchParams();
            if (q.trim()) params.set('q', q.trim());
            categories.forEach(c => params.append('category', c));
            if (!includeNonPublished) params.set('status', 'PUBLISHED');
            params.set('sort_by', sortPopular ? 'usage_count' : 'title');
            params.set('sort_order', sortPopular ? 'desc' : 'asc');
            params.set('skip', String(pageParam * TEMPLATE_PICKER_PAGE_SIZE));
            params.set('limit', String(TEMPLATE_PICKER_PAGE_SIZE));
            const { data } = await api.get<ListEnvelope<PickerTemplate>>(`${templateEndpoint(resource)}?${params.toString()}`);
            return { items: data.items, total: data.total, page: pageParam };
        },
        initialPageParam: 0,
        getNextPageParam: (lastPage, allPages) => {
            const loaded = allPages.reduce((n, p) => n + p.items.length, 0);
            return loaded < lastPage.total ? allPages.length : undefined;
        },
        enabled,
        staleTime: 30_000,
    });
}

/** Count one application of a template (usage analytics). Callers fire and
 *  forget: a counter hiccup never blocks or fails the apply. */
export function useRecordTemplateUse(resource: TemplatePickerResource) {
    return useMutation({
        mutationFn: async (templateId: string) => {
            await api.post(`${templateEndpoint(resource)}/${templateId}/use`);
        },
    });
}
