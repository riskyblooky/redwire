'use client';

/**
 * infra-summary-strip.tsx — the Infrastructure page's summary strip: in use,
 * idle servers, expiring within 30 days, burned, monthly spend and the part
 * of it on idle items. Each count is a filter: clicking it opens the tab
 * with that filter (GET /infra/summary; totals only, no engagement named).
 */

import { Briefcase, Clock, Flame, Moon, Wallet } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { useInfraSummary } from '@/lib/hooks/use-infra';
import { cn } from '@/lib/utils';
import { formatMoney } from './infra-usage';

/** What a strip number filters the page to. */
export interface StripFilter {
    tab: 'servers' | 'domains';
    usage?: 'in_use' | 'idle';
    expiring?: boolean;
    burned?: boolean;
}

function Num({ value, label, onClick, active }: { value: number; label: string; onClick: () => void; active: boolean }) {
    return (
        <button type="button" onClick={onClick} title={`Show ${label}`}
            className={cn('rounded px-1 -mx-1 text-left transition-colors hover:bg-slate-800',
                active && 'bg-slate-800 ring-1 ring-primary/40')}>
            <span className="text-lg font-bold text-white tabular-nums">{value}</span>
            <span className="ml-1 text-[11px] text-slate-500">{label}</span>
        </button>
    );
}

function Tile({ icon: Icon, tone, title, children }: { icon: LucideIcon; tone: string; title: string; children: React.ReactNode }) {
    return (
        <div className="rounded-lg border border-slate-800 bg-slate-900/50 px-3 py-2 min-w-0">
            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                <Icon className={cn('h-3 w-3', tone)} /> {title}
            </div>
            <div className="mt-0.5 flex items-baseline gap-3 flex-wrap">{children}</div>
        </div>
    );
}

const TILES: { icon: LucideIcon; tone: string; title: string }[] = [
    { icon: Briefcase, tone: 'text-blue-400', title: 'In use' },
    { icon: Moon, tone: 'text-amber-400', title: 'Idle' },
    { icon: Clock, tone: 'text-amber-400', title: 'Expiring ≤ 30 days' },
    { icon: Flame, tone: 'text-red-400', title: 'Burned' },
    { icon: Wallet, tone: 'text-emerald-400', title: 'Monthly spend' },
    { icon: Wallet, tone: 'text-amber-400', title: 'Spend on idle' },
];

function StripSkeleton() {
    return (
        <div className="grid gap-2 grid-cols-2 md:grid-cols-3 xl:grid-cols-6" aria-busy="true">
            {TILES.map(t => (
                <Tile key={t.title} {...t}>
                    {/* text-lg line height (28px) */}
                    <span className="my-1 h-5 w-20 animate-pulse rounded bg-slate-800" />
                </Tile>
            ))}
        </div>
    );
}

export function InfraSummaryStrip({ current, onFilter }: {
    /** The filter the page shows now (to highlight its number). */
    current: StripFilter;
    onFilter: (f: StripFilter) => void;
}) {
    const { data, isError } = useInfraSummary();
    if (isError) return null;
    // Loading: the same tiles at full height, so the page below doesn't move.
    if (!data) return <StripSkeleton />;
    const is = (f: StripFilter) => current.tab === f.tab && !!current.usage === !!f.usage && current.usage === f.usage
        && !!current.expiring === !!f.expiring && !!current.burned === !!f.burned;
    const num = (f: StripFilter, value: number, label: string) => (
        <Num value={value} label={label} active={is(f)} onClick={() => onFilter(is(f) ? { tab: f.tab } : f)} />
    );
    const { servers, domains, currency } = data;

    return (
        <div className="grid gap-2 grid-cols-2 md:grid-cols-3 xl:grid-cols-6">
            <Tile icon={Briefcase} tone="text-blue-400" title="In use">
                {num({ tab: 'servers', usage: 'in_use' }, servers.in_use, 'servers')}
                {num({ tab: 'domains', usage: 'in_use' }, domains.in_use, 'domains')}
            </Tile>
            <Tile icon={Moon} tone="text-amber-400" title="Idle">
                {num({ tab: 'servers', usage: 'idle' }, servers.idle, 'servers')}
                {num({ tab: 'domains', usage: 'idle' }, domains.idle, 'domains')}
            </Tile>
            <Tile icon={Clock} tone="text-amber-400" title="Expiring ≤ 30 days">
                {num({ tab: 'domains', expiring: true }, domains.expiring_30, 'domains')}
                {num({ tab: 'servers', expiring: true }, servers.expiring_30, 'servers')}
            </Tile>
            <Tile icon={Flame} tone="text-red-400" title="Burned">
                {num({ tab: 'servers', burned: true }, servers.burned, 'servers')}
                {num({ tab: 'domains', burned: true }, domains.burned, 'domains')}
            </Tile>
            <Tile icon={Wallet} tone="text-emerald-400" title="Monthly spend">
                <span className="text-lg font-bold text-white tabular-nums"
                    title="Live servers and domains: monthly costs, yearly / 12; one-time costs left out">
                    {formatMoney(data.monthly_spend, currency)}
                </span>
            </Tile>
            <Tile icon={Wallet} tone="text-amber-400" title="Spend on idle">
                <button type="button" onClick={() => onFilter(is({ tab: 'servers', usage: 'idle' }) ? { tab: 'servers' } : { tab: 'servers', usage: 'idle' })}
                    className="rounded px-1 -mx-1 text-lg font-bold text-white tabular-nums hover:bg-slate-800"
                    title="The monthly spend on servers and domains not in use (show idle servers)">
                    {formatMoney(data.idle_monthly_spend, currency)}
                </button>
            </Tile>
        </div>
    );
}
