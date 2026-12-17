import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { invalidateLinkedLists, linkMutationHook } from './use-entity-links';
import { useEngagementViewGate } from './use-permissions';
import { fetchAllPages } from '../fetch-all';
import { fetchPage } from '../fetch-page';

export interface TestCase {
    custom_fields?: Record<string, unknown>;
    id: string;
    engagement_id: string;
    /** Set by the global list (GET /<list>) for its Engagement / Client columns. */
    engagement_name?: string | null;
    client_id?: string | null;
    client_name?: string | null;
    parent_id: string | null;
    title: string;
    category: string;
    description: string;
    steps: string | null;
    expected_result: string | null;
    actual_result: string | null;
    is_executed: boolean;
    is_successful: boolean | null;
    /** A detection result key: whether the blue team caught it. */
    detection_result?: string;
    notes: string | null;
    classification_level?: string | null;
    classification_suffix?: string | null;
    created_at: string;
    updated_at: string;
    /** When a result was first recorded (executed, or a detection verdict). */
    executed_at?: string | null;
    created_by: string;
    unresolved_thread_count?: number;
    created_by_username?: string;
    created_by_full_name?: string;
    created_by_profile_photo?: string;
    findings?: { id: string; title: string; severity: string }[];
    vault_items?: { id: string; name: string; item_type: string }[];
    cleanup_artifacts?: { id: string; title: string; artifact_type: string; status: string }[];
    assets?: { id: string; name: string; asset_type: string; identifier: string }[];
    tags?: { id: string; name: string; color: string }[];
    evidence?: { id: string; original_filename: string; file_size: number; mime_type?: string; description?: string; include_in_report: boolean; created_at: string; created_by: string; created_by_username?: string; }[];
    attack_technique_ids?: string[];
    /** The runbook an apply made this from (null: by hand, or the runbook was deleted). */
    source_runbook_id?: string | null;
    source_runbook_item_id?: string | null;
    source_runbook_name?: string | null;
    /** The test case template it was made from, and that template's revision then. */
    source_template_id?: string | null;
    source_template_revision?: number | null;
}

export interface TestCaseCreate {
    custom_fields?: Record<string, unknown>;
    engagement_id: string;
    parent_id?: string | null;
    title: string;
    category: string;
    description: string;
    steps?: string;
    expected_result?: string;
    actual_result?: string;
    is_executed?: boolean;
    is_successful?: boolean | null;
    detection_result?: string;
    notes?: string;
    classification_level?: string | null;
    classification_suffix?: string | null;
    tag_ids?: string[];
    attack_technique_ids?: string[];
    /** The template the form was filled from (or applied on the edit page): recorded as source_template_id. */
    template_id?: string;
}

export interface TestCaseUpdate extends Partial<TestCaseCreate> {
    id: string;
}

export interface TestCaseTreeNode extends TestCase {
    children: TestCaseTreeNode[];
    depth: number;
}

/**
 * Build a tree structure from a flat list of test cases.
 * Returns only root nodes with nested children.
 */
export function buildTestCaseTree(testcases: TestCase[]): TestCaseTreeNode[] {
    const map = new Map<string, TestCaseTreeNode>();
    const roots: TestCaseTreeNode[] = [];

    // Create nodes
    for (const tc of testcases) {
        map.set(tc.id, { ...tc, children: [], depth: 0 });
    }

    // Build tree
    for (const tc of testcases) {
        const node = map.get(tc.id)!;
        if (tc.parent_id && map.has(tc.parent_id)) {
            const parent = map.get(tc.parent_id)!;
            node.depth = parent.depth + 1;
            parent.children.push(node);
        } else {
            roots.push(node);
        }
    }

    // Fix depths recursively for deeply nested trees
    function setDepths(nodes: TestCaseTreeNode[], depth: number) {
        for (const node of nodes) {
            node.depth = depth;
            setDepths(node.children, depth + 1);
        }
    }
    setDepths(roots, 0);

    return roots;
}

/**
 * Flatten a tree back into a list (in display order) for rendering.
 * Only includes nodes whose ancestors are all expanded.
 */
export function flattenTree(
    nodes: TestCaseTreeNode[],
    expandedIds: Set<string>
): TestCaseTreeNode[] {
    const result: TestCaseTreeNode[] = [];

    function walk(nodeList: TestCaseTreeNode[]) {
        for (const node of nodeList) {
            result.push(node);
            if (node.children.length > 0 && expandedIds.has(node.id)) {
                walk(node.children);
            }
        }
    }

    walk(nodes);
    return result;
}

// The test-case list is rendered as a single tree/list and its counts are
// computed client-side from the whole array, so we need the full set — every
// page (fetchAllPages), not one request capped at the backend's 500.

// Fetch all test cases
export function useTestCases(engagementId?: string, enabled: boolean = true) {
    const allowed = useEngagementViewGate(engagementId, 'testcase_view');
    return useQuery({
        queryKey: ['testcases', { engagement_id: engagementId ?? null }],
        queryFn: async () => {
            // Every page: one request stopped at 500 test cases.
            return fetchAllPages<TestCase>('/testcases', engagementId ? { engagement_id: engagementId } : {});
        },
        enabled: enabled && allowed,
        staleTime: 30_000,
    });
}

/** Query parameters of ``GET /testcases`` for one server page. With
 *  ``tree`` the page is of top-level test cases plus all their descendants,
 *  and the total counts the top-level ones. */
export interface TestCasePageParams {
    /** One engagement (the engagement tabs) or several (the global list's filter). */
    engagement_id?: string | string[];
    /** Client ids; with include_descendants (default true) their sub-clients too. */
    client_id?: string[];
    include_descendants?: boolean;
    q?: string;
    category?: string[];
    tag?: string[];
    executed?: boolean;
    /** Run and passed / failed / with no result, or not run; any of them (one value also accepted). */
    result?: 'passed' | 'failed' | ('passed' | 'failed' | 'no_result' | 'not_run')[];
    /** Detection result keys; any of them. */
    detection?: string[];
    /** Runbook ids the test cases were applied from; any of them. */
    source_runbook?: string[];
    created_by?: string;
    /** Created on or after / on or before these days (UTC, inclusive). */
    created_after?: string;
    created_before?: string;
    tree?: boolean;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    skip: number;
    limit: number;
}

export function useTestCasesPage(params: TestCasePageParams, enabled: boolean = true) {
    const allowed = useEngagementViewGate(typeof params.engagement_id === 'string' ? params.engagement_id : undefined, 'testcase_view');
    return useQuery({
        queryKey: ['testcases', 'page', params],
        queryFn: () => fetchPage<TestCase>('/testcases', { ...params }),
        enabled: enabled && allowed,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

/** The unfiltered total in scope and the categories in use. */
export function useTestCaseFacets(engagementId?: string) {
    const allowed = useEngagementViewGate(engagementId, 'testcase_view');
    return useQuery({
        enabled: allowed,
        queryKey: ['testcases', 'facets', engagementId ?? null],
        queryFn: async () => {
            const { data } = await api.get<{ total: number; categories: string[] }>('/testcases/facets', {
                params: engagementId ? { engagement_id: engagementId } : {},
            });
            return data;
        },
        staleTime: 30_000,
    });
}

// Fetch single test case
export function useTestCase(id: string) {
    return useQuery({
        queryKey: ['testcases', id],
        queryFn: async () => {
            const { data } = await api.get<TestCase>(`/testcases/${id}`);
            return data;
        },
        enabled: !!id,
        staleTime: 30_000,
    });
}

// Create test case
export function useCreateTestCase() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (testcase: TestCaseCreate) => {
            const { data } = await api.post<TestCase>('/testcases', testcase);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
            queryClient.invalidateQueries({ queryKey: ['engagements', data.engagement_id, 'counts'] });
        },
    });
}

// Update test case
export function useUpdateTestCase() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, ...testcase }: TestCaseUpdate) => {
            const { data } = await api.put<TestCase>(`/testcases/${id}`, testcase);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
            queryClient.invalidateQueries({ queryKey: ['testcases', data.id] });
            queryClient.invalidateQueries({ queryKey: ['versions', 'testcase', data.id] });
            // Status / result feed the engagement counts, stats and the attack graph.
            queryClient.invalidateQueries({ queryKey: ['engagements', data.engagement_id] });
            // Vault / cleanup / evidence lists show the test case's title.
            invalidateLinkedLists(queryClient, data.engagement_id);
            queryClient.invalidateQueries({ queryKey: ['stats'] });
            queryClient.invalidateQueries({ queryKey: ['analytics'] });
            queryClient.invalidateQueries({ queryKey: ['attack-graph', data.engagement_id] });
        },
    });
}

// Delete test case (with optional cascade to delete all children)
export function useDeleteTestCase() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, cascade = false }: { id: string; cascade?: boolean }) => {
            await api.delete(`/testcases/${id}`, { params: cascade ? { cascade: true } : {} });
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
            queryClient.invalidateQueries({ queryKey: ['engagements'] });
            invalidateLinkedLists(queryClient);
        },
    });
}

// Unlink a finding from a test case
export const useUnlinkFinding = linkMutationHook<{ testcaseId: string; findingId: string }>('delete', p => `/testcases/${p.testcaseId}/findings/${p.findingId}`);

// Unlink an asset from a test case
export const useUnlinkAsset = linkMutationHook<{ testcaseId: string; assetId: string }>('delete', p => `/testcases/${p.testcaseId}/assets/${p.assetId}`);
