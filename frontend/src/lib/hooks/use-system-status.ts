import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

/** GET /admin/system-status (Admin → About). Needs manage_site_settings
 *  (read-only admins pass). */
export type SystemState = 'ok' | 'warn' | 'fail' | 'unknown';

export interface SystemStatusItem {
    key: string;
    label: string;
    state: SystemState;
    summary: string;
    details: { label: string; value: string }[];
    /** How full (disk, Redis vs maxmemory), when it applies. */
    usage_pct: number | null;
}

export interface SystemStatus {
    overall: Exclude<SystemState, 'unknown'>;
    generated_at: string;
    items: SystemStatusItem[];
}

const KEY = ['admin', 'system-status'];

export function useSystemStatus(enabled = true) {
    return useQuery({
        queryKey: KEY,
        queryFn: async () => (await api.get<SystemStatus>('/admin/system-status')).data,
        staleTime: 30_000,
        enabled,
    });
}

/** Re-run every probe and recount the object store (otherwise cached 10 min). */
export function useRefreshSystemStatus() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async () => (await api.get<SystemStatus>('/admin/system-status', { params: { refresh: true } })).data,
        onSuccess: (data) => qc.setQueryData(KEY, data),
    });
}
