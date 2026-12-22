'use client';

import { useMemo, useRef, useState, type MouseEvent } from 'react';
import { ArrowUpDown, ClipboardList, Filter, Search, Sparkles, X } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { cn } from '@/lib/utils';
import { SEVERITY_BADGE } from '@/lib/severity';
import { SEVERITIES } from '@/lib/list-filters';
import { CLEANUP_STATUSES, cleanupStatusStyle } from '@/lib/cleanup-status';
import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';

/** A finding, test case or cleanup artifact as the report's item pickers read it. */
export interface ReportPickItem {
    id: string;
    title: string;
    category?: string | null;
    severity?: string;
    status?: string;
    /** Test cases: whether it was run, and its outcome. */
    is_executed?: boolean;
    is_successful?: boolean | null;
}

export type ReportItemKind = 'findings' | 'testcases' | 'cleanup';

/** The records a block lists, for its item picker (null: none). In a layout
 *  with no findings block (`countOnly`) key facts and the risk overview count
 *  the findings picked, so they get the findings picker. */
export function itemKindForBlock(blockType: string, countOnly = false): ReportItemKind | null {
    if (blockType === 'findings_summary' || blockType === 'finding_details') return 'findings';
    if (countOnly && (blockType === 'key_facts' || blockType === 'risk_overview')) return 'findings';
    if (blockType === 'test_cases') return 'testcases';
    if (blockType === 'cleanup') return 'cleanup';
    return null;
}

const META: Record<ReportItemKind, { label: string; icon: typeof Search; iconCls: string; badge: string }> = {
    findings: { label: 'Findings', icon: Search, iconCls: 'text-amber-400/70', badge: 'border-amber-500/30 text-amber-400' },
    testcases: { label: 'Test Cases', icon: ClipboardList, iconCls: 'text-emerald-400/70', badge: 'border-emerald-500/30 text-emerald-400' },
    cleanup: { label: 'Cleanup Artifacts', icon: Sparkles, iconCls: 'text-lime-400/70', badge: 'border-lime-500/30 text-lime-400' },
};

export type PickFacet = 'included' | 'severity' | 'status' | 'category' | 'run';
export type PickFilters = Partial<Record<PickFacet, string[]>>;
export type PickSort = 'default' | 'title' | 'severity' | 'status';

/** A test case's run state, for the Run filter. */
export function runState(i: ReportPickItem): 'not_run' | 'succeeded' | 'failed' | 'run' {
    if (!i.is_executed) return 'not_run';
    return i.is_successful === true ? 'succeeded' : i.is_successful === false ? 'failed' : 'run';
}

const RUN_LABEL = { not_run: 'Not run', succeeded: 'Succeeded', failed: 'Failed', run: 'Run' } as const;
const sevRank = (s?: string) => { const i = SEVERITIES.indexOf((s ?? '') as typeof SEVERITIES[number]); return i < 0 ? 99 : i; };

/** The rows a picker shows: search (title and category), each facet's
 *  values OR'd within it and AND'd across them, then sorted (ties keep the
 *  given order). `isOn` answers the Included facet. */
export function visibleItems(items: ReportPickItem[], query: string, filters: PickFilters, sort: PickSort,
    isOn: (id: string) => boolean): ReportPickItem[] {
    const q = query.trim().toLowerCase();
    const value: Record<PickFacet, (i: ReportPickItem) => string> = {
        included: i => (isOn(i.id) ? 'yes' : 'no'),
        severity: i => i.severity ?? '',
        status: i => i.status ?? '',
        category: i => i.category ?? '',
        run: runState,
    };
    const active = (Object.entries(filters) as [PickFacet, string[] | undefined][]).filter(([, v]) => v && v.length);
    const out = items.filter(i =>
        (!q || i.title.toLowerCase().includes(q) || (i.category ?? '').toLowerCase().includes(q))
        && active.every(([f, v]) => v!.includes(value[f](i))));
    if (sort === 'default') return out;
    const key: Record<Exclude<PickSort, 'default'>, (a: ReportPickItem, b: ReportPickItem) => number> = {
        title: (a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: 'base', numeric: true }),
        severity: (a, b) => sevRank(a.severity) - sevRank(b.severity),
        status: (a, b) => (a.status ?? '').localeCompare(b.status ?? ''),
    };
    return out.map((i, n) => [i, n] as const).sort(([a, n], [b, m]) => key[sort](a, b) || n - m).map(([i]) => i);
}

/** Toggle one row; with Shift, every shown row from the last clicked one to
 *  this one takes this row's new state. Returns the next selection (null = all). */
export function toggleRange(all: ReportPickItem[], shown: ReportPickItem[], selected: Set<string> | null,
    id: string, anchor: string | null, shift: boolean): Set<string> | null {
    const next = new Set(selected ?? all.map(i => i.id));
    const on = !next.has(id);
    const a = shift && anchor ? shown.findIndex(i => i.id === anchor) : -1;
    const b = shown.findIndex(i => i.id === id);
    const ids = a >= 0 && b >= 0 ? shown.slice(Math.min(a, b), Math.max(a, b) + 1).map(i => i.id) : [id];
    for (const x of ids) { if (on) next.add(x); else next.delete(x); }
    return next.size === all.length ? null : next;
}

/** Set every given row on or off. */
export function setMany(all: ReportPickItem[], selected: Set<string> | null, ids: string[], on: boolean): Set<string> | null {
    const next = new Set(selected ?? all.map(i => i.id));
    for (const x of ids) { if (on) next.add(x); else next.delete(x); }
    return next.size === all.length ? null : next;
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
    return (
        <button type="button" aria-pressed={on} onClick={onClick}
            className={cn('rounded-full border px-2 py-0.5 text-[11px] transition-colors',
                on ? 'border-primary/60 bg-primary/15 text-foreground' : 'border-border text-muted-foreground hover:text-foreground hover:bg-accent/40')}>
            {children}
        </button>
    );
}

/** Which records this report includes (not saved with the layout; null =
 *  all). Shared by every block of the kind: picking a finding here picks it
 *  for the whole report. Search, a filter popover and a sort narrow the list;
 *  Shift-click picks a range, and the bulk buttons act on the rows shown. */
export function ReportItemPicker({ kind, items, selectedIds, onChange }: {
    kind: ReportItemKind;
    items: ReportPickItem[];
    selectedIds: Set<string> | null;
    onChange: (next: Set<string> | null) => void;
}) {
    const meta = META[kind];
    const Icon = meta.icon;
    const statuses = useFindingStatuses();
    const [query, setQuery] = useState('');
    const [filters, setFilters] = useState<PickFilters>({});
    const [sort, setSort] = useState<PickSort>('default');
    const anchor = useRef<string | null>(null);

    const allSelected = selectedIds === null;
    const selectedCount = allSelected ? items.length : selectedIds.size;
    const isOn = (id: string) => allSelected || selectedIds.has(id);
    const shown = visibleItems(items, query, filters, sort, isOn);
    const narrowed = query.trim() !== '' || Object.values(filters).some(v => v && v.length);
    const filterCount = Object.values(filters).reduce((n, v) => n + (v?.length ?? 0), 0);

    const facets = useMemo(() => {
        const uniq = (vals: string[]) => [...new Set(vals.filter(Boolean))];
        const groups: { facet: PickFacet; label: string; options: { value: string; label: string }[] }[] = [
            { facet: 'included', label: 'Show', options: [{ value: 'yes', label: 'Included' }, { value: 'no', label: 'Left out' }] },
        ];
        if (kind === 'findings') {
            const sev = SEVERITIES.filter(s => items.some(i => i.severity === s));
            groups.push({ facet: 'severity', label: 'Severity', options: sev.map(s => ({ value: s, label: s.charAt(0) + s.slice(1).toLowerCase() })) });
            const st = statuses.list.map(d => d.key).filter(k => items.some(i => i.status === k));
            groups.push({ facet: 'status', label: 'Status', options: st.map(k => ({ value: k, label: statuses.label(k) })) });
        }
        if (kind === 'testcases') {
            const runs = (['not_run', 'succeeded', 'failed', 'run'] as const).filter(r => items.some(i => runState(i) === r));
            groups.push({ facet: 'run', label: 'Result', options: runs.map(r => ({ value: r, label: RUN_LABEL[r] })) });
        }
        if (kind === 'findings' || kind === 'testcases') {
            const cats = uniq(items.map(i => i.category ?? '')).sort((a, b) => a.localeCompare(b));
            groups.push({ facet: 'category', label: 'Category', options: cats.map(c => ({ value: c, label: c })) });
        }
        if (kind === 'cleanup') {
            const st = CLEANUP_STATUSES.filter(s => items.some(i => i.status === s.value));
            groups.push({ facet: 'status', label: 'Status', options: st.map(s => ({ value: s.value, label: s.label })) });
        }
        return groups.filter(g => g.options.length > 1 || g.facet === 'included');
    }, [kind, items, statuses]);

    const flip = (facet: PickFacet, value: string) => setFilters(cur => {
        const v = cur[facet] ?? [];
        return { ...cur, [facet]: v.includes(value) ? v.filter(x => x !== value) : [...v, value] };
    });

    const click = (e: MouseEvent, id: string) => {
        e.preventDefault();
        onChange(toggleRange(items, shown, selectedIds, id, anchor.current, e.shiftKey));
        anchor.current = id;
    };

    const sorts: { value: PickSort; label: string }[] = [
        { value: 'default', label: 'Default order' },
        { value: 'title', label: 'Title' },
        ...(kind === 'findings' ? [{ value: 'severity' as const, label: 'Severity' }] : []),
        ...(kind !== 'testcases' ? [{ value: 'status' as const, label: 'Status' }] : []),
    ];

    return (
        <div className="rounded-lg border border-border bg-card/50 overflow-hidden" data-testid={`item-picker-${kind}`}>
            <div className="flex items-center justify-between px-4 py-2.5 border-b border-border bg-card/80">
                <div className="flex items-center gap-2">
                    <Icon className={cn('h-4 w-4', meta.iconCls)} />
                    <span className="text-xs font-semibold text-foreground">{meta.label} to include in this report</span>
                    <Badge variant="outline" className={cn('text-[10px] h-5 px-1.5', meta.badge)}>{selectedCount}/{items.length}</Badge>
                </div>
                <Button size="sm" variant="ghost" className="h-6 px-2 text-[10px] text-muted-foreground hover:text-foreground"
                    onClick={() => onChange(allSelected ? new Set() : null)}>
                    {allSelected ? 'Deselect All' : 'Select All'}
                </Button>
            </div>
            <p className="px-4 pt-2 text-[11px] text-muted-foreground">Not saved with the layout; applies to every block that lists {meta.label.toLowerCase()}. Shift-click to pick a range.</p>
            {items.length > 0 && (
                <div className="flex items-center gap-1.5 px-4 pt-2">
                    <div className="relative flex-1">
                        <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                        <Input value={query} onChange={e => setQuery(e.target.value)} placeholder={`Search ${meta.label.toLowerCase()}…`}
                            aria-label={`Search ${meta.label.toLowerCase()}`} className="h-7 pl-7 pr-7 text-xs bg-background border-input" />
                        {query && (
                            <button type="button" aria-label="Clear search" onClick={() => setQuery('')}
                                className="absolute right-1.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground">
                                <X className="h-3.5 w-3.5" />
                            </button>
                        )}
                    </div>
                    <Popover>
                        <PopoverTrigger asChild>
                            <Button size="sm" variant="outline" aria-label="Filter"
                                className={cn('h-7 gap-1 px-2 text-xs', filterCount > 0 && 'border-primary/60 text-foreground')}>
                                <Filter className="h-3.5 w-3.5" />{filterCount > 0 ? filterCount : 'Filter'}
                            </Button>
                        </PopoverTrigger>
                        <PopoverContent align="end" className="w-72 space-y-3 p-3" data-testid="item-picker-filters">
                            {facets.map(g => (
                                <div key={g.facet} className="space-y-1.5">
                                    <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">{g.label}</p>
                                    <div className="flex flex-wrap gap-1">
                                        {g.options.map(o => (
                                            <Chip key={o.value} on={(filters[g.facet] ?? []).includes(o.value)} onClick={() => flip(g.facet, o.value)}>{o.label}</Chip>
                                        ))}
                                    </div>
                                </div>
                            ))}
                            {filterCount > 0 && (
                                <Button size="sm" variant="ghost" className="h-6 w-full text-xs text-muted-foreground" onClick={() => setFilters({})}>Clear filters</Button>
                            )}
                        </PopoverContent>
                    </Popover>
                    <Select value={sort} onValueChange={v => setSort(v as PickSort)}>
                        <SelectTrigger aria-label="Sort" className="h-7 w-auto gap-1 px-2 text-xs bg-background border-input">
                            <ArrowUpDown className="h-3.5 w-3.5 text-muted-foreground" /><SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                            {sorts.map(o => <SelectItem key={o.value} value={o.value} className="text-xs">{o.label}</SelectItem>)}
                        </SelectContent>
                    </Select>
                </div>
            )}
            {narrowed && items.length > 0 && (
                <div className="flex items-center gap-2 px-4 pt-1.5 text-[11px] text-muted-foreground" data-testid="item-picker-shown">
                    <span>{shown.length} of {items.length} shown</span>
                    {shown.length > 0 && <>
                        <span aria-hidden>·</span>
                        <button type="button" className="hover:text-foreground" onClick={() => onChange(setMany(items, selectedIds, shown.map(i => i.id), true))}>Include shown</button>
                        <span aria-hidden>·</span>
                        <button type="button" className="hover:text-foreground" onClick={() => onChange(setMany(items, selectedIds, shown.map(i => i.id), false))}>Leave out shown</button>
                    </>}
                    <button type="button" className="ml-auto hover:text-foreground" onClick={() => { setQuery(''); setFilters({}); }}>Reset</button>
                </div>
            )}
            <div className="max-h-[300px] overflow-y-auto mt-2 border-t border-border/50">
                {items.length === 0 ? (
                    <div className="p-6 text-center"><p className="text-xs text-muted-foreground">No {meta.label.toLowerCase()} found for this engagement</p></div>
                ) : shown.length === 0 ? (
                    <div className="p-6 text-center"><p className="text-xs text-muted-foreground">Nothing matches.</p></div>
                ) : (
                    <div className="divide-y divide-border/50">
                        {shown.map(item => (
                            <label key={item.id} data-pick-row={item.id} onClick={e => click(e, item.id)}
                                className="flex items-center gap-3 px-4 py-2 hover:bg-accent/40 cursor-pointer select-none transition-colors">
                                <Checkbox checked={isOn(item.id)} aria-label={item.title}
                                    onCheckedChange={() => { onChange(toggleRange(items, shown, selectedIds, item.id, null, false)); anchor.current = item.id; }}
                                    className="pointer-events-none border-slate-600 data-[state=checked]:bg-primary data-[state=checked]:border-primary" />
                                <div className="flex-1 min-w-0">
                                    <p className="text-xs font-medium text-foreground truncate">{item.title}</p>
                                    {kind === 'findings' && item.category && <p className="text-[10px] text-muted-foreground truncate">{item.category}</p>}
                                </div>
                                {kind === 'findings' && item.status && (
                                    <span className="text-[10px] text-muted-foreground shrink-0">{statuses.label(item.status)}</span>
                                )}
                                {kind === 'findings' && item.severity && (
                                    <Badge className={cn('text-[9px] h-4 px-1.5 border-none', SEVERITY_BADGE[item.severity] || SEVERITY_BADGE.INFO)}>{item.severity}</Badge>
                                )}
                                {kind === 'cleanup' && item.status && (
                                    <Badge className={cn('text-[9px] h-4 px-1.5 border', cleanupStatusStyle(item.status).badge)}>{cleanupStatusStyle(item.status).label}</Badge>
                                )}
                                {kind === 'testcases' && <span className="text-[10px] text-muted-foreground shrink-0">{RUN_LABEL[runState(item)]}{item.category ? ` · ${item.category}` : ''}</span>}
                            </label>
                        ))}
                    </div>
                )}
            </div>
        </div>
    );
}
