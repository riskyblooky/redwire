import { useMutation, useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import api from '../api';
import { setUsageEnabled } from '../usage';

export interface UsageFeature {
    key: string;
    kind: 'VIEW' | 'CLICK';
    events: number;
    last_day: string | null;
    weekly: number[];                // 12 weeks, oldest first
    users_7d: number | null;         // null: unknown (Redis was unavailable)
    users_30d: number | null;
    peak_users_30d: number | null;
}

export interface UsageSummary {
    enabled: boolean;
    days: number;
    since: string;
    until: string;
    people_available: boolean;
    active: { users_7d: number | null; users_30d: number | null; peak_users_30d: number | null };
    features: UsageFeature[];
}

export interface UsageSettings {
    enabled: boolean;
    retention_days: number;
}

export function useUsageSummary(days: number) {
    return useQuery({
        queryKey: ['usage-analytics', 'summary', days],
        queryFn: async () => (await api.get<UsageSummary>('/admin/usage/summary', { params: { days } })).data,
        staleTime: 30_000,
        refetchInterval: 60_000, // counts arrive about once a minute
        placeholderData: keepPreviousData,
    });
}

export function useUsageSettings() {
    return useQuery({
        queryKey: ['usage-analytics', 'settings'],
        queryFn: async () => (await api.get<UsageSettings>('/admin/usage/settings')).data,
        staleTime: 30_000,
    });
}

export function useUpdateUsageSettings() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: Partial<UsageSettings>) => (await api.put<UsageSettings>('/admin/usage/settings', body)).data,
        onSuccess: (s) => {
            setUsageEnabled(s.enabled); // this browser starts (or stops) counting now, not on its next page load
            qc.invalidateQueries({ queryKey: ['usage-analytics'] });
        },
    });
}

export function usePurgeUsageData() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async () => (await api.post<{ deleted_rows: number }>('/admin/usage/purge')).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: ['usage-analytics'] }),
    });
}
