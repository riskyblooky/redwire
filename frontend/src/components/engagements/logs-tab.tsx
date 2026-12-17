'use client';

import { QueryError } from '@/components/ui/query-error';
import { useState, useEffect, useRef } from 'react';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow
} from '@/components/ui/table';
import {
    Card,
    CardContent,
    CardDescription,
    CardHeader,
    CardTitle
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { ListPagination } from '@/components/ui/list-pagination';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    Search, History, Filter, ArrowUp, ArrowDown, User,
} from 'lucide-react';
import { fetchThread, useActivityLog } from '@/lib/hooks/use-discussions';
import { Badge } from '@/components/ui/badge';
import { formatDistanceToNow } from 'date-fns';
import { parseUTCDate } from '@/lib/utils';
import { displayName } from '@/lib/display-name';
import { cn } from '@/lib/utils';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { UserAvatar } from '@/components/ui/user-avatar';
import { userRefAvatar, userRefName } from '@/lib/user-ref';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { resourceLink } from '@/lib/resource-link';
import { formatDateTime } from '@/lib/dates';
import { activate } from '@/lib/a11y';
import { resourceTypeIcons, resourceTypeColors, actionLabel } from '@/lib/activity-style';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';

interface LogsTabProps {
    engagementId: string;
}

const PAGE_SIZE = 25;

// comment / thread activity logs store the THREAD id in resource_id (not the
// parent entity), so resolve the thread on click and deep-link to the finding
// / testcase / asset / engagement it lives on, opening (?threadId=) the thread.
const THREAD_ROUTE: Record<string, string> = { finding: '/findings', testcase: '/testcases', asset: '/assets' };
export async function openThreadFromLog(threadId: string, engagementId: string, returnTab = 'logs') {
    const thread = await fetchThread(threadId);
    if (!thread) return; // deleted: nothing to navigate to
    {
        const rt = (thread.resource_type || '').toLowerCase();
        let base: string;
        if (rt === 'engagement') base = `/engagements/${thread.resource_id || engagementId}?tab=overview`;
        else if (rt === 'report_section' && thread.resource_id) base = `/engagements/${thread.engagement_id || engagementId}?tab=reporting&sectionId=${thread.resource_id}`;
        else if (THREAD_ROUTE[rt] && thread.resource_id) base = `${THREAD_ROUTE[rt]}/${thread.resource_id}?engagementId=${thread.engagement_id || engagementId}&tab=${returnTab}`;
        else base = `/engagements/${engagementId}?tab=overview`;
        window.location.assign(`${base}&threadId=${thread.id}`);
    }
}

export function LogsTab({ engagementId }: LogsTabProps) {
    const [search, setSearch] = useState('');
    const debouncedSearch = useDebounce(search, 500);
    const [resourceType, setResourceType] = useState<string>('all');
    const [actionFilter, setActionFilter] = useState<string>('all');
    const [userFilter, setUserFilter] = useState<string>('all');
    const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');
    const [currentPage, setCurrentPage] = useState(1);
    const paging = useListPaging({
        maxRows: LIST_ROW_CAPS.activityLog.max,
        page: currentPage, size: PAGE_SIZE, setPage: setCurrentPage,
        resetKey: [debouncedSearch, resourceType, actionFilter, userFilter, sortOrder],
    });

    // Reset to page 1 when filters change
    useEffect(() => {
        setCurrentPage(1);
    }, [debouncedSearch, resourceType, actionFilter, userFilter, sortOrder]);

    // Live updates: the engagement page's activity_log handler invalidates
    // ['activity', id] for this tab.

    // Fetch engagement details to get assigned users for filter
    const { data: engagement } = useEngagement(engagementId);

    const { data: logsData, isLoading, isFetching, isError: loadFailed, error: loadError, refetch: refetchList } = useActivityLog(engagementId, {
        q: debouncedSearch,
        resource_type: resourceType !== 'all' ? resourceType : undefined,
        action: actionFilter !== 'all' ? actionFilter : undefined,
        user_id: userFilter !== 'all' ? userFilter : undefined,
        sort_order: sortOrder,
        sort_by: 'created_at',
        ...paging.request,
    });

    const logs = logsData?.items ?? [];
    const totalLogs = logsData?.total ?? 0;
    // No count before the first load: draw what this engagement's log showed last time.
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows(`eng-log:${engagementId}`, {
        cap: paging.request.limit, fallback: 8,
        rendered: isLoading || loadFailed ? undefined : logs.length, total: totalLogs, bodyRef,
    });

    // Extract unique actions for filter (from current page — best effort)
    const uniqueActions = Array.from(new Set(logs.map(log => log.action))).sort();

    const getIcon = (type: string) => {
        const Icon = resourceTypeIcons[type.toLowerCase()] || History;
        return <Icon className="h-4 w-4" />;
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                <div>
                    <CardTitle className="text-white">Engagement Activity Log</CardTitle>
                    <CardDescription>Comprehensive timeline of all actions and changes</CardDescription>
                </div>
            </CardHeader>
            <CardContent className="space-y-6">
                {/* Filters */}
                <div className="flex flex-col md:flex-row gap-4 items-center justify-between bg-slate-950/30 p-4 rounded-lg border border-slate-800/50">
                    <div className="flex items-center gap-2 w-full md:w-auto flex-1 max-w-sm">
                        <Search className="h-4 w-4 text-slate-500" />
                        <Input
                            placeholder="Search logs…"
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                            className="bg-transparent border-none focus-visible:ring-0 h-8 text-sm px-0 placeholder:text-slate-600"
                        />
                    </div>
                    <div className="flex items-center gap-2 w-full md:w-auto flex-wrap">
                        <Select value={resourceType} onValueChange={setResourceType}>
                            <SelectTrigger className="w-[140px] h-8 bg-slate-900 border-slate-700 text-xs">
                                <div className="flex items-center gap-2">
                                    <Filter className="h-3 w-3 text-slate-400" />
                                    <SelectValue placeholder="Resource Type" />
                                </div>
                            </SelectTrigger>
                            <SelectContent className="bg-slate-900 border-slate-800">
                                <SelectItem value="all">All Types</SelectItem>
                                <SelectItem value="engagement">Engagement</SelectItem>
                                <SelectItem value="finding">Finding</SelectItem>
                                <SelectItem value="asset">Asset</SelectItem>
                                <SelectItem value="testcase">Test Case</SelectItem>
                                <SelectItem value="evidence">Evidence</SelectItem>
                                <SelectItem value="comment">Discussion</SelectItem>
                                <SelectItem value="note">Note</SelectItem>
                                <SelectItem value="vault_item">Vault</SelectItem>
                                <SelectItem value="cleanup_artifact">Cleanup</SelectItem>
                            </SelectContent>
                        </Select>

                        <Select value={actionFilter} onValueChange={setActionFilter}>
                            <SelectTrigger className="w-[140px] h-8 bg-slate-900 border-slate-700 text-xs">
                                <SelectValue placeholder="Action" />
                            </SelectTrigger>
                            <SelectContent className="bg-slate-900 border-slate-800">
                                <SelectItem value="all">All Actions</SelectItem>
                                {uniqueActions.map(action => (
                                    <SelectItem key={action} value={action} className="capitalize">{actionLabel(action)}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>

                        <Select value={userFilter} onValueChange={setUserFilter}>
                            <SelectTrigger className="w-[140px] h-8 bg-slate-900 border-slate-700 text-xs">
                                <div className="flex items-center gap-2">
                                    <User className="h-3 w-3 text-slate-400" />
                                    <SelectValue placeholder="User" />
                                </div>
                            </SelectTrigger>
                            <SelectContent className="bg-slate-900 border-slate-800">
                                <SelectItem value="all">All Users</SelectItem>
                                {(engagement?.assigned_users || []).map((user) => (
                                    <SelectItem key={user.id} value={user.id} title={`@${user.username}`}>{displayName(user)}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>
                </div>

                <LoadSwap loading={isLoading}>
                    {isLoading ? (
                        <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? 80} emptyHeight={186}
                            className={expected.rows > 0 ? 'border border-transparent' : undefined} label="Loading the activity log" />
                    ) : loadFailed ? (
                        <QueryError title="Couldn't load the activity log" error={loadError} onRetry={() => { void refetchList(); }} />
                    ) : logs.length === 0 ? (
                        <div className="text-center py-12 border border-dashed border-slate-800 rounded-xl">
                            <History className="h-12 w-12 mx-auto mb-4 text-slate-600 opacity-20" />
                            <p className="text-slate-500">No activity logs match your criteria.</p>
                        </div>
                    ) : (
                        <div className="rounded-md border border-slate-800 overflow-hidden">
                            <Table>
                                <TableHeader className="bg-slate-900/50">
                                    <TableRow className="border-slate-800 hover:bg-transparent">
                                        <TableHead
                                            className="w-[180px] text-slate-400 cursor-pointer hover:text-white transition-colors select-none"
                                            onClick={() => setSortOrder(prev => prev === 'asc' ? 'desc' : 'asc')}
                                        >
                                            <div className="flex items-center gap-2">
                                                Timestamp
                                                {sortOrder === 'asc' ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />}
                                            </div>
                                        </TableHead>
                                        <TableHead className="w-[150px] text-slate-400">User</TableHead>
                                        <TableHead className="w-[120px] text-slate-400">Action</TableHead>
                                        <TableHead className="w-[150px] text-slate-400">Resource</TableHead>
                                        <TableHead className="text-slate-400">Details</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody ref={bodyRef}>
                                    {logs.map((log) => {
                                        const resourceType = log.resource_type?.toLowerCase();
                                        // Where the logged record lives (lib/resource-link); null for
                                        // types with no page (user, stats_page, spray, import, ...).
                                        const link = resourceLink(resourceType, log.resource_id, engagementId, 'logs');

                                        // comment/thread logs resolve their thread on click (link is null above).
                                        const isThreadLog = resourceType === 'comment' || resourceType === 'thread';
                                        const clickable = !!link || (isThreadLog && !!log.resource_id);

                                        return (
                                            <TableRow
                                                key={log.id}
                                                className={cn(
                                                    "border-slate-800 transition-all duration-200",
                                                    clickable ? "cursor-pointer hover:bg-primary/5" : "hover:bg-slate-800/30"
                                                )}
                                                {...(clickable ? activate(() => {
                                                    if (link) window.location.assign(link);
                                                    else if (isThreadLog && log.resource_id) openThreadFromLog(log.resource_id, engagementId);
                                                }) : {})}
                                            >
                                                <TableCell className="text-xs text-slate-500 font-mono whitespace-nowrap">
                                                    {formatDateTime(parseUTCDate(log.created_at))}
                                                    <div className="text-[10px] opacity-60">
                                                        {formatDistanceToNow(parseUTCDate(log.created_at), { addSuffix: true })}
                                                    </div>
                                                </TableCell>
                                                <TableCell>
                                                    <div className="flex items-center gap-2">
                                                        <UserAvatar
                                                            user={userRefAvatar(log, 'actor')}
                                                            userId={log.actor ?? undefined}
                                                            username={userRefName(log, 'actor')}
                                                            className="h-6 w-6"
                                                        />
                                                        <span className="text-sm text-slate-300">{userRefName(log, 'actor')}</span>
                                                    </div>
                                                </TableCell>
                                                <TableCell>
                                                    <Badge variant="outline" className="text-[10px] uppercase font-bold bg-slate-800 border-none text-slate-400">
                                                        {actionLabel(log.action)}
                                                    </Badge>
                                                </TableCell>
                                                <TableCell>
                                                    <div className="flex items-center gap-2">
                                                        <Badge
                                                            variant="outline"
                                                            className={`w-6 h-6 p-0 flex items-center justify-center rounded-md border-none ${resourceTypeColors[log.resource_type?.toLowerCase()] || 'bg-slate-800 text-slate-400'}`}
                                                        >
                                                            {getIcon(log.resource_type)}
                                                        </Badge>
                                                        <span className="text-xs font-medium text-slate-300 truncate max-w-[120px]" title={log.resource_name ?? undefined}>
                                                            {log.resource_name || 'Unknown'}
                                                        </span>
                                                    </div>
                                                </TableCell>
                                                <TableCell className="text-sm text-slate-400">
                                                    {log.details}
                                                </TableCell>
                                            </TableRow>
                                        );
                                    })}
                                </TableBody>
                            </Table>
                        </div>
                    )}
                </LoadSwap>

                <ListPagination
                    {...paging.pager}
                    total={isLoading ? (expected.total ?? 0) : totalLogs}
                    isFetching={isFetching}
                    placeholder={isLoading}
                    className="border-t border-slate-800/50"
                />
            </CardContent>
        </Card>
    );
}
