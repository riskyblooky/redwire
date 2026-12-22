/**
 * remediation-queue-table.tsx — the Remediation page before an engagement is
 * picked: every engagement the user can view that has findings, with its
 * remediation %, open criticals / highs, pending cleanup and the age of its
 * oldest open finding (GET /remediation/queue). Sortable and searchable;
 * clicking a row selects that engagement (the per-engagement view).
 */
'use client';

import { useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowDown, ArrowUp, ArrowUpRight, ChevronsUpDown, ClipboardCheck, Search } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/empty-state';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { QueryError } from '@/components/ui/query-error';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useRemediationQueue, type RemediationQueueRow } from '@/lib/hooks/use-remediation-queue';
import { ENGAGEMENT_STATUSES, ENGAGEMENT_STATUS_BADGE, ENGAGEMENT_STATUS_BADGE_FALLBACK, ENGAGEMENT_STATUS_LABELS } from '@/lib/engagement-status';
import { SEVERITY_BADGE } from '@/lib/severity';
import { activate } from '@/lib/a11y';
import { cn, pluralize } from '@/lib/utils';

type SortKey = 'engagement' | 'client' | 'status' | 'remediation' | 'critical' | 'high' | 'cleanup' | 'age';

const STATUS_ORDER: Record<string, number> = Object.fromEntries(ENGAGEMENT_STATUSES.map((s, i) => [s.value, i]));

/** The sort value of a column; null sorts last whichever the direction. */
function sortValue(r: RemediationQueueRow, key: SortKey): string | number | null {
    switch (key) {
        case 'engagement': return r.engagement_name.toLowerCase();
        case 'client': return r.client_name?.toLowerCase() ?? null;
        case 'status': return STATUS_ORDER[r.status] ?? 99;
        case 'remediation': return r.remediation_pct;
        case 'critical': return r.open_critical;
        case 'high': return r.open_high;
        case 'cleanup': return r.pending_cleanup;
        case 'age': return r.oldest_open_days;
    }
}

const COLUMNS: { key: SortKey; label: string; className?: string; firstDir: 'asc' | 'desc' }[] = [
    { key: 'engagement', label: 'Engagement', firstDir: 'asc' },
    { key: 'client', label: 'Client', firstDir: 'asc' },
    { key: 'status', label: 'Status', firstDir: 'asc' },
    { key: 'remediation', label: 'Remediation', className: 'w-44', firstDir: 'asc' },
    { key: 'critical', label: 'Open Critical', className: 'text-right', firstDir: 'desc' },
    { key: 'high', label: 'Open High', className: 'text-right', firstDir: 'desc' },
    { key: 'cleanup', label: 'Pending Cleanup', className: 'text-right', firstDir: 'desc' },
    { key: 'age', label: 'Oldest Open', className: 'text-right', firstDir: 'desc' },
];

function CountCell({ value, severity }: { value: number; severity: 'CRITICAL' | 'HIGH' }) {
    if (!value) return <span className="text-muted-foreground">0</span>;
    return (
        <Badge variant="outline" className={cn('font-bold tabular-nums', SEVERITY_BADGE[severity])}>
            {value}
        </Badge>
    );
}

export function RemediationQueueTable({ onSelect }: { onSelect: (engagementId: string) => void }) {
    const query = useRemediationQueue();
    const [search, setSearch] = useState('');
    const [sort, setSort] = useState<SortKey>('critical');
    const [dir, setDir] = useState<'asc' | 'desc'>('desc');

    const rows = useMemo(() => {
        const q = search.trim().toLowerCase();
        const filtered = (query.data?.items ?? []).filter(r => !q
            || r.engagement_name.toLowerCase().includes(q)
            || (r.client_name ?? '').toLowerCase().includes(q)
            || (ENGAGEMENT_STATUS_LABELS[r.status] ?? r.status).toLowerCase().includes(q));
        return [...filtered].sort((a, b) => {
            const va = sortValue(a, sort);
            const vb = sortValue(b, sort);
            if (va === null || vb === null) {
                if (va === vb) return a.engagement_name.localeCompare(b.engagement_name);
                return va === null ? 1 : -1;
            }
            const cmp = typeof va === 'string' ? va.localeCompare(String(vb)) : va - (vb as number);
            if (cmp === 0) return a.engagement_name.localeCompare(b.engagement_name);
            return dir === 'asc' ? cmp : -cmp;
        });
    }, [query.data, search, sort, dir]);

    const toggleSort = (key: SortKey) => {
        if (key === sort) setDir(d => (d === 'asc' ? 'desc' : 'asc'));
        else {
            setSort(key);
            setDir(COLUMNS.find(c => c.key === key)?.firstDir ?? 'asc');
        }
    };

    if (query.isLoading) {
        return (
            <div className="flex items-center justify-center py-20">
                <Spinner size="xl" className="text-primary" />
            </div>
        );
    }
    if (query.isError) {
        return <QueryError title="Couldn't load the remediation queue" error={query.error} onRetry={() => { void query.refetch(); }} />;
    }

    const total = query.data?.items.length ?? 0;

    return (
        <Card className="border-border bg-card/50">
            <CardContent className="p-4 space-y-4">
                <div className="flex flex-wrap items-center gap-3">
                    <div className="relative flex-1 min-w-[200px] max-w-sm">
                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" aria-hidden />
                        <Input
                            value={search}
                            onChange={e => setSearch(e.target.value)}
                            placeholder="Search engagements, clients…"
                            aria-label="Search engagements"
                            className="pl-10 h-10"
                        />
                    </div>
                    <p className="text-xs text-muted-foreground">
                        {rows.length === total ? `${total} ${pluralize(total, 'engagement')}` : `${rows.length} of ${total}`}
                        {' '}· pick one to manage its findings and cleanup
                    </p>
                </div>

                {total === 0 ? (
                    <EmptyState icon={ClipboardCheck} title="No engagements with findings"
                        description="Engagements you can view appear here once they have findings." />
                ) : rows.length === 0 ? (
                    <EmptyState icon={Search} title="No engagement matches your search" />
                ) : (
                    <div className="overflow-x-auto">
                        <Table>
                            <TableHeader>
                                <TableRow className="border-border hover:bg-transparent">
                                    {COLUMNS.map(col => {
                                        const active = sort === col.key;
                                        const SortIcon = active ? (dir === 'asc' ? ArrowUp : ArrowDown) : ChevronsUpDown;
                                        return (
                                            <TableHead key={col.key} className={cn('text-muted-foreground whitespace-nowrap', col.className)}
                                                aria-sort={active ? (dir === 'asc' ? 'ascending' : 'descending') : undefined}>
                                                <button type="button" onClick={() => toggleSort(col.key)}
                                                    className={cn('inline-flex items-center gap-1 hover:text-foreground transition-colors', active && 'text-foreground')}>
                                                    {col.label}
                                                    <SortIcon className={cn('h-3.5 w-3.5', !active && 'opacity-40')} aria-hidden />
                                                </button>
                                            </TableHead>
                                        );
                                    })}
                                </TableRow>
                            </TableHeader>
                            <TableBody>
                                {rows.map(r => (
                                    <TableRow key={r.engagement_id} {...activate(() => onSelect(r.engagement_id))}
                                        aria-label={`Open remediation for ${r.engagement_name}`}
                                        className="group border-border cursor-pointer hover:bg-accent/40">
                                        <TableCell className="font-medium max-w-[260px]">
                                            {/* The name (like the rest of the row) opens this engagement's
                                                remediation view; the small arrow goes to the engagement itself. */}
                                            <div className="flex items-center gap-1.5 min-w-0">
                                                <span className="text-foreground group-hover:text-primary truncate">
                                                    {r.engagement_name}
                                                </span>
                                                <Link href={`/engagements/${r.engagement_id}`} onClick={e => e.stopPropagation()}
                                                    onKeyDown={e => e.stopPropagation()}
                                                    title="Open the engagement" aria-label={`Open the engagement ${r.engagement_name}`}
                                                    className="shrink-0 rounded p-0.5 text-muted-foreground hover:text-primary hover:bg-accent">
                                                    <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                                                </Link>
                                            </div>
                                        </TableCell>
                                        <TableCell className="text-muted-foreground max-w-[180px] truncate">{r.client_name || '—'}</TableCell>
                                        <TableCell>
                                            <Badge variant="outline" className={cn(
                                                'text-[9px] px-1.5 h-4 border-none uppercase font-bold whitespace-nowrap',
                                                ENGAGEMENT_STATUS_BADGE[r.status] || ENGAGEMENT_STATUS_BADGE_FALLBACK,
                                            )}>
                                                {ENGAGEMENT_STATUS_LABELS[r.status] ?? r.status}
                                            </Badge>
                                        </TableCell>
                                        <TableCell>
                                            {r.remediation_pct === null ? (
                                                <span className="text-muted-foreground">—</span>
                                            ) : (
                                                <div className="flex items-center gap-2" title={`${r.fixed_findings} of ${r.counted_findings} findings closed as fixed`}>
                                                    <Progress value={r.remediation_pct} className="h-1.5 flex-1 bg-secondary" />
                                                    <span className="text-xs tabular-nums text-foreground w-11 text-right">{r.remediation_pct}%</span>
                                                </div>
                                            )}
                                        </TableCell>
                                        <TableCell className="text-right"><CountCell value={r.open_critical} severity="CRITICAL" /></TableCell>
                                        <TableCell className="text-right"><CountCell value={r.open_high} severity="HIGH" /></TableCell>
                                        <TableCell className="text-right tabular-nums">
                                            {r.pending_cleanup === null ? (
                                                <span className="text-muted-foreground" title="You can't view cleanup items on this engagement">—</span>
                                            ) : (
                                                <span className={r.pending_cleanup ? 'text-foreground font-semibold' : 'text-muted-foreground'}>{r.pending_cleanup}</span>
                                            )}
                                        </TableCell>
                                        <TableCell className="text-right tabular-nums whitespace-nowrap">
                                            {r.oldest_open_days === null ? (
                                                <span className="text-muted-foreground">—</span>
                                            ) : (
                                                <span className="text-foreground">{r.oldest_open_days} d</span>
                                            )}
                                        </TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </div>
                )}
            </CardContent>
        </Card>
    );
}
