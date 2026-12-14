import { useQuery } from '@tanstack/react-query';
import api from '../api';

interface OverviewStats {
    total_findings: number;
    total_engagements: number;
    active_engagements: number;
    total_evidence: number;
    critical_high_findings: number;
    critical_findings: number;
    active_users: number;
    total_users: number;
    avg_cvss: number;
}

interface TimelineData {
    date: string;
    count: number;
}

interface SeverityDistribution {
    severity: string;
    count: number;
}

interface UserActivity {
    // username / full_name / profile_photo are nullable: stripped in
    // global stats mode for non-admin callers (see STATS_SCOPE_MODE).
    username: string | null;
    full_name: string | null;
    profile_photo: string | null;
    role: string;
    activity_count: number;
}

interface EngagementStatusDistribution {
    status: string;
    count: number;
}

interface FindingsByCategory {
    category: string;
    count: number;
}

interface FindingsByStatus {
    status: string;
    count: number;
}

interface EngagementType {
    type: string;
    count: number;
}

interface EngagementPerformance {
    // engagement_id, engagement + client are nullable in global stats mode for non-admins.
    engagement_id: string | null;
    engagement: string | null;
    client: string | null;
    findings_count: number;
    avg_cvss: number;
}

interface EngagementMetrics {
    avg_duration_days: number;
    per_engagement: EngagementPerformance[];
    /** One row per client record (client_id null for a free-text client name). */
    by_client: { client: string | null; client_id: string | null; count: number }[];
}

interface OperatorPerformance {
    user_id: string | null;
    username: string | null;
    full_name: string | null;
    profile_photo: string | null;
    role: string;
    last_active: string | null;
    total_findings: number;
    critical: number;
    high: number;
    medium: number;
    low: number;
    info: number;
    engagement_count: number;
    testcases_total: number;
    testcases_executed: number;
    testcases_successful: number;
}

interface TestCaseStats {
    total: number;
    executed: number;
    successful: number;
    execution_rate: number;
    success_rate: number;
    by_category: { category: string; total: number; executed: number; successful: number }[];
    /** Per configured detection result, in the configured order. */
    by_detection: { result: string; outcome: string; count: number }[];
    assessed: number;
    detected: number;
    partial: number;
    missed: number;
    /** detected ÷ assessed (partial counted apart), percent. */
    detection_rate: number;
}

interface CleanupStats {
    total: number;
    distribution: { status: string; count: number }[];
}

/** Range + scope of a stats query. ``clientId`` narrows to a client and its
 *  descendants (on the endpoints that also take an engagement). */
export interface StatsParams {
    startDate?: string;
    endDate?: string;
    engagementId?: string;
    clientId?: string;
}

// Shared param builder
function buildParams(params?: StatsParams) {
    const p = new URLSearchParams();
    if (params?.startDate) p.append('start_date', params.startDate);
    if (params?.endDate) p.append('end_date', params.endDate);
    if (params?.engagementId && params.engagementId !== 'global') p.append('engagement_id', params.engagementId);
    if (params?.clientId) p.append('client_id', params.clientId);
    return p.toString();
}

// ─── Effort / time-on-task ───

export interface TimeOnTaskRow {
    resource_type: string;
    total_minutes: number;
    sessions: number;
    contributors: number;
    pings: number;
}
export interface TimeOnTask {
    days: number;
    by_resource_type: TimeOnTaskRow[];
    total_minutes: number;
}

export function useTimeOnTask(engagementId?: string, days: number = 30, clientId?: string) {
    return useQuery<TimeOnTask>({
        queryKey: ['stats', 'time-on-task', engagementId, days, clientId],
        queryFn: async () => {
            const params = new URLSearchParams();
            if (engagementId && engagementId !== 'global') params.append('engagement_id', engagementId);
            if (clientId) params.append('client_id', clientId);
            params.append('days', String(days));
            return (await api.get(`/stats/time-on-task?${params.toString()}`)).data;
        },
    });
}

// ─── Existing hooks (enhanced) ───

export function useOverviewStats(engagementId?: string, clientId?: string) {
    return useQuery<OverviewStats>({
        queryKey: ['stats', 'overview', engagementId, clientId],
        queryFn: async () => {
            const params = new URLSearchParams();
            if (engagementId && engagementId !== 'global') params.append('engagement_id', engagementId);
            if (clientId) params.append('client_id', clientId);
            return (await api.get(`/stats/overview?${params.toString()}`)).data;
        },
    });
}

interface FindingsTimelineParams {
    days?: number;
    startDate?: string;
    endDate?: string;
    engagementId?: string;
    clientId?: string;
}

export function useFindingsTimeline(params: number | FindingsTimelineParams = 30, options?: { enabled?: boolean }) {
    const queryParams = typeof params === 'number' ? { days: params } : params;
    return useQuery<{ timeline: TimelineData[]; start_date: string; end_date: string }>({
        queryKey: ['stats', 'findings-timeline', queryParams],
        queryFn: async () => {
            const urlParams = new URLSearchParams();
            if (queryParams.days) urlParams.append('days', queryParams.days.toString());
            if (queryParams.startDate) urlParams.append('start_date', queryParams.startDate);
            if (queryParams.endDate) urlParams.append('end_date', queryParams.endDate);
            if (queryParams.engagementId && queryParams.engagementId !== 'global')
                urlParams.append('engagement_id', queryParams.engagementId);
            if (queryParams.clientId) urlParams.append('client_id', queryParams.clientId);
            return (await api.get(`/stats/findings-timeline?${urlParams.toString()}`)).data;
        },
        enabled: options?.enabled ?? true,
    });
}

export function useSeverityDistribution(params?: StatsParams, options?: { enabled?: boolean }) {
    return useQuery<{ distribution: SeverityDistribution[] }>({
        queryKey: ['stats', 'severity-distribution', params],
        queryFn: async () => (await api.get(`/stats/severity-distribution?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

export function useUserActivity(params?: StatsParams, options?: { enabled?: boolean }) {
    return useQuery<{ top_contributors: UserActivity[] }>({
        queryKey: ['stats', 'user-activity', params],
        queryFn: async () => (await api.get(`/stats/user-activity?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

export function useEngagementStatus(params?: StatsParams, options?: { enabled?: boolean }) {
    return useQuery<{ distribution: EngagementStatusDistribution[] }>({
        queryKey: ['stats', 'engagement-status', params],
        queryFn: async () => (await api.get(`/stats/engagement-status?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

// ─── New hooks ───

export function useFindingsByCategory(params?: StatsParams, options?: { enabled?: boolean }) {
    return useQuery<{ categories: FindingsByCategory[] }>({
        queryKey: ['stats', 'findings-by-category', params],
        queryFn: async () => (await api.get(`/stats/findings-by-category?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

export function useFindingsByStatus(params?: StatsParams, options?: { enabled?: boolean }) {
    return useQuery<{ statuses: FindingsByStatus[] }>({
        queryKey: ['stats', 'findings-by-status', params],
        queryFn: async () => (await api.get(`/stats/findings-by-status?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

/** ``engagementId`` narrows to one engagement (the dashboard scope); ``clientId`` isn't supported here. */
export function useEngagementTypeStats(params?: Omit<StatsParams, 'clientId'>, options?: { enabled?: boolean }) {
    return useQuery<{ types: EngagementType[] }>({
        queryKey: ['stats', 'engagement-types', params],
        queryFn: async () => (await api.get(`/stats/engagement-types?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

export function useEngagementMetrics(params?: { startDate?: string; endDate?: string }) {
    return useQuery<EngagementMetrics>({
        queryKey: ['stats', 'engagement-metrics', params],
        queryFn: async () => (await api.get(`/stats/engagement-metrics?${buildParams(params)}`)).data,
    });
}

export function useOperatorPerformance(params?: { startDate?: string; endDate?: string }) {
    return useQuery<{ operators: OperatorPerformance[] }>({
        queryKey: ['stats', 'operator-performance', params],
        queryFn: async () => (await api.get(`/stats/operator-performance?${buildParams(params)}`)).data,
    });
}

export function useTestCaseStats(params?: StatsParams, options?: { enabled?: boolean }) {
    return useQuery<TestCaseStats>({
        queryKey: ['stats', 'testcase-stats', params],
        queryFn: async () => (await api.get(`/stats/testcase-stats?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

export function useCleanupStats(params?: StatsParams, options?: { enabled?: boolean }) {
    return useQuery<CleanupStats>({
        queryKey: ['stats', 'cleanup-stats', params],
        queryFn: async () => (await api.get(`/stats/cleanup-stats?${buildParams(params)}`)).data,
        enabled: options?.enabled ?? true,
    });
}

interface ClientStat {
    client: string | null;
    /** The client record; null for engagements grouped by their free-text client name. */
    client_id: string | null;
    engagement_count: number;
    avg_duration_days: number;
    total_findings: number;
    critical: number;
    high: number;
    medium: number;
    low: number;
    info: number;
    avg_cvss: number;
    engagement_types: { type: string; count: number }[];
}

/** Per-client rollup for the analytics page (not the client detail panel's useClientStats in use-clients). */
export function useStatsByClient(params?: { startDate?: string; endDate?: string }) {
    return useQuery<{ clients: ClientStat[] }>({
        queryKey: ['stats', 'client-stats', params],
        queryFn: async () => (await api.get(`/stats/client-stats?${buildParams(params)}`)).data,
    });
}
