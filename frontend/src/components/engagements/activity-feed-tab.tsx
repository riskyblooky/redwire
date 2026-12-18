'use client';

import { QueryError } from '@/components/ui/query-error';
import { useEffect, useRef, useState } from 'react';
import { formatDistanceToNow } from 'date-fns';
import {
    Search, Filter, ArrowUp, ArrowDown, User as UserIcon,
    History, X, ArrowRight,
} from 'lucide-react';
import { useActivityFeed, type ActivityFeedChange, type ActivityFeedItem } from '@/lib/hooks/use-discussions';
import { cn, parseUTCDate, pluralize } from '@/lib/utils';
import { displayName } from '@/lib/display-name';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Switch } from '@/components/ui/switch';
import { UserAvatar } from '@/components/ui/user-avatar';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { computeLineDiff } from '@/lib/line-diff';
import { openThreadFromLog } from './logs-tab';
import { resourceTypeIcons, resourceTypeColors, actionLabel } from '@/lib/activity-style';
import { FeedItemPicker } from './feed-item-picker';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { DateRangeFilter } from '@/components/ui/date-range-filter';
import { userRefAvatar, userRefName } from '@/lib/user-ref';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { ListPagination } from '@/components/ui/list-pagination';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { resourceLink } from '@/lib/resource-link';
import { formatDateTime } from '@/lib/dates';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';

type FeedChange = ActivityFeedChange;
type FeedItem = ActivityFeedItem;

const PAGE_SIZE = 25; // ListPagination's smallest size: below it, rows 21-25 would sit under a hidden pager

// Multi-select vocabulary — the content-bearing resource types.
const ACTION_OPTIONS: { value: string; label: string }[] = [
    { value: 'created', label: 'Created' },
    { value: 'updated', label: 'Updated' },
    { value: 'deleted', label: 'Deleted' },
    { value: 'commented', label: 'Comments' },
];

const TYPE_OPTIONS: { value: string; label: string }[] = [
    { value: 'finding', label: 'Findings' },
    { value: 'testcase', label: 'Test Cases' },
    { value: 'note', label: 'Notes' },
    { value: 'comment', label: 'Discussion' },
    { value: 'asset', label: 'Assets' },
    { value: 'evidence', label: 'Evidence' },
    { value: 'cleanup_artifact', label: 'Cleanup' },
    { value: 'vault_item', label: 'Vault' },
];

// Fields rendered as compact old→new chips; everything else gets a line diff.
const SHORT_FIELDS = new Set([
    'severity', 'status', 'category', 'cvss_score', 'cvss_vector', 'title',
    'is_executed', 'is_successful', 'detection_result',
]);

const ACTION_CATEGORY_STYLE: Record<string, string> = {
    created: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    updated: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
    deleted: 'bg-red-500/10 text-red-400 border-red-500/20',
    commented: 'bg-violet-500/10 text-violet-400 border-violet-500/20',
    other: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
};
const ACTION_CATEGORY_LABEL: Record<string, string> = {
    created: 'Created', updated: 'Updated', deleted: 'Deleted', commented: 'Comment', other: 'Activity',
};

function feedLink(item: FeedItem, engagementId: string): string | null {
    return resourceLink(item.resource_type, item.resource_id, engagementId, 'logs');
}

function ChangeRow({ change }: { change: FeedChange }) {
    const oldV = change.old ?? '';
    const newV = change.new ?? '';

    if (SHORT_FIELDS.has(change.field)) {
        return (
            <div className="space-y-1">
                <div className="text-[10px] font-black uppercase tracking-widest text-slate-500">{change.label}</div>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="rounded bg-red-500/10 px-2 py-0.5 text-red-400 line-through">{oldV || '∅'}</span>
                    <ArrowRight className="h-3 w-3 shrink-0 text-slate-600" />
                    <span className="rounded bg-green-500/10 px-2 py-0.5 text-green-400">{newV || '∅'}</span>
                </div>
            </div>
        );
    }

    const diff = computeLineDiff(oldV, newV);

    // Show the changes, not the whole field: keep changed lines plus a little
    // context, and collapse long runs of unchanged lines into a marker.
    const CONTEXT = 2;
    const keep = diff.map((l) => l.type !== 'same');
    diff.forEach((l, i) => {
        if (l.type === 'same') return;
        for (let j = Math.max(0, i - CONTEXT); j <= Math.min(diff.length - 1, i + CONTEXT); j++) keep[j] = true;
    });
    type DiffRow = { kind: 'line'; line: (typeof diff)[number]; i: number } | { kind: 'gap'; count: number; i: number };
    const diffRows: DiffRow[] = [];
    let gap = 0;
    diff.forEach((line, i) => {
        if (keep[i]) {
            if (gap > 0) { diffRows.push({ kind: 'gap', count: gap, i }); gap = 0; }
            diffRows.push({ kind: 'line', line, i });
        } else {
            gap++;
        }
    });
    if (gap > 0) diffRows.push({ kind: 'gap', count: gap, i: diff.length });

    return (
        <div className="space-y-1">
            <div className="text-[10px] font-black uppercase tracking-widest text-slate-500">{change.label}</div>
            <div className="max-h-64 overflow-auto rounded-md border border-slate-800 bg-slate-950/60 p-2 font-mono text-[11px] leading-relaxed">
                {diffRows.map((row) => row.kind === 'gap' ? (
                    <div key={`gap-${row.i}`} className="select-none px-1 py-0.5 text-center text-[10px] italic text-slate-600">
                        ⋯ {row.count} unchanged {pluralize(row.count, 'line')}
                    </div>
                ) : (
                    <div
                        key={row.i}
                        className={cn(
                            'whitespace-pre-wrap px-1',
                            row.line.type === 'add' && 'bg-green-500/10 text-green-300',
                            row.line.type === 'remove' && 'bg-red-500/10 text-red-300',
                            row.line.type === 'same' && 'text-slate-500',
                        )}
                    >
                        <span className="mr-1 select-none opacity-50">
                            {row.line.type === 'add' ? '+' : row.line.type === 'remove' ? '-' : ' '}
                        </span>
                        {row.line.text || ' '}
                    </div>
                ))}
            </div>
        </div>
    );
}

function FeedCard({ item, engagementId }: { item: FeedItem; engagementId: string }) {
    const Icon = resourceTypeIcons[item.resource_type?.toLowerCase()] || History;
    const link = feedLink(item, engagementId);
    const isThread = ['comment', 'thread'].includes(item.resource_type?.toLowerCase() ?? '');
    const clickable = !!link || (isThread && !!item.resource_id);
    const go = () => {
        if (link) window.location.assign(link);
        else if (isThread && item.resource_id) openThreadFromLog(item.resource_id, engagementId);
    };

    return (
        <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-3">
            <div className="flex items-start gap-3">
                <UserAvatar
                    user={userRefAvatar(item, 'actor')}
                    userId={item.actor ?? undefined}
                    username={userRefName(item, 'actor')}
                    className="mt-0.5 h-7 w-7 shrink-0"
                />
                <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="text-sm font-semibold text-slate-200">{userRefName(item, 'actor')}</span>
                        <Badge variant="outline" className={cn('h-4 px-1.5 text-[10px] font-bold uppercase', ACTION_CATEGORY_STYLE[item.action_category] || ACTION_CATEGORY_STYLE.other)}>
                            {ACTION_CATEGORY_LABEL[item.action_category] || actionLabel(item.action)}
                        </Badge>
                        <Badge variant="outline" className={cn('flex h-4 items-center gap-1 px-1.5 text-[10px]', resourceTypeColors[item.resource_type?.toLowerCase()] || 'bg-slate-800 text-slate-400 border-none')}>
                            <Icon className="h-3 w-3" />
                            {actionLabel(item.resource_type)}
                        </Badge>
                        <button
                            type="button"
                            onClick={clickable ? go : undefined}
                            className={cn('max-w-[280px] truncate text-sm font-medium', clickable ? 'text-blue-400 hover:underline' : 'text-slate-400 cursor-default')}
                            title={item.resource_name || undefined}
                        >
                            {item.resource_name || 'Unknown'}
                        </button>
                        <span className="ml-auto whitespace-nowrap text-[11px] text-slate-500" title={formatDateTime(parseUTCDate(item.created_at))}>
                            {formatDateTime(parseUTCDate(item.created_at))}
                            <span className="ml-1.5 opacity-60">· {formatDistanceToNow(parseUTCDate(item.created_at), { addSuffix: true })}</span>
                        </span>
                    </div>

                    {/* Body */}
                    {item.content_kind === 'diff' && item.changes.length > 0 ? (
                        <div className="mt-2 space-y-3 border-t border-slate-800/60 pt-2">
                            {item.changes.map((c) => <ChangeRow key={c.field} change={c} />)}
                        </div>
                    ) : item.content_kind === 'text' && item.content ? (
                        <div className="mt-2 max-h-80 overflow-auto rounded-md border border-slate-800/60 bg-slate-950/40 px-3 py-2">
                            <MarkdownPreview value={item.content} />
                        </div>
                    ) : item.details ? (
                        <div className="mt-1 text-xs text-slate-500">{item.details}</div>
                    ) : null}
                </div>
            </div>
        </div>
    );
}

// Measured heights (px): a one-line feed card plus its share of the 8px gap,
// and the empty state.
const FEED_CARD_H = 74;
const FEED_EMPTY_H = 186;

export function ActivityFeedTab({ engagementId }: { engagementId: string }) {
    const [search, setSearch] = useState('');
    const debouncedSearch = useDebounce(search, 500);
    const [types, setTypes] = useState<string[]>([]);
    const [itemIds, setItemIds] = useState<string[]>([]);
    const [actionCategories, setActionCategories] = useState<string[]>([]);
    const [userIds, setUserIds] = useState<string[]>([]);
    const [dateFrom, setDateFrom] = useState('');
    const [dateTo, setDateTo] = useState('');
    const [includeAll, setIncludeAll] = useState(false);
    const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');
    const [page, setPage] = useState(1);
    const filterKey = [debouncedSearch, types, itemIds, actionCategories, userIds, dateFrom, dateTo, includeAll, sortOrder];
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.activityFeed.max, page, size: PAGE_SIZE, setPage, resetKey: filterKey });

    useEffect(() => {
        setPage(1);
    }, [debouncedSearch, types, itemIds, actionCategories, userIds, dateFrom, dateTo, includeAll, sortOrder]);

    // Live updates: the engagement page's activity_log handler invalidates
    // ['activity', id] for this tab.

    const { data: engagement } = useEngagement(engagementId);

    const { data, isLoading, isFetching, isError: loadFailed, error: loadError, refetch: refetchList } = useActivityFeed(engagementId, {
        q: debouncedSearch,
        resource_types: types.join(','),
        resource_ids: itemIds.join(','),
        action_categories: actionCategories.join(','),
        user_ids: userIds.join(','),
        start_date: dateFrom ? `${dateFrom}T00:00:00` : undefined,
        end_date: dateTo ? `${dateTo}T23:59:59` : undefined,
        include_all: includeAll || undefined,
        sort_order: sortOrder,
        ...paging.request,
    });

    const items = data?.items ?? [];
    const total = data?.total ?? 0;
    // Skeleton: as many cards as the feed showed last time, at their average
    // height then (cards with diffs or posts are taller).
    const feedRef = useRef<HTMLDivElement>(null);
    const expected = useExpectedRows('activity_feed', {
        cap: paging.request.limit, fallback: 6,
        rendered: isLoading || loadFailed ? undefined : items.length, total: data?.total, bodyRef: feedRef,
    });

    const hasFilters = !!debouncedSearch || types.length > 0 || itemIds.length > 0 || actionCategories.length > 0 ||
        userIds.length > 0 || !!dateFrom || !!dateTo || includeAll;
    const clearFilters = () => {
        setSearch(''); setTypes([]); setItemIds([]); setActionCategories([]); setUserIds([]);
        setDateFrom(''); setDateTo(''); setIncludeAll(false);
    };

    const typeOptions = TYPE_OPTIONS.map((o) => ({
        value: o.value, label: o.label,
        icon: resourceTypeIcons[o.value], badgeClass: resourceTypeColors[o.value],
    }));

    const userOptions = (engagement?.assigned_users || []).map((u) => ({
        value: u.id, label: displayName(u), sublabel: `@${u.username}`,
        avatar: { id: u.id, full_name: u.full_name ?? undefined, username: u.username, profile_photo: u.profile_photo },
    }));

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader>
                <CardTitle className="text-white">Activity Feed</CardTitle>
                <CardDescription>Everything operators have posted in this engagement — comments, notes, findings, test cases and more, with edit diffs.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
                {/* Filter bar */}
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-800/50 bg-slate-950/30 p-3">
                    <div className="flex min-w-[180px] flex-1 items-center gap-2">
                        <Search className="h-4 w-4 shrink-0 text-slate-500" />
                        <Input
                            placeholder="Search content…"
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                            className="h-8 border-none bg-transparent px-0 text-sm placeholder:text-slate-600 focus-visible:ring-0"
                        />
                    </div>

                    {/* Type multi-select (searchable, colour-coded per type) */}
                    <MultiSelectFilter
                        label="All types" icon={Filter} countNoun="type"
                        options={typeOptions} selected={types} onChange={setTypes}
                        searchPlaceholder="Search types…"
                    />

                    {/* Specific-item multi-select */}
                    <FeedItemPicker engagementId={engagementId} selected={itemIds} onChange={setItemIds} />

                    {/* Action multi-select */}
                    <MultiSelectFilter
                        label="All actions" countNoun="action" searchable={false}
                        options={ACTION_OPTIONS} selected={actionCategories} onChange={setActionCategories}
                    />

                    {/* User multi-select (searchable) */}
                    <MultiSelectFilter
                        label="All users" icon={UserIcon} countNoun="user"
                        options={userOptions} selected={userIds} onChange={setUserIds}
                        searchPlaceholder="Search users…"
                    />

                    {/* Date range — presets + custom, collapsed into one button */}
                    <DateRangeFilter
                        from={dateFrom} to={dateTo}
                        onChange={(f, t) => { setDateFrom(f); setDateTo(t); }}
                    />

                    <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setSortOrder((p) => (p === 'asc' ? 'desc' : 'asc'))}
                        className="h-8 gap-1 border-slate-700 bg-slate-900 text-xs text-slate-300 hover:bg-slate-800 hover:text-white"
                        title="Toggle sort order"
                    >
                        {sortOrder === 'asc' ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />}
                        {sortOrder === 'asc' ? 'Oldest' : 'Newest'}
                    </Button>

                    <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-400" title="Include non-content events (status changes, imports, settings…)">
                        <Switch checked={includeAll} onCheckedChange={setIncludeAll} />
                        All events
                    </label>

                    {hasFilters && (
                        <Button variant="ghost" size="sm" onClick={clearFilters} className="h-8 gap-1 text-xs text-slate-400 hover:text-white">
                            <X className="h-3 w-3" /> Clear
                        </Button>
                    )}
                </div>

                {/* Feed */}
                <LoadSwap loading={isLoading}>
                {isLoading ? (
                    <TableRowsSkeleton rows={expected.rows} header={false} rowHeight={expected.rowHeight ?? FEED_CARD_H}
                        rowClassName="rounded-lg" emptyHeight={FEED_EMPTY_H} label="Loading the activity feed" />
                ) : loadFailed ? (
                    <QueryError title="Couldn't load the activity feed" error={loadError} onRetry={() => { void refetchList(); }} />
                ) : items.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-slate-800 py-12 text-center">
                        <History className="mx-auto mb-4 h-12 w-12 text-slate-600 opacity-20" />
                        <p className="text-slate-500">No activity matches your criteria.</p>
                    </div>
                ) : (
                    <div ref={feedRef} className="space-y-2">
                        {items.map((item) => <FeedCard key={item.id} item={item} engagementId={engagementId} />)}
                    </div>
                )}

                {isLoading ? (
                    <ListPagination {...paging.pager} total={expected.total ?? 0} placeholder className="border-t border-slate-800/50" />
                ) : (
                    <ListPagination
                        {...paging.pager}
                        total={total}
                        isFetching={isFetching}
                        className="border-t border-slate-800/50"
                    />
                )}
                </LoadSwap>
            </CardContent>
        </Card>
    );
}
