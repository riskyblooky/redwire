import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';

// ── Types ──────────────────────────────────────────────────────────

export interface Plugin {
    id: string;
    slug: string;
    name: string;
    version: string;
    author: string;
    description: string;
    enabled: boolean;
    has_routes: boolean;
    has_event_listeners: boolean;
    has_widgets: boolean;
    has_nav_items: boolean;
    /** Widget / nav-item definitions from the plugin manifest (free-form). */
    widgets: Record<string, unknown>[];
    nav_items: Record<string, unknown>[];
    settings_schema: PluginSettingSchema[];
    error: string | null;
    /** Enabled, but its code wasn't loaded at startup (it was disabled
     *  then): routes and event handlers arrive with the next restart. */
    requires_restart?: boolean;
}

export interface PluginSettingSchema {
    key: string;
    label: string;
    type: string;
    required?: boolean;
    default?: string;
    description?: string;
    /** Takes effect only after a backend restart (manifest opt-in). */
    restart_required?: boolean;
}

export interface PluginSettingValue extends PluginSettingSchema {
    value: string | null;
    has_value: boolean;
}

// ── Data hooks ─────────────────────────────────────────────────────

export function usePlugins() {
    return useQuery({
        queryKey: ['plugins'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get('/plugins');
            return data as Plugin[];
        },
    });
}

export function usePluginSettings(pluginId: string) {
    return useQuery({
        queryKey: ['plugin-settings', pluginId],
        queryFn: async () => {
            const { data } = await api.get(`/plugins/${pluginId}/settings`);
            return data as { plugin_id: string; settings: PluginSettingValue[] };
        },
        enabled: !!pluginId,
    });
}

export function useTogglePlugin() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ pluginId, enabled }: { pluginId: string; enabled: boolean }) => {
            const { data } = await api.post<{ plugin_id: string; enabled: boolean; requires_restart: boolean }>(`/plugins/${pluginId}/${enabled ? 'enable' : 'disable'}`);
            return data;
        },
        onSuccess: () => {
            // The manifest.enabled flip on the backend is authoritative,
            // but three separate caches feed the UI: the admin list, the
            // sidebar nav-items, and every PluginSlot on any page. All
            // three must be invalidated or a disabled plugin's tab / nav
            // link lingers until the individual staleTime expires.
            qc.invalidateQueries({ queryKey: ['plugins'] });  // list + health
            qc.invalidateQueries({ queryKey: ['plugin-nav-items'] });
            qc.invalidateQueries({ queryKey: ['plugin-extensions'] });
            qc.invalidateQueries({ queryKey: ['plugin-page'] });
        },
    });
}

export function useSavePluginSettings() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ pluginId, settings }: { pluginId: string; settings: { key: string; value: string | null }[] }) => {
            const { data } = await api.put<{ plugin_id: string; settings: PluginSettingValue[] }>(`/plugins/${pluginId}/settings`, { settings });
            return data;
        },
        onSuccess: (_, vars) => {
            qc.invalidateQueries({ queryKey: ['plugin-settings', vars.pluginId] });
            // A restart_required setting changes the pending-restart banner.
            qc.invalidateQueries({ queryKey: ['plugins', 'health'] });
        },
    });
}

export interface PluginNavItem { label: string; path: string; icon?: string; plugin_id: string; plugin_name: string }

/** Sidebar entries contributed by enabled plugins (none if the call fails). */
export function usePluginNavItems() {
    return useQuery<PluginNavItem[]>({
        queryKey: ['plugin-nav-items'],
        queryFn: async () => {
            try {
                return (await api.get<PluginNavItem[]>('/plugins/nav-items')).data;
            } catch { return []; }
        },
        staleTime: 60_000,
    });
}

// ── Runtime health (GET /plugins/health, manage_plugins) ───────────

export type PluginRuntimeStatus = 'loaded' | 'failed' | 'disabled' | 'pending_restart';

export interface PluginPendingReason {
    /** enabled | installed | upgraded | removed | settings */
    code: string;
    message: string;
}

export interface PluginHealthEntry {
    id: string;
    slug: string;
    name: string;
    version: string | null;
    status: PluginRuntimeStatus;
    enabled: boolean;
    loaded: boolean;
    /** One-line summary; the traceback stays in the server log. */
    error: string | null;
    pending_restart: boolean;
    pending_reasons: PluginPendingReason[];
    migrations: { status: 'none' | 'applied' | 'pending' | 'unknown'; heads?: string[]; current?: string[] };
    routes: { provided: boolean; registered: boolean; count: number };
    event_handlers: { provided: boolean; count: number; events: string[] };
}

export interface PluginHealth {
    restart_required: boolean;
    pending: { id: string; name: string; reasons: PluginPendingReason[] }[];
    booted_at: string;
    plugins: PluginHealthEntry[];
}

/** Keyed under ['plugins'] so the toggle's invalidation refreshes it. */
export function usePluginHealth() {
    return useQuery({
        queryKey: ['plugins', 'health'],
        staleTime: 30_000,
        queryFn: async () => (await api.get<PluginHealth>('/plugins/health')).data,
    });
}

// ── Shared plugin page layout (GET /plugins/pages/{slug}) ──────────

export interface PluginPageInfo {
    slug: string;
    status: 'active' | 'disabled' | 'failed' | 'pending_restart' | 'forbidden' | 'not_found';
    plugin_id?: string | null;
    name?: string | null;
    version?: string | null;
    description?: string | null;
}

export function usePluginPageInfo(slug: string | null) {
    return useQuery({
        queryKey: ['plugin-page', slug],
        staleTime: 30_000,
        enabled: !!slug,
        queryFn: async () => (await api.get<PluginPageInfo>(`/plugins/pages/${encodeURIComponent(slug!)}`)).data,
    });
}
