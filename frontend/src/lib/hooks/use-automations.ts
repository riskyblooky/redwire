import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import api from '@/lib/api';

export interface AutomationCondition {
    field: string;
    operator: string;
    value: string;
}

export interface AutomationAction {
    type: string;
    // notify_users
    user_ids?: string[];
    message?: string;
    // notify_role
    role?: string;
    // webhook
    url?: string;
    method?: string;
    headers?: Record<string, string>;
    body_template?: string;
    // email
    recipients?: string[];
    subject?: string;
    body?: string;
    // add_tags
    tag_ids?: string[];
}

export interface AutomationRule {
    id: string;
    name: string;
    description?: string;
    trigger_type: string;
    conditions: AutomationCondition[];
    actions: AutomationAction[];
    is_enabled: boolean;
    created_by: string;
    engagement_id?: string | null;
    owner_user_id?: string | null;
    is_personal?: boolean;
    created_at: string;
    updated_at: string;
    last_triggered_at?: string;
    trigger_count: number;
    /** Trigger parameters, e.g. { days: 7 } for engagement_ending. */
    trigger_config?: AutomationTriggerConfig | null;
    /** The newest run-log entry: SUCCESS / PARTIAL / FAILED / SKIPPED. */
    last_run_status?: AutomationRunStatus | null;
    last_run_at?: string | null;
}

export interface AutomationTriggerConfig {
    days?: number;
}

export type AutomationRunStatus = 'SUCCESS' | 'PARTIAL' | 'FAILED' | 'SKIPPED';

export interface AutomationActionResult {
    index: number;
    type: string;
    status: 'SUCCESS' | 'FAILED' | 'SKIPPED';
    detail: string;
}

export interface AutomationRun {
    id: string;
    rule_id: string;
    trigger_type: string;
    resource_type?: string | null;
    resource_id?: string | null;
    resource_name?: string | null;
    engagement_id?: string | null;
    started_at: string;
    finished_at?: string | null;
    status: AutomationRunStatus;
    action_results: AutomationActionResult[];
}

export interface AutomationTestEvent {
    id: string;
    source: 'activity' | 'schedule';
    action: string;
    resource_type?: string | null;
    resource_id?: string | null;
    resource_name?: string | null;
    engagement_id?: string | null;
    details?: string | null;
    created_at?: string | null;
}

export type DryRunParamValue = string | number | boolean | null | DryRunParamValue[] | { [key: string]: DryRunParamValue };

export interface AutomationDryRunAction {
    index: number;
    type: string;
    status: 'WOULD_RUN' | 'WOULD_SKIP' | 'WOULD_FAIL' | 'ERROR';
    detail: string;
    params: Record<string, DryRunParamValue>;
}

export interface AutomationDryRun {
    rule_id: string;
    dry_run: true;
    recorded: boolean;
    event: AutomationTestEvent | null;
    context: Record<string, DryRunParamValue>;
    conditions: { field?: string; operator?: string; value?: DryRunParamValue; actual?: DryRunParamValue; matched: boolean }[];
    would_fire: boolean;
    actions: AutomationDryRunAction[];
}

export interface TriggerType {
    value: string;
    label: string;
    icon: string;
    fields: string[];
    /** Rule-level trigger parameters (trigger_config keys), e.g. ['days']. */
    params?: string[];
    /** Time-based: fired by the scheduler rather than an activity event. */
    scheduled?: boolean;
}

export function useAutomations(enabled = true) {
    return useQuery<AutomationRule[]>({
        queryKey: ['automations'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get('/automations');
            return data.items;
        },
        // Org rules need automation_view; callers without it pass false so
        // the page doesn't fire a request that can only 403.
        enabled,
    });
}

export function useMyPersonalAutomations() {
    return useQuery<AutomationRule[]>({
        queryKey: ['automations', 'personal'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get('/automations', { params: { scope: 'personal' } });
            return data.items;
        },
    });
}

export function useTriggerTypes() {
    return useQuery<TriggerType[]>({
        queryKey: ['trigger-types'],
        queryFn: async () => {
            const { data } = await api.get('/automations/trigger-types');
            return data.trigger_types;
        },
    });
}

export function useCreateAutomation() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (payload: Partial<AutomationRule>) => {
            const { data } = await api.post<AutomationRule>('/automations', payload);
            return data;
        },
        onSuccess: () => qc.invalidateQueries({ queryKey: ['automations'] }),
    });
}

export function useUpdateAutomation() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...payload }: Partial<AutomationRule> & { id: string }) => {
            const { data } = await api.put<AutomationRule>(`/automations/${id}`, payload);
            return data;
        },
        onSuccess: () => qc.invalidateQueries({ queryKey: ['automations'] }),
    });
}

export function useDeleteAutomation() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/automations/${id}`);
        },
        onSuccess: () => qc.invalidateQueries({ queryKey: ['automations'] }),
    });
}

export function useSetAutomationEnabled() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, enabled }: { id: string; enabled: boolean }) => {
            const { data } = await api.post<AutomationRule>(`/automations/${id}/${enabled ? 'enable' : 'disable'}`);
            return data;
        },
        onSuccess: () => qc.invalidateQueries({ queryKey: ['automations'] }),
    });
}

export function useTriggerAutomation() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            const { data } = await api.post<AutomationRule>(`/automations/${id}/run`);
            return data;
        },
        onSuccess: () => qc.invalidateQueries({ queryKey: ['automations'] }),
    });
}

/** A rule's run log, newest first (automation_view; a personal rule's owner). */
export function useAutomationRuns(ruleId: string | null, limit = 50) {
    return useQuery<{ items: AutomationRun[]; total: number }>({
        queryKey: ['automations', ruleId, 'runs', limit],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get(`/automations/${ruleId}/runs`, { params: { limit } });
            return data;
        },
        enabled: !!ruleId,
    });
}

/** A run in the all-rules history, with the rule that fired. */
export interface AutomationRunLogEntry extends AutomationRun {
    rule_name: string;
    rule_is_personal: boolean;
}

export interface AutomationRunFilters {
    page: number;
    pageSize: number;
    status?: AutomationRunStatus | null;
    scope?: 'org' | 'personal' | null;
    ruleId?: string | null;
    q?: string;
}

/** Every visible rule's runs, newest first: org rules (automation_view) and
 *  the caller's own personal rules. Server-paged. */
export function useAllAutomationRuns(f: AutomationRunFilters) {
    return useQuery<{ items: AutomationRunLogEntry[]; total: number }>({
        queryKey: ['automations', 'runs', f],
        staleTime: 30_000,
        placeholderData: keepPreviousData,
        queryFn: async () => {
            const { data } = await api.get('/automations/runs', {
                params: {
                    skip: (f.page - 1) * f.pageSize, limit: f.pageSize,
                    status: f.status || undefined, scope: f.scope || undefined,
                    rule_id: f.ruleId || undefined, q: f.q || undefined,
                },
            });
            return data;
        },
    });
}

/** Recent events a dry run can use (automation_edit). */
export function useAutomationTestEvents(ruleId: string | null) {
    return useQuery<AutomationTestEvent[]>({
        queryKey: ['automations', ruleId, 'test-events'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get(`/automations/${ruleId}/test-events`);
            return data.items;
        },
        enabled: !!ruleId,
    });
}

/** Dry run: resolves what the rule would do; sends and records nothing. */
export function useTestAutomation() {
    return useMutation({
        mutationFn: async ({ id, event_id }: { id: string; event_id?: string | null }) => {
            const { data } = await api.post<AutomationDryRun>(`/automations/${id}/test`, { event_id: event_id || null });
            return data;
        },
    });
}
