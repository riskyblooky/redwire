import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import type { ListEnvelope } from '@/lib/fetch-page';

export interface NotificationItem {
    id: string;
    user_id: string;
    event_type: string;
    title: string;
    message?: string;
    link?: string;
    is_read: boolean;
    actor: string | null;
    actor_username: string | null;
    actor_full_name: string | null;
    actor_profile_photo: string | null;
    engagement_id?: string;
    created_at: string;
}

export interface NotificationPreference {
    event_type: string;
    label: string;
    site_muted: boolean;
    email_muted: boolean;
}

export function useNotifications(limit = 20) {
    return useQuery<NotificationItem[]>({
        queryKey: ['notifications', limit],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<NotificationItem>>(`/notifications?limit=${limit}`);
            return data.items;
        },
        // WS ('notification' → invalidate ['notifications'] in dashboard-layout)
        // is the primary path; this poll is just a recovery net for missed pushes.
        refetchInterval: 300000, // 5-min fallback
    });
}

export interface NotificationBrowseParams {
    skip?: number;
    limit?: number;
    read_status?: 'read' | 'unread' | '';
    event_type?: string;
    q?: string;
    sort_order?: 'asc' | 'desc';
}

export interface NotificationBrowseResult {
    items: NotificationItem[];
    total: number;
}

/** Paginated + filtered notifications for the full notifications page. Keyed
 *  separately from the dropdown's plain ['notifications', limit] cache, but all
 *  notification mutations invalidate the broad ['notifications'] key so this
 *  refreshes too. */
export function useNotificationsBrowse(params: NotificationBrowseParams) {
    return useQuery<NotificationBrowseResult>({
        queryKey: ['notifications', 'browse', params],
        staleTime: 30_000,
        placeholderData: (prev) => prev,
        queryFn: async () => {
            const sp = new URLSearchParams();
            sp.set('skip', String(params.skip ?? 0));
            sp.set('limit', String(params.limit ?? 25));
            if (params.read_status) sp.set('read_status', params.read_status);
            if (params.event_type) sp.set('event_type', params.event_type);
            if (params.q) sp.set('q', params.q);
            sp.set('sort_order', params.sort_order ?? 'desc');
            const { data } = await api.get(`/notifications?${sp.toString()}`);
            return data;
        },
    });
}

export function useMarkUnread() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.post(`/notifications/${id}/unread`);
        },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['notifications'] });
        },
    });
}

export function useUnreadCount() {
    return useQuery<number>({
        queryKey: ['notifications', 'unread-count'],
        queryFn: async () => {
            const { data } = await api.get('/notifications/unread-count');
            return data.count;
        },
        refetchInterval: false, // driven by WS push, no polling needed
    });
}

export function useMarkRead() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.post(`/notifications/${id}/read`);
        },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['notifications'] });
        },
    });
}

export function useMarkAllRead() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async () => {
            await api.post('/notifications/mark-all-read');
        },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['notifications'] });
        },
    });
}

export function useClearAllNotifications() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async () => {
            await api.post('/notifications/clear-all');
        },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['notifications'] });
        },
    });
}

export function useDeleteNotification() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/notifications/${id}`);
        },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['notifications'] });
        },
    });
}

export function useNotificationPreferences() {
    return useQuery<NotificationPreference[]>({
        queryKey: ['notification-preferences'],
        queryFn: async () => {
            const { data } = await api.get('/notifications/preferences');
            return data;
        },
    });
}

export function useUpdateNotificationPreferences() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (prefs: Array<{ event_type: string; site_muted: boolean; email_muted: boolean }>) => {
            await api.put('/notifications/preferences', prefs);
        },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: ['notification-preferences'] });
        },
    });
}
