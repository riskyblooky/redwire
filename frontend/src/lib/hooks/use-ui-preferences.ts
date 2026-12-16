/**
 * The caller's UI preferences (GET/PUT /users/me/preferences): sidebar pins,
 * the setup-checklist dismissal and the last changelog release they opened. Pure pin helpers live in lib/sidebar.ts.
 */
import { useCallback, useMemo } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api, { apiErrorMessage } from '../api';
import { useAuthStore } from '@/stores/auth-store';
import {
    MAX_PINS, isPinned, movePin, relabelPin, toggleSection, togglePin,
    type PinnedItem, type SidebarSectionId,
} from '@/lib/sidebar';

import type { PagingMode } from '@/lib/list-paging';
import type { QuickActionId } from '@/lib/quick-actions';

export type { PinnedItem } from '@/lib/sidebar';

export interface UiPreferences {
    pins: PinnedItem[];
    setup_checklist_dismissed: boolean;
    setup_acknowledged: string[];
    /** Newest release when they last opened /changelog (null: never). */
    changelog_seen_version: string | null;
    /** Sidebar sections the user collapsed (lib/sidebar.ts SIDEBAR_SECTIONS ids). */
    collapsed_sections: SidebarSectionId[];
    /** How API-paged lists page (lib/list-paging.ts). */
    list_paging: PagingMode;
    /** The dashboard header's quick actions, in order (lib/quick-actions.ts; up to 3). */
    dashboard_quick_actions: QuickActionId[];
}

export type UiPreferencesUpdate = Partial<Omit<UiPreferences, 'changelog_seen_version'>> & {
    changelog_seen_version?: string;
};

const KEY = ['ui-preferences'] as const;

export function useUiPreferences() {
    const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
    return useQuery<UiPreferences>({
        queryKey: KEY,
        queryFn: async () => (await api.get('/users/me/preferences')).data,
        enabled: isAuthenticated,
        staleTime: 5 * 60_000,
    });
}

export function useUpdateUiPreferences() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (data: UiPreferencesUpdate) => (await api.put('/users/me/preferences', data)).data as UiPreferences,
        // Optimistic: a pin shows up (or goes) at once; rolled back on error.
        onMutate: async (data) => {
            await qc.cancelQueries({ queryKey: KEY });
            const prev = qc.getQueryData<UiPreferences>(KEY);
            if (prev) qc.setQueryData<UiPreferences>(KEY, { ...prev, ...data });
            return { prev };
        },
        onError: (e, _data, ctx) => {
            if (ctx?.prev) qc.setQueryData(KEY, ctx.prev);
            toast.error(apiErrorMessage(e, 'Could not save your preferences'));
        },
        onSuccess: (saved) => {
            qc.setQueryData(KEY, saved);
            qc.invalidateQueries({ queryKey: ['setup-checklist'] });
        },
    });
}

/** Pin state and toggles for the sidebar and pin buttons. */
export function usePins() {
    const { data } = useUiPreferences();
    const update = useUpdateUiPreferences();
    const pins = useMemo(() => data?.pins ?? [], [data]);

    const toggle = useCallback((item: PinnedItem) => {
        const next = togglePin(pins, item);
        if (next === pins) {
            toast.error(`You can pin up to ${MAX_PINS} items — unpin one first`);
            return;
        }
        update.mutate({ pins: next });
    }, [pins, update]);

    /** Keep a pinned record's label (and engagement line) current when its page loads. */
    const relabel = useCallback((item: { kind: string; key: string; label: string; engagement_name?: string | null }) => {
        const next = relabelPin(pins, item);
        if (next) update.mutate({ pins: next });
    }, [pins, update]);

    /** Move the pin at ``from`` to ``to`` (drag, or move up / down). */
    const move = useCallback((from: number, to: number) => {
        const next = movePin(pins, from, to);
        if (next !== pins) update.mutate({ pins: next });
    }, [pins, update]);

    return {
        pins,
        loaded: !!data,
        isPinned: (item: { kind: string; key: string }) => isPinned(pins, item),
        toggle,
        relabel,
        move,
    };
}

/** Which sidebar sections the user collapsed, and the toggle (saved per user). */
export function useCollapsedSections() {
    const { data } = useUiPreferences();
    const update = useUpdateUiPreferences();
    const collapsed = useMemo(() => data?.collapsed_sections ?? [], [data]);
    const toggle = useCallback((id: SidebarSectionId) => {
        update.mutate({ collapsed_sections: toggleSection(collapsed, id) });
    }, [collapsed, update]);
    return { collapsed, isCollapsed: (id: SidebarSectionId) => collapsed.includes(id), toggle };
}
