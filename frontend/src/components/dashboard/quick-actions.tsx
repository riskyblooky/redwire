'use client';

/**
 * The dashboard header's quick actions (lib/quick-actions): the user's own
 * pick of up to three create flows, each shown only with its create
 * permission, and the small popover that changes the pick (saved in
 * ui_preferences.dashboard_quick_actions).
 */
import { useState, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { Check, SlidersHorizontal, Zap } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
    Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList,
} from '@/components/ui/command';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Spinner } from '@/components/ui/spinner';
import { cn } from '@/lib/utils';
import { useEngagementsWithPermission, useHasPermissionSomewhere } from '@/lib/hooks/use-engagements';
import { useGlobalPermission, usePermission } from '@/lib/hooks/use-permissions';
import { useUiPreferences, useUpdateUiPreferences } from '@/lib/hooks/use-ui-preferences';
import {
    DEFAULT_QUICK_ACTIONS, MAX_QUICK_ACTIONS, QUICK_ACTIONS, QUICK_ACTION_IDS,
    normalizeQuickActions, quickActionHref, toggleQuickAction,
    type QuickActionDef, type QuickActionId,
} from '@/lib/quick-actions';
import { QueryError } from '@/components/ui/query-error';

/* ── Permission gates ─────────────────────────────────────────────── */

function GlobalGate({ permission, children }: { permission: string; children: (allowed: boolean) => ReactNode }) {
    return <>{children(useGlobalPermission(permission))}</>;
}

function SomewhereGate({ permission, children }: { permission: string; children: (allowed: boolean) => ReactNode }) {
    return <>{children(useHasPermissionSomewhere(permission))}</>;
}

/** Renders ``children(allowed)``: a global permission for global actions,
 *  else the create permission on at least one engagement. */
function Allowed({ def, children }: { def: QuickActionDef; children: (allowed: boolean) => ReactNode }) {
    return def.kind === 'global'
        ? <GlobalGate permission={def.permission}>{children}</GlobalGate>
        : <SomewhereGate permission={def.permission}>{children}</SomewhereGate>;
}

/* ── Engagement picker (tab actions with no usable scope) ─────────── */

function EngagementPickDialog({ def, open, onOpenChange, onPick }: {
    def: QuickActionDef; open: boolean; onOpenChange: (open: boolean) => void; onPick: (engagementId: string) => void;
}) {
    const { data: engagements, isLoading, isError, error, refetch } = useEngagementsWithPermission(def.permission, open);
    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-w-md p-0 overflow-hidden">
                <DialogHeader className="px-4 pt-4">
                    <DialogTitle>New {def.label.toLowerCase()}: which engagement?</DialogTitle>
                    <DialogDescription>Engagements where you can add one.</DialogDescription>
                </DialogHeader>
                <Command className="bg-transparent">
                    <CommandInput placeholder="Search engagements…" />
                    <CommandList className="max-h-72">
                        {isError ? (
                            <QueryError compact title="Couldn't load your engagements" error={error} onRetry={() => { void refetch(); }} />
                        ) : isLoading ? (
                            <div className="flex justify-center py-6"><Spinner size="sm" /></div>
                        ) : (
                            <>
                                <CommandEmpty>No engagement found.</CommandEmpty>
                                <CommandGroup>
                                    {(engagements ?? []).map((e) => (
                                        <CommandItem key={e.id} value={`${e.name} ${e.client_name ?? ''} ${e.id}`} onSelect={() => onPick(e.id)}>
                                            <span className="truncate">{e.name}</span>
                                            {e.client_name && <span className="ml-auto truncate pl-3 text-xs text-muted-foreground">{e.client_name}</span>}
                                        </CommandItem>
                                    ))}
                                </CommandGroup>
                            </>
                        )}
                    </CommandList>
                </Command>
            </DialogContent>
        </Dialog>
    );
}

/* ── One action ──────────────────────────────────────────────────── */

function QuickActionButton({ def, scopeEngagementId }: { def: QuickActionDef; scopeEngagementId: string | null }) {
    const router = useRouter();
    // The dashboard's scoped engagement is used only where the user may
    // create this there; otherwise the create page (or the picker) asks.
    const canInScope = usePermission(scopeEngagementId ?? undefined, def.permission);
    const engagementId = def.kind !== 'global' && scopeEngagementId && canInScope ? scopeEngagementId : null;
    const [picking, setPicking] = useState(false);

    const go = () => {
        const href = quickActionHref(def, engagementId);
        if (href) router.push(href);
        else setPicking(true);
    };
    const Icon = def.icon;

    return (
        <>
            <button
                type="button"
                onClick={go}
                className="group flex items-center gap-2.5 rounded-lg border border-slate-800/80 bg-slate-900/30 px-4 py-2.5 ring-1 ring-transparent transition-all duration-200 hover:border-slate-700 hover:bg-accent"
            >
                <Icon className={cn('h-4 w-4 transition-colors', def.tone)} />
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-300 transition-colors group-hover:text-white">{def.label}</span>
            </button>
            {def.kind === 'tab' && (
                <EngagementPickDialog
                    def={def} open={picking} onOpenChange={setPicking}
                    onPick={(id) => { setPicking(false); const href = quickActionHref(def, id); if (href) router.push(href); }}
                />
            )}
        </>
    );
}

/* ── Customise popover ───────────────────────────────────────────── */

function QuickActionOption({ def, chosen, full, allowed, onToggle }: {
    def: QuickActionDef; chosen: boolean; full: boolean; allowed: boolean; onToggle: () => void;
}) {
    const Icon = def.icon;
    const disabled = !chosen && (full || !allowed);
    return (
        <button
            type="button"
            role="menuitemcheckbox"
            aria-checked={chosen}
            disabled={disabled}
            onClick={onToggle}
            className={cn(
                'flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-sm transition-colors',
                disabled ? 'cursor-not-allowed opacity-50' : 'hover:bg-accent',
            )}
        >
            <span className={cn(
                'flex h-4 w-4 shrink-0 items-center justify-center rounded border',
                chosen ? 'border-primary bg-primary text-primary-foreground' : 'border-slate-600',
            )}>
                {chosen && <Check className="h-3 w-3" />}
            </span>
            <Icon className={cn('h-4 w-4 shrink-0', def.tone)} />
            <span className="text-foreground">{def.label}</span>
            {!allowed && <span className="ml-auto text-[10px] text-muted-foreground">no permission</span>}
        </button>
    );
}

function CustomiseQuickActions({ chosen, onChange }: { chosen: QuickActionId[]; onChange: (next: QuickActionId[]) => void }) {
    const full = chosen.length >= MAX_QUICK_ACTIONS;
    const isDefault = chosen.length === DEFAULT_QUICK_ACTIONS.length && chosen.every((id, i) => id === DEFAULT_QUICK_ACTIONS[i]);
    return (
        <Popover>
            <PopoverTrigger asChild>
                <Button size="icon" variant="ghost" className="h-8 w-8 text-slate-500 hover:text-white" aria-label="Choose quick actions" title="Choose quick actions">
                    <SlidersHorizontal className="h-4 w-4" />
                </Button>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-64 p-2">
                <div className="px-2 pb-2 pt-1">
                    <p className="text-sm font-medium text-foreground">Quick actions</p>
                    <p className="text-xs text-muted-foreground">Pick up to {MAX_QUICK_ACTIONS}, shown in the order you pick them.</p>
                </div>
                <div role="menu" aria-label="Quick actions" className="space-y-0.5">
                    {QUICK_ACTION_IDS.map((id) => {
                        const def = QUICK_ACTIONS[id];
                        const isChosen = chosen.includes(id);
                        return (
                            <Allowed key={id} def={def}>
                                {(allowed) => (allowed || isChosen) ? (
                                    <QuickActionOption
                                        def={def} chosen={isChosen} full={full} allowed={allowed}
                                        onToggle={() => onChange(toggleQuickAction(chosen, id))}
                                    />
                                ) : null}
                            </Allowed>
                        );
                    })}
                </div>
                <div className="mt-2 flex items-center justify-between border-t border-border px-2 pt-2 text-xs text-muted-foreground">
                    <span className="tabular-nums">{chosen.length} of {MAX_QUICK_ACTIONS}</span>
                    <button
                        type="button"
                        disabled={isDefault}
                        onClick={() => onChange([...DEFAULT_QUICK_ACTIONS])}
                        className="hover:text-foreground disabled:opacity-50 disabled:hover:text-muted-foreground"
                    >
                        Reset to default
                    </button>
                </div>
            </PopoverContent>
        </Popover>
    );
}

/* ── Header block ─────────────────────────────────────────────────── */

export function DashboardQuickActions({ scopeEngagementId }: { scopeEngagementId: string | null }) {
    const { data: prefs } = useUiPreferences();
    const update = useUpdateUiPreferences();
    const chosen = normalizeQuickActions(prefs?.dashboard_quick_actions);

    return (
        <>
            <span className="text-[10px] font-bold text-slate-600 uppercase tracking-widest mr-1 hidden lg:block">
                <Zap className="h-3 w-3 inline -mt-0.5 mr-0.5" />Quick Actions
            </span>
            {chosen.map((id) => {
                const def = QUICK_ACTIONS[id];
                return (
                    <Allowed key={id} def={def}>
                        {(allowed) => allowed ? <QuickActionButton def={def} scopeEngagementId={scopeEngagementId} /> : null}
                    </Allowed>
                );
            })}
            <CustomiseQuickActions chosen={chosen} onChange={(next) => update.mutate({ dashboard_quick_actions: next })} />
        </>
    );
}
