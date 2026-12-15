'use client';

/**
 * infra-usage.tsx — pieces the Servers and Domains tabs share for
 * "who is using what", lifecycle and cost.
 *
 *  - `UsageBadge`: the current engagement and client, "Assigned (restricted)"
 *    for an engagement you can't view, or "Idle N days".
 *  - `CostBadge` / `formatMoney` / `costLabel`: a cost in the org currency.
 *  - `CostFields`: amount + period inputs for the create / edit forms.
 *  - `SortSelect` / `ViewToggle` and their URL helpers (`sortParams`).
 *  - `SelectAllCheckbox`: the bulk-selection header checkbox.
 */

import { Briefcase, Clock, LayoutGrid, Lock, Rows3 } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { cn, parseDateOnly, pluralize } from '@/lib/utils';
import { formatDate } from '@/lib/dates';
import type { CostPeriod, InfraUsage } from '@/lib/hooks/use-infra';

// ── Money ───────────────────────────────────────────────────────

export function formatMoney(amount: number, currency = 'USD'): string {
    try {
        return new Intl.NumberFormat(undefined, { style: 'currency', currency, maximumFractionDigits: 2 }).format(amount);
    } catch {
        return `${amount.toFixed(2)} ${currency}`;
    }
}

const PERIOD_SUFFIX: Record<CostPeriod, string> = { MONTHLY: '/mo', YEARLY: '/yr', ONE_TIME: ' one-time' };

export const COST_PERIOD_OPTIONS: { value: CostPeriod; label: string }[] = [
    { value: 'MONTHLY', label: 'Monthly' },
    { value: 'YEARLY', label: 'Yearly' },
    { value: 'ONE_TIME', label: 'One-time' },
];

/** "$12.00/yr" — or null when there's no cost. */
export function costLabel(item: { cost_amount?: number | null; cost_period?: CostPeriod | null }, currency?: string): string | null {
    if (item.cost_amount == null) return null;
    return formatMoney(item.cost_amount, currency) + PERIOD_SUFFIX[item.cost_period ?? 'MONTHLY'];
}

export function CostBadge({ item, currency }: {
    item: { cost_amount?: number | null; cost_period?: CostPeriod | null; monthly_cost?: number | null };
    currency?: string;
}) {
    const label = costLabel(item, currency);
    if (!label) return null;
    const monthly = item.cost_period === 'YEARLY' && item.monthly_cost != null
        ? ` (${formatMoney(item.monthly_cost, currency)}/mo)` : '';
    return <span className="text-slate-400 tabular-nums" title={`Cost: ${label}${monthly}`}>{label}</span>;
}

/** Cost amount + period inputs (strings: the form's own state). */
export function CostFields({ amount, period, onAmount, onPeriod, currency, fieldClass }: {
    amount: string;
    period: CostPeriod;
    onAmount: (v: string) => void;
    onPeriod: (v: CostPeriod) => void;
    currency?: string;
    fieldClass?: string;
}) {
    return (
        <div className="grid grid-cols-2 gap-3">
            <div className="space-y-2">
                <Label className="text-slate-300 text-sm">Cost{currency ? ` (${currency})` : ''}</Label>
                <Input type="number" min="0" step="0.01" inputMode="decimal" value={amount}
                    onChange={e => onAmount(e.target.value)} className={fieldClass} placeholder="0.00" />
            </div>
            <div className="space-y-2">
                <Label className="text-slate-300 text-sm">Billed</Label>
                <Select value={period} onValueChange={v => onPeriod(v as CostPeriod)}>
                    <SelectTrigger className={fieldClass}><SelectValue /></SelectTrigger>
                    <SelectContent>
                        {COST_PERIOD_OPTIONS.map(o => <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>)}
                    </SelectContent>
                </Select>
            </div>
        </div>
    );
}

/** The form's amount string as the API value: null when blank. */
export function costAmountValue(amount: string): number | null {
    const v = amount.trim();
    if (!v) return null;
    const n = Number(v);
    return Number.isFinite(n) ? Math.round(n * 100) / 100 : null;
}

// ── Usage ───────────────────────────────────────────────────────

/** Who's using it now, or for how long it has been idle. */
export function UsageBadge({ usage, compact = false }: { usage?: InfraUsage | null; compact?: boolean }) {
    if (!usage) return null;
    if (usage.in_use) {
        const [first, ...rest] = usage.engagements;
        const more = rest.length + usage.restricted_count;
        if (!first) {
            return (
                <span className="inline-flex items-center gap-1 text-slate-400" title="In use by an engagement you can't view">
                    <Lock className="h-3 w-3 shrink-0" /> Assigned (restricted)
                </span>
            );
        }
        const label = [first.client_name, first.engagement_name].filter(Boolean).join(' · ');
        const ends = first.ended_on ? ` until ${formatDate(parseDateOnly(first.ended_on))}` : '';
        return (
            <span className={cn('inline-flex items-center gap-1 text-blue-400 min-w-0', compact && 'max-w-[18rem]')}
                title={`${label}${first.purpose ? ` (${first.purpose})` : ''}${ends}${more ? `, and ${more} more` : ''}`}>
                <Briefcase className="h-3 w-3 shrink-0" />
                <span className="truncate">{label || 'Assigned'}</span>
                {more > 0 && <span className="shrink-0 text-slate-500">+{more}</span>}
            </span>
        );
    }
    if (usage.idle_days == null) return null;
    const days = usage.idle_days;
    return (
        <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none flex items-center gap-1 w-fit',
            days >= 30 ? 'bg-amber-500/10 text-amber-400' : 'bg-slate-500/10 text-slate-400')}
            title={usage.idle_since ? `Not assigned since ${formatDate(parseDateOnly(usage.idle_since))}` : undefined}>
            <Clock className="h-2.5 w-2.5" />
            {days === 0 ? 'Idle since today' : `Idle ${days} ${pluralize(days, 'day')}`}
        </Badge>
    );
}

// ── Sort and view ───────────────────────────────────────────────

export const SORT_OPTIONS: { value: string; label: string }[] = [
    { value: 'newest', label: 'Newest first' },
    { value: 'name:asc', label: 'Name' },
    { value: 'expires_on:asc', label: 'Expiry (soonest)' },
    { value: 'monthly_cost:desc', label: 'Monthly cost (highest)' },
    { value: 'status:asc', label: 'Status' },
];

/** The URL's `sort` value as list query params ("newest" / blank: the API default). */
export function sortParams(sort: string): { sort_by?: string; sort_order?: 'asc' | 'desc' } {
    const [by, order] = sort.split(':');
    if (!by || by === 'newest' || !SORT_OPTIONS.some(o => o.value === sort)) return {};
    return { sort_by: by, sort_order: order === 'desc' ? 'desc' : 'asc' };
}

export function SortSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
    return (
        <Select value={value || 'newest'} onValueChange={v => onChange(v === 'newest' ? '' : v)}>
            <SelectTrigger className="w-48 bg-slate-900/50 border-slate-800 text-white" aria-label="Sort">
                <SelectValue />
            </SelectTrigger>
            <SelectContent>
                {SORT_OPTIONS.map(o => <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>)}
            </SelectContent>
        </Select>
    );
}

export const USAGE_OPTIONS = [
    { value: 'ALL', label: 'Any usage' },
    { value: 'in_use', label: 'In use' },
    { value: 'idle', label: 'Idle' },
];

export function UsageSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
    return (
        <Select value={value || 'ALL'} onValueChange={v => onChange(v === 'ALL' ? '' : v)}>
            <SelectTrigger className="w-36 bg-slate-900/50 border-slate-800 text-white" aria-label="Usage">
                <SelectValue />
            </SelectTrigger>
            <SelectContent>
                {USAGE_OPTIONS.map(o => <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>)}
            </SelectContent>
        </Select>
    );
}

export function ViewToggle({ value, onChange }: { value: string; onChange: (v: 'cards' | 'table') => void }) {
    const btn = (v: 'cards' | 'table', Icon: typeof LayoutGrid, label: string) => (
        <button type="button" aria-label={label} title={label} aria-pressed={value === v}
            onClick={() => onChange(v)}
            className={cn('p-1.5 rounded transition-colors',
                value === v ? 'bg-slate-800 text-white' : 'text-slate-500 hover:text-slate-300')}>
            <Icon className="h-4 w-4" />
        </button>
    );
    return (
        <div className="flex items-center rounded-md border border-slate-800 bg-slate-900/50 p-0.5">
            {btn('cards', LayoutGrid, 'Card view')}
            {btn('table', Rows3, 'Table view')}
        </div>
    );
}

/** Header checkbox for the rows on this page. */
export function SelectAllCheckbox({ ids, selected, onChange }: {
    ids: string[];
    selected: Set<string>;
    onChange: (next: Set<string>) => void;
}) {
    const picked = ids.filter(id => selected.has(id)).length;
    const all = ids.length > 0 && picked === ids.length;
    return (
        <Checkbox aria-label="Select all on this page"
            checked={all ? true : picked > 0 ? 'indeterminate' : false}
            onCheckedChange={() => {
                const next = new Set(selected);
                if (all) ids.forEach(id => next.delete(id));
                else ids.forEach(id => next.add(id));
                onChange(next);
            }} />
    );
}
