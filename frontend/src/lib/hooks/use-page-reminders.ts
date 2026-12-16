import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';

/** A reminder banner as pages show it (only enabled slots with text). */
export interface PageReminder {
    title: string;
    text: string;
    tone: PageReminderTone;
}

export type PageReminderTone = 'info' | 'warning';

/** One slot as Admin → Policies → Page reminders edits it. */
export interface PageReminderSlot {
    key: string;
    label: string;
    group: string;
    enabled: boolean;
    title: string;
    text: string;
    tone: PageReminderTone;
    default_title: string;
    default_text: string;
    default_tone: PageReminderTone;
    default_enabled: boolean;
}

export interface PageReminderSettings {
    slots: PageReminderSlot[];
    text_max: number;
    title_max: number;
}

export type PageReminderUpdate = Partial<Pick<PageReminderSlot, 'enabled' | 'title' | 'text' | 'tone'>>;

const KEY = ['page-reminders'];

/** Every enabled reminder by slot key: one request shared by every page,
 *  kept for five minutes (an admin save refreshes it at once). */
export function usePageReminders() {
    return useQuery({
        queryKey: KEY,
        queryFn: async () =>
            (await api.get<{ reminders: Record<string, PageReminder> }>('/page-reminders')).data.reminders,
        staleTime: 5 * 60_000,
    });
}

export function usePageReminderSettings(enabled = true) {
    return useQuery({
        queryKey: [...KEY, 'settings'],
        queryFn: async () => (await api.get<PageReminderSettings>('/page-reminders/settings')).data,
        staleTime: 30_000,
        enabled,
    });
}

export function useUpdatePageReminders() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (reminders: Record<string, PageReminderUpdate>) =>
            (await api.put<PageReminderSettings>('/page-reminders/settings', { reminders })).data,
        onSuccess: (data) => {
            qc.setQueryData([...KEY, 'settings'], data);
            qc.invalidateQueries({ queryKey: KEY, exact: true });
        },
    });
}
