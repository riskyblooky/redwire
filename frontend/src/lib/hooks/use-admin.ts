import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import { serializeListQuery, type ListEnvelope } from '@/lib/fetch-page';
import { downloadBlob, filenameFromDisposition } from '@/lib/download';
import { User, UserUpdate } from './use-auth';

/** A row of the admin users list. `can_manage`: the server will let the
 *  caller edit, reset or delete this account (manage_users plus the
 *  user-manager ceiling). */
export type AdminUser = User & { can_manage: boolean };

export function useAdminConfig() {
    return useQuery<{ session_timeout_hours: number }>({
        queryKey: ['admin', 'config'],
        queryFn: async () => {
            const response = await api.get('/admin/config');
            return response.data;
        },
        staleTime: Infinity,
    });
}

/** ``enabled``: false for a user who can't see the Users tab (a delegated
 *  admin-surface permission holder) — the list needs VIEW_ALL_USERS, and
 *  fetching it anyway polled 403s every 30s. */
export function useAdminUsers(enabled = true) {
    return useQuery<AdminUser[]>({
        queryKey: ['admin', 'users'],
        staleTime: 30_000,
        enabled,
        queryFn: async () => {
            const response = await api.get<ListEnvelope<AdminUser>>('/admin/users');
            return response.data.items;
        },
        // The online/last-active data can't change faster than the activity
        // heartbeat throttle (45s), so polling faster than that is pure waste.
        // A WS push isn't worth it here: it would broadcast frequent per-user
        // heartbeats site-wide for an admin-only view. Poll at 30s + on focus.
        refetchInterval: 30_000,
        refetchOnWindowFocus: true,
    });
}

/** The Operators table's server-side filters, search and sort (the CSV
 *  export takes the same). Booleans are sent as 'true' / 'false'. */
export type AdminUserFilters = {
    q?: string;
    role?: string[];
    is_active?: boolean;
    online?: boolean;
    auth_provider?: string;
    totp_enabled?: boolean;
    group_id?: string;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
};

/** One page of the Operators table. Polls like `useAdminUsers` (online
 *  status changes no faster than the 45s heartbeat). */
export function useAdminUsersPage(filters: AdminUserFilters, page: number, pageSize: number, enabled = true) {
    const params = { ...filters, skip: (page - 1) * pageSize, limit: pageSize };
    return useQuery({
        queryKey: ['admin', 'users', 'page', params],
        enabled,
        staleTime: 30_000,
        placeholderData: (prev) => prev,
        queryFn: async () => (await api.get<ListEnvelope<AdminUser>>('/admin/users', {
            params, paramsSerializer: { serialize: serializeListQuery },
        })).data,
        refetchInterval: 30_000,
        refetchOnWindowFocus: true,
    });
}

export interface AdminUserSummary { total: number; online: number; admins: number }

/** Counts for the Operators tab cards (the table itself is paged). */
export function useAdminUsersSummary(enabled = true) {
    return useQuery<AdminUserSummary>({
        queryKey: ['admin', 'users', 'summary'],
        enabled,
        staleTime: 30_000,
        queryFn: async () => (await api.get<AdminUserSummary>('/admin/users/summary')).data,
        refetchInterval: 30_000,
        refetchOnWindowFocus: true,
    });
}

/** Download the filtered Operators list as CSV (no secrets: the server
 *  writes only what the table shows). */
export async function exportAdminUsersCsv(filters: AdminUserFilters) {
    const res = await api.get('/admin/users/export', {
        params: filters, paramsSerializer: { serialize: serializeListQuery }, responseType: 'blob',
    });
    downloadBlob(res.data as Blob, filenameFromDisposition(res.headers['content-disposition'], 'operators.csv'));
}

export type BulkUserAction = 'add_group' | 'remove_group' | 'disable' | 'enable' | 'revoke_sessions';

export interface BulkUserResult {
    action: BulkUserAction;
    updated: string[];
    skipped: { user_id: string; username?: string | null; reason: string }[];
}

/** One action on many accounts. The server skips (with a reason) your own
 *  account, the last admin, accounts outside your user-manager ceiling and
 *  those already in the requested state. */
export function useBulkUserAction() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (body: { action: BulkUserAction; user_ids: string[]; group_id?: string }) =>
            (await api.post<BulkUserResult>('/admin/users/bulk', body)).data,
        onSettled: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'users'] });
            queryClient.invalidateQueries({ queryKey: ['users'] }); // assignee / member pickers
            queryClient.invalidateQueries({ queryKey: ['admin', 'groups'] }); // member counts
            queryClient.invalidateQueries({ queryKey: ['security-center'] }); // accounts, audit trail
        },
    });
}

export function useUpdateUser() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ userId, data }: { userId: string; data: UserUpdate }) => {
            const response = await api.put<User>(`/admin/users/${userId}`, data);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'users'] });
            queryClient.invalidateQueries({ queryKey: ['users'] }); // assignee / member pickers
        },
    });
}

export function useDeleteUser() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (userId: string) => {
            await api.delete(`/admin/users/${userId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'users'] });
            queryClient.invalidateQueries({ queryKey: ['users'] }); // assignee / member pickers
        },
    });
}
export function useCreateUser() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (data: {
            username: string;
            email: string;
            password: string;
            full_name?: string;
            role: string;
        }) => {
            const response = await api.post<User>('/admin/users', data);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'users'] });
            queryClient.invalidateQueries({ queryKey: ['users'] }); // assignee / member pickers
        },
    });
}

export function useResetPassword() {
    return useMutation({
        mutationFn: async (userId: string) => {
            const response = await api.post<{ temporary_password: string }>(`/admin/users/${userId}/reset-password`);
            return response.data;
        },
    });
}



// ── AI Settings hooks ────────────────────────────────────────────────

export interface AiSettings {
    ai_enabled: string;
    ai_api_key: string;
    ai_api_url: string;
    // "true" / "false". Mirrors ldap_tls_verify: when "false", the
    // backend's httpx client that hits ai_api_url skips certificate
    // verification. For operators pointing at an internal AI gateway
    // with a self-signed / private-CA cert. Default "true".
    ai_tls_verify: string;
    // JSON object string of custom headers (name → value) merged into
    // every outbound AI-API request. Empty string means "none". The
    // backend validates (RFC 7230 header-token names, no CRLF in
    // values, ≤32 entries) and silently drops any invalid row so a
    // stale config can't brick chat.
    ai_custom_headers: string;
    // Numeric string. Empty falls back to the 120s default. Bounded
    // [5, 600] on the backend; a stray 0 or "abc" also falls back.
    ai_request_timeout_seconds: string;
    // JSON object string of extra query params merged onto every
    // outbound AI-API request URL. Empty string means "none".
    ai_extra_query: string;
    // "true" / "false". When "false", the chat endpoint fetches the
    // full response non-streaming and forwards it as a single chunk
    // event — for proxies that strip SSE. Default "true".
    ai_streaming_enabled: string;
    ai_default_model: string;
    chatbot_enabled: string;
    mcp_enabled: string;
    ai_write_tools_enabled: string;
    mcp_url: string;
    // GHSA-f4j9-gvm9-frjw follow-up: token-budget compaction settings.
    // Numeric strings — backend stores everything in the AiSetting
    // (key, value) KV shape and coerces in the chat handler.
    ai_max_context_tokens?: string;
    ai_compact_keep_recent_turns?: string;
    ai_compact_threshold_pct?: string;
}

export function useAiSettings() {
    return useQuery<AiSettings>({
        queryKey: ['admin', 'ai-settings'],
        queryFn: async () => {
            const response = await api.get('/ai/settings');
            return response.data;
        },
        staleTime: 30_000,
    });
}

export function useUpdateAiSettings() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (data: Partial<AiSettings>) => {
            const response = await api.put<AiSettings>('/ai/settings', data);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'ai-settings'] });
            queryClient.invalidateQueries({ queryKey: ['ai', 'status'] });
        },
    });
}

export function useFetchAiModels() {
    return useMutation({
        mutationFn: async () => {
            const response = await api.post('/ai/fetch-models');
            return response.data as { models: string[] };
        },
    });
}


// ── Stats scope-mode toggle ──────────────────────────────────────────
//
// Controls whether non-admin callers of /analytics/* and /stats/* see
// platform-wide counts (with identifying fields stripped) or only
// engagements they're assigned to.

export type StatsScopeMode = 'global' | 'scoped';

export function useStatsScopeMode() {
    return useQuery<{ mode: StatsScopeMode }>({
        queryKey: ['admin', 'stats-scope-mode'],
        queryFn: async () => (await api.get('/admin/settings/stats-scope-mode')).data,
        staleTime: 60_000,
    });
}

export function useUpdateStatsScopeMode() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (mode: StatsScopeMode) => {
            const response = await api.put('/admin/settings/stats-scope-mode', { mode });
            return response.data as { mode: StatsScopeMode };
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'stats-scope-mode'] });
            // Stats responses change shape, so blow away the caches.
            queryClient.invalidateQueries({ queryKey: ['analytics'] });
            queryClient.invalidateQueries({ queryKey: ['stats'] });
        },
    });
}

// ── Finding history: which clients count as "the same client" ──

/** tree: the whole client family (parent and sub-clients); exact: the same client only. */
export interface FindingHistoryConfig {
    scope: 'tree' | 'exact';
}

export function useFindingHistoryConfig() {
    return useQuery<FindingHistoryConfig>({
        queryKey: ['admin', 'finding-history'],
        queryFn: async () => (await api.get('/admin/settings/finding-history')).data,
        staleTime: 60_000,
    });
}

export function useUpdateFindingHistoryConfig() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (cfg: FindingHistoryConfig) =>
            (await api.put('/admin/settings/finding-history', cfg)).data as FindingHistoryConfig,
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'finding-history'] });
            queryClient.invalidateQueries({ queryKey: ['finding-links'] });
            queryClient.invalidateQueries({ queryKey: ['previous-findings-review'] });
        },
    });
}

// ── Report review policy (a final report needs an approved draft first) ──

export interface ReportReviewConfig {
    required: boolean;
    min_approvals: number;
}

export function useReportReviewConfig() {
    return useQuery<ReportReviewConfig>({
        queryKey: ['admin', 'report-review'],
        queryFn: async () => (await api.get('/admin/settings/report-review')).data,
        staleTime: 60_000,
    });
}

export function useUpdateReportReviewConfig() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (cfg: ReportReviewConfig) =>
            (await api.put('/admin/settings/report-review', cfg)).data as ReportReviewConfig,
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'report-review'] });
            // Every engagement's review state depends on this policy.
            queryClient.invalidateQueries({ queryKey: ['engagement-reports'] });
            queryClient.invalidateQueries({ queryKey: ['report-preflight'] });
        },
    });
}

// ── Peer review policy (findings need N non-author approvals before VERIFIED) ──

export interface PeerReviewConfig {
    required: boolean;
    min_approvals: number;
}

export function usePeerReviewConfig() {
    return useQuery<PeerReviewConfig>({
        queryKey: ['admin', 'peer-review'],
        queryFn: async () => (await api.get('/admin/settings/peer-review')).data,
        staleTime: 60_000,
    });
}

export function useUpdatePeerReviewConfig() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (cfg: PeerReviewConfig) =>
            (await api.put('/admin/settings/peer-review', cfg)).data as PeerReviewConfig,
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'peer-review'] });
            // Every finding's review summary depends on this policy.
            queryClient.invalidateQueries({ queryKey: ['findings'] });
        },
    });
}

// ── Scoring policy (which scoring models may be used, site-wide) ──

export interface ScoringPolicyModelInfo { id: string; label: string; }
export interface ScoringPolicy {
    enabled_models: string[] | null;   // null = all available
    default_model: string | null;
    locked_model: string | null;       // forces one model everywhere
    available_models: ScoringPolicyModelInfo[];
}
export type ScoringPolicyUpdate = Pick<ScoringPolicy, 'enabled_models' | 'default_model' | 'locked_model'>;

export function useScoringPolicy() {
    return useQuery<ScoringPolicy>({
        queryKey: ['admin', 'scoring-policy'],
        queryFn: async () => (await api.get('/admin/settings/scoring')).data,
        staleTime: 60_000,
    });
}

export function useUpdateScoringPolicy() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (cfg: ScoringPolicyUpdate) =>
            (await api.put('/admin/settings/scoring', cfg)).data as ScoringPolicy,
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'scoring-policy'] });
            // The effective policy + model lists seen by finding pages change.
            queryClient.invalidateQueries({ queryKey: ['scoring'] });
        },
    });
}


// ── Health / version (unauthenticated; About panel and the login footer) ──

export interface HealthPayload {
    status: string;
    service: string;
    version: string;
    commit: string;
    build_time: string;
}

export function useHealth() {
    return useQuery<HealthPayload>({
        queryKey: ['about', 'health'],
        queryFn: async () => (await api.get<HealthPayload>('/health')).data,
        staleTime: 60_000,
        retry: false,
    });
}

// ── Deleted-engagement audit trail ──

export interface DeletedEngagementLogGroup {
    engagement_id: string;
    engagement_name?: string | null;
    deleted_at?: string | null;
    deleted_by?: string | null;
    log_count: number;
    first_at?: string | null;
    last_at?: string | null;
}

export interface DeletedEngagementLogEntry {
    id: string;
    created_at: string;
    username?: string | null;
    action: string;
    resource_type: string;
    resource_id: string;
    resource_name?: string | null;
    details?: string | null;
}

export function useDeletedEngagementLogs() {
    return useQuery({
        queryKey: ['admin', 'deleted-engagement-logs'],
        queryFn: async () => (await api.get<ListEnvelope<DeletedEngagementLogGroup>>('/admin/deleted-engagement-logs')).data.items,
        staleTime: 30_000,
    });
}

/** One page of a deleted engagement's audit rows, oldest first (`page` is
 *  1-based; `total` counts every row). */
export function useDeletedEngagementLogEntries(engagementId: string, page: number, pageSize: number) {
    const q = useQuery({
        queryKey: ['admin', 'deleted-engagement-logs', engagementId, { page, pageSize }],
        queryFn: async () => (await api.get<ListEnvelope<DeletedEngagementLogEntry>>(
            `/admin/deleted-engagement-logs/${engagementId}`,
            { params: { skip: (page - 1) * pageSize, limit: pageSize } })).data,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
    return { ...q, rows: q.data?.items ?? [], total: q.data?.total ?? 0 };
}
