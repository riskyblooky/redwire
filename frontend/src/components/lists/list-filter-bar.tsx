'use client';

/**
 * The filter row of the global Findings / Test Cases / Assets / Engagements
 * lists: the list's own controls (passed as children), the shared
 * Engagement (not on the engagements list) and Client pickers, the "include
 * sub-clients" switch when a client is picked, and "Clear filters". State
 * lives in the URL (lib/list-filters).
 */

import { useMemo, type ReactNode } from 'react';
import { Briefcase, Building2, FilterX } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Switch } from '@/components/ui/switch';
import { MultiSelectFilter, type MultiSelectOption } from '@/components/ui/multi-select-filter';
import { useEngagements } from '@/lib/hooks/use-engagements';
import { useClients } from '@/lib/hooks/use-clients';
import { useGlobalPermissionsQuery } from '@/lib/hooks/use-permissions';
import { useAuthStore } from '@/stores/auth-store';

/** The Engagement / Client picker options and the ids each list knows
 *  (undefined until loaded, so ``pruneFilters`` leaves them alone).
 *  Proposed engagements are included for whoever may see them, so a link
 *  filtered to one keeps its filter; the list waits for the permissions to
 *  know which. */
export function useScopeReference() {
    const user = useAuthStore((s) => s.user);
    const perms = useGlobalPermissionsQuery();
    const permsKnown = !!user?.holds_every_global_permission || perms.data !== undefined || perms.isError;
    const canSeeProposed = !!user?.holds_every_global_permission || !!perms.data?.includes('view_all_engagements');
    const { data: engagements } = useEngagements({ includeProposed: canSeeProposed, enabled: permsKnown });
    const { data: clients } = useClients();
    return useMemo(() => {
        const clientName = new Map((clients ?? []).map((c) => [c.id, c.name]));
        const engagementOptions: MultiSelectOption[] = (engagements ?? [])
            .map((e) => ({ value: e.id, label: e.name, sublabel: (e.client_id && clientName.get(e.client_id)) || e.client_name || undefined }))
            .sort((a, b) => a.label.localeCompare(b.label));
        const clientOptions: MultiSelectOption[] = (clients ?? [])
            .map((c) => ({ value: c.id, label: c.name }))
            .sort((a, b) => a.label.localeCompare(b.label));
        return {
            engagementOptions,
            clientOptions,
            engagementIds: engagements ? engagements.map((e) => e.id) : undefined,
            clientIds: clients ? clients.map((c) => c.id) : undefined,
        };
    }, [engagements, clients]);
}

/** ``useScopeReference`` without the engagements (the engagements list,
 *  which has no Engagement picker, needn't load them all). */
export function useClientScopeReference(): ReturnType<typeof useScopeReference> {
    const { data: clients } = useClients();
    return useMemo(() => ({
        engagementOptions: [],
        clientOptions: (clients ?? [])
            .map((c) => ({ value: c.id, label: c.name }))
            .sort((a, b) => a.label.localeCompare(b.label)),
        engagementIds: undefined,
        clientIds: clients ? clients.map((c) => c.id) : undefined,
    }), [clients]);
}

/** One labelled control of the filter row. */
export function FilterField({ label, children }: { label: string; children: ReactNode }) {
    return (
        <div className="flex flex-col gap-1.5">
            <span className="text-[10px] uppercase tracking-wider text-muted-foreground font-medium">{label}</span>
            {children}
        </div>
    );
}

export function ListFilterBar({
    children, engagementIds, clientIds, includeDescendants, scope, active, onScopeChange, onClear, trailing,
}: {
    children?: ReactNode;
    /** The Engagement picker's selection; omit it for no picker. */
    engagementIds?: string[];
    clientIds: string[];
    includeDescendants: boolean;
    scope: ReturnType<typeof useScopeReference>;
    /** Any filter set (shows "Clear filters"). */
    active: boolean;
    onScopeChange: (patch: { engagement_id?: string[]; client_id?: string[]; include_descendants?: 'true' | 'false' }) => void;
    onClear: () => void;
    /** Extra controls after the scope pickers (toggles, a result count). */
    trailing?: ReactNode;
}) {
    return (
        <div className="flex flex-wrap items-end gap-3">
            {children}
            {engagementIds && (
                <FilterField label="Engagement">
                    <MultiSelectFilter
                        label="All engagements" icon={Briefcase} countNoun="engagement"
                        options={scope.engagementOptions} selected={engagementIds}
                        onChange={(ids) => onScopeChange({ engagement_id: ids })}
                        searchPlaceholder="Search engagements…" contentClassName="w-72"
                    />
                </FilterField>
            )}
            <FilterField label="Client">
                <MultiSelectFilter
                    label="All clients" icon={Building2} countNoun="client"
                    options={scope.clientOptions} selected={clientIds}
                    onChange={(ids) => onScopeChange({ client_id: ids })}
                    searchPlaceholder="Search clients…" contentClassName="w-64"
                />
            </FilterField>
            {clientIds.length > 0 && (
                <label className="flex h-8 items-center gap-2 text-xs text-muted-foreground">
                    <Switch
                        checked={includeDescendants}
                        onCheckedChange={(on) => onScopeChange({ include_descendants: on ? 'true' : 'false' })}
                        aria-label="Include sub-clients"
                    />
                    Include sub-clients
                </label>
            )}
            {trailing}
            {active && (
                <Button variant="ghost" size="sm" onClick={onClear}
                    className="h-8 text-xs text-muted-foreground hover:text-foreground hover:bg-accent">
                    <FilterX className="h-3.5 w-3.5 mr-1.5" />
                    Clear filters
                </Button>
            )}
        </div>
    );
}
