/**
 * The caller's UI preferences (GET/PUT /users/me/preferences): sidebar
 * pins, the setup-checklist dismissal and the last changelog release they
 * opened. Pins and collapsed sections are edited through operations
 * (POST /users/me/preferences/ops, see useUiPreferenceOps). Pure pin helpers live in lib/sidebar.ts.
 */
import { useCallback, useMemo } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import api, { apiErrorMessage } from '../api';
import { useAuthStore } from '@/stores/auth-store';
import {
    MAX_PINS, isPinned, movePin, relabelPin, togglePin,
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

/**
 * List edits sent as operations (POST /users/me/preferences/ops), applied by the
 * server to the list as stored now, so a second browser or tab editing pins
 * can't wipe this one's change (a whole list from a stale cache could).
 */
export type UiPreferencesOp =
    | { op: 'pin_add'; item: PinnedItem }
    | { op: 'pin_remove'; kind: string; key: string }
    | { op: 'pin_relabel'; kind: string; key: string; label: string; engagement_name?: string | null }
    | { op: 'pin_move'; kind: string; key: string; after: { kind: string; key: string } | null }
    | { op: 'section_collapse'; section: SidebarSectionId; collapsed: boolean };

/** Apply ops to the cached copy (optimistic; the server's reply replaces it). */
function applyOpsLocally(prefs: UiPreferences, ops: UiPreferencesOp[]): UiPreferences {
    let pins = prefs.pins;
    let collapsed = prefs.collapsed_sections;
    for (const o of ops) {
        if (o.op === 'pin_add') {
            if (!isPinned(pins, o.item)) pins = [...pins, o.item];
        } else if (o.op === 'pin_remove') {
            pins = pins.filter(p => !(p.kind === o.kind && p.key === o.key));
        } else if (o.op === 'pin_relabel') {
            pins = relabelPin(pins, o) ?? pins;
        } else if (o.op === 'pin_move') {
            const from = pins.findIndex(p => p.kind === o.kind && p.key === o.key);
            if (from < 0) continue;
            const rest = pins.filter((_, i) => i !== from);
            const at = o.after ? rest.findIndex(p => p.kind === o.after!.kind && p.key === o.after!.key) + 1 : 0;
            if (o.after && at === 0) continue;
            pins = [...rest.slice(0, at), pins[from], ...rest.slice(at)];
        } else if (o.op === 'section_collapse') {
            const isOn = collapsed.includes(o.section);
            if (o.collapsed && !isOn) collapsed = [...collapsed, o.section];
            if (!o.collapsed && isOn) collapsed = collapsed.filter(c => c !== o.section);
        }
    }
    return { ...prefs, pins, collapsed_sections: collapsed };
}

export function useUiPreferenceOps() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (ops: UiPreferencesOp[]) => (await api.post('/users/me/preferences/ops', { ops })).data as UiPreferences,
        onMutate: async (ops) => {
            await qc.cancelQueries({ queryKey: KEY });
            const prev = qc.getQueryData<UiPreferences>(KEY);
            if (prev) qc.setQueryData<UiPreferences>(KEY, applyOpsLocally(prev, ops));
            return { prev };
        },
        onError: (e, _ops, ctx) => {
            if (ctx?.prev) qc.setQueryData(KEY, ctx.prev);
            toast.error(apiErrorMessage(e, 'Could not save your preferences'));
            // The stored list may differ from ours (another browser): reload it.
            qc.invalidateQueries({ queryKey: KEY });
        },
        onSuccess: (saved) => {
            qc.setQueryData(KEY, saved);
        },
    });
}

/** Pin state and toggles for the sidebar and pin buttons. */
export function usePins() {
    const { data } = useUiPreferences();
    const patch = useUiPreferenceOps();
    const pins = useMemo(() => data?.pins ?? [], [data]);

    const toggle = useCallback((item: PinnedItem) => {
        const next = togglePin(pins, item);
        if (next === pins) {
            toast.error(`You can pin up to ${MAX_PINS} items — unpin one first`);
            return;
        }
        if (isPinned(pins, item)) patch.mutate([{ op: 'pin_remove', kind: item.kind, key: item.key }]);
        else patch.mutate([{ op: 'pin_add', item: next[next.length - 1] }]);
    }, [pins, patch]);

    /** Keep a pinned record's label (and engagement line) current when its page loads. */
    const relabel = useCallback((item: { kind: string; key: string; label: string; engagement_name?: string | null }) => {
        const next = relabelPin(pins, item);
        if (!next) return;
        const hit = next.find(p => p.kind === item.kind && p.key === item.key);
        if (!hit) return;
        patch.mutate([{
            op: 'pin_relabel', kind: hit.kind, key: hit.key, label: hit.label,
            ...(item.engagement_name !== undefined ? { engagement_name: hit.engagement_name ?? null } : {}),
        }]);
    }, [pins, patch]);

    /** Move the pin at ``from`` to ``to`` (drag, or move up / down): sent as
     *  "after <the pin before it>" so it lands right against the stored list. */
    const move = useCallback((from: number, to: number) => {
        const next = movePin(pins, from, to);
        if (next === pins) return;
        const moved = pins[from];
        const at = next.findIndex(p => p.kind === moved.kind && p.key === moved.key);
        const before = at > 0 ? next[at - 1] : null;
        patch.mutate([{
            op: 'pin_move', kind: moved.kind, key: moved.key,
            after: before ? { kind: before.kind, key: before.key } : null,
        }]);
    }, [pins, patch]);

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
    const patch = useUiPreferenceOps();
    const collapsed = useMemo(() => data?.collapsed_sections ?? [], [data]);
    const toggle = useCallback((id: SidebarSectionId) => {
        patch.mutate([{ op: 'section_collapse', section: id, collapsed: !collapsed.includes(id) }]);
    }, [collapsed, patch]);
    return { collapsed, isCollapsed: (id: SidebarSectionId) => collapsed.includes(id), toggle };
}
