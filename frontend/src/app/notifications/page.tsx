'use client';
import { userRefName } from '@/lib/user-ref';

import { apiErrorMessage } from '@/lib/api';
import { Suspense, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { formatDistanceToNow } from 'date-fns';
import {
    Bell, Search, Filter, ArrowUp, ArrowDown, Mail, MailOpen, Trash2,
    ExternalLink, CheckCheck, X, User as UserIcon, Settings2,
} from 'lucide-react';
import Link from 'next/link';
import { NOTIFICATION_PREFERENCES_HREF } from '@/components/notifications/notification-preferences';
import { toast } from 'sonner';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import {
    useNotificationsBrowse, useMarkRead, useMarkUnread, useMarkAllRead,
    useClearAllNotifications, useDeleteNotification, useNotificationPreferences,
    type NotificationItem,
} from '@/lib/hooks/use-notifications';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import { ListPagination } from '@/components/ui/list-pagination';
import { cn, parseUTCDate } from '@/lib/utils';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import {
    Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { PageLoader } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { formatDateTime } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { TruncatedText } from '@/components/ui/record-label';

const EVENT_ICON: Record<string, string> = {
    engagement_assigned: '👥',
    engagement_removed: '🚫',
    finding_created: '🔍',
    finding_status_changed: '🔄',
    engagement_status_changed: '📋',
    password_reset: '🔑',
    mention: '💬',
    automation: '⚙️',
    finding_review_requested: '👀',
    report_review_requested: '👀',
    report_reviewed: '📝',
    template_submitted: '📥',
    template_reviewed: '📝',
    domain_expiring: '⏳',
    server_expiring: '⏳',
};

/** The list's view state in the URL (search, filters, order, page). */
const SPEC = {
    q: { kind: 'string' },
    status: { kind: 'enum', values: ['all', 'unread', 'read'], default: 'all' },
    type: { kind: 'string', default: 'all' },
    dir: { kind: 'enum', values: ['asc', 'desc'], default: 'desc' },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 25, min: 1, max: 100 },
} satisfies ParamSpec;

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
export default function NotificationsPage() {
    return <Suspense fallback={null}><NotificationsList /></Suspense>;
}

function NotificationsList() {
    const router = useRouter();
    const [p, setP] = useListParams(SPEC);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.notifications.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    const [search, setSearch] = useState(p.q);
    const debouncedSearch = useDebounce(search, 400);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearch(p.q); }, [p.q]);
    const readStatus = p.status as 'all' | 'unread' | 'read';
    const eventType = p.type;
    const sortOrder = p.dir as 'asc' | 'desc';
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const { data: prefs = [] } = useNotificationPreferences();
    const notificationsQuery = useNotificationsBrowse({
        ...paging.request,
        read_status: readStatus === 'all' ? '' : readStatus,
        event_type: eventType === 'all' ? '' : eventType,
        q: p.q,
        sort_order: sortOrder,
    });

    const { data, isLoading, isFetching } = notificationsQuery;
    const items = data?.items ?? [];
    const total = data?.total ?? 0;

    const markRead = useMarkRead();
    const markUnread = useMarkUnread();
    const markAllRead = useMarkAllRead();
    const clearAll = useClearAllNotifications();
    const del = useDeleteNotification();

    const eventLabel = (et: string) => prefs.find((p) => p.event_type === et)?.label || et;

    const openNotif = (n: NotificationItem) => {
        if (!n.is_read) markRead.mutate(n.id, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not mark the notification read')) });
        if (n.link) router.push(n.link);
    };

    const hasFilters = !!p.q || readStatus !== 'all' || eventType !== 'all';
    const clearFilters = () => { setSearch(''); setP({ q: '', status: 'all', type: 'all' }); };

    return (
        <DashboardLayout>
            <PageShell width="narrow">
                {/* Header */}
                <PageHeader icon={Bell} title="Notifications" subtitle={`${total} total`} actions={<>
                    <Button
                        asChild
                        variant="outline"
                        size="sm"
                        className="gap-1.5 border-slate-700 bg-slate-900 text-slate-300 hover:bg-slate-800 hover:text-white"
                    >
                        <Link href={NOTIFICATION_PREFERENCES_HREF}>
                            <Settings2 className="h-3.5 w-3.5" /> Preferences
                        </Link>
                    </Button>
                    <Button
                        variant="outline"
                        size="sm"
                        className="gap-1.5 border-slate-700 bg-slate-900 text-slate-300 hover:bg-slate-800 hover:text-white"
                        {...track('notification.mark_all_read')}
                        onClick={() => markAllRead.mutate(undefined, { onSuccess: () => toast.success('All notifications marked read'), onError: (e) => toast.error(apiErrorMessage(e, 'Could not mark notifications read')) })}
                    >
                        <CheckCheck className="h-3.5 w-3.5" /> Mark all read
                    </Button>
                    <Button
                        variant="outline"
                        size="sm"
                        className="gap-1.5 border-red-500/30 bg-slate-900 text-red-400 hover:bg-red-500/10 hover:text-red-300"
                        onClick={async () => {
                            if (!await confirm({ title: 'Clear All Notifications', description: 'Delete all your notifications? This cannot be undone.', confirmLabel: 'Clear' })) return;
                            clearAll.mutate(undefined, { onSuccess: () => toast.success('Notifications cleared'), onError: (e) => toast.error(apiErrorMessage(e, 'Could not clear notifications')) });
                        }}
                    >
                        <Trash2 className="h-3.5 w-3.5" /> Clear all
                    </Button>

                </>} />

                {/* Filters */}
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-800/50 bg-slate-950/30 p-3">
                    <div className="flex min-w-[180px] flex-1 items-center gap-2">
                        <Search className="h-4 w-4 shrink-0 text-slate-500" />
                        <Input
                            placeholder="Search notifications…"
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                            className="h-8 border-none bg-transparent px-0 text-sm placeholder:text-slate-600 focus-visible:ring-0"
                        />
                    </div>

                    <Select value={readStatus} onValueChange={(v) => setP({ status: v })}>
                        <SelectTrigger className="h-8 w-[120px] border-slate-700 bg-slate-900 text-xs">
                            <SelectValue placeholder="Status" />
                        </SelectTrigger>
                        <SelectContent className="border-slate-800 bg-slate-900">
                            <SelectItem value="all">All</SelectItem>
                            <SelectItem value="unread">Unread</SelectItem>
                            <SelectItem value="read">Read</SelectItem>
                        </SelectContent>
                    </Select>

                    <Select value={eventType} onValueChange={(v) => setP({ type: v })}>
                        <SelectTrigger className="h-8 w-[180px] border-slate-700 bg-slate-900 text-xs">
                            <div className="flex items-center gap-2">
                                <Filter className="h-3 w-3 text-slate-400" />
                                <SelectValue placeholder="Type" />
                            </div>
                        </SelectTrigger>
                        <SelectContent className="border-slate-800 bg-slate-900">
                            <SelectItem value="all">All types</SelectItem>
                            {prefs.map((p) => (
                                <SelectItem key={p.event_type} value={p.event_type}>
                                    {EVENT_ICON[p.event_type] || '🔔'} {p.label}
                                </SelectItem>
                            ))}
                        </SelectContent>
                    </Select>

                    <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setP({ dir: sortOrder === 'asc' ? 'desc' : 'asc' })}
                        className="h-8 gap-1 border-slate-700 bg-slate-900 text-xs text-slate-300 hover:bg-slate-800 hover:text-white"
                        title="Toggle sort order"
                    >
                        {sortOrder === 'asc' ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />}
                        {sortOrder === 'asc' ? 'Oldest' : 'Newest'}
                    </Button>

                    {hasFilters && (
                        <Button variant="ghost" size="sm" onClick={clearFilters} className="h-8 gap-1 text-xs text-slate-400 hover:text-white">
                            <X className="h-3 w-3" /> Clear
                        </Button>
                    )}
                </div>

                {/* List */}
                {isLoading ? (
                    <PageLoader className="py-16" />
                ) : notificationsQuery.isError ? (
                    <QueryError title="Couldn't load notifications" error={notificationsQuery.error} onRetry={() => { void notificationsQuery.refetch(); }} />
                ) : items.length === 0 ? (
                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="py-16 text-center">
                            <Bell className="mx-auto mb-4 h-12 w-12 text-slate-600 opacity-20" />
                            <p className="text-slate-500">{hasFilters ? 'No notifications match your filters.' : "You're all caught up."}</p>
                        </CardContent>
                    </Card>
                ) : (
                    <div className="space-y-1.5">
                        {items.map((n) => (
                            <div
                                key={n.id}
                                className={cn(
                                    'group flex items-start gap-3 rounded-lg border p-3 transition-colors',
                                    n.is_read
                                        ? 'border-slate-800 bg-slate-900/30 hover:bg-slate-800/30'
                                        : 'border-blue-500/20 bg-blue-500/5 hover:bg-blue-500/10',
                                )}
                            >
                                <span className="mt-0.5 shrink-0 text-lg leading-none">{EVENT_ICON[n.event_type] || '🔔'}</span>
                                <button type="button" onClick={() => openNotif(n)} className="min-w-0 flex-1 text-left">
                                    <div className="flex items-center gap-2">
                                        {!n.is_read && <span className="h-2 w-2 shrink-0 rounded-full bg-blue-400" />}
                                        <TruncatedText text={n.title} className={cn('text-sm', n.is_read ? 'font-medium text-slate-300' : 'font-semibold text-white')} />
                                        {n.link && <ExternalLink className="h-3 w-3 shrink-0 text-slate-500" />}
                                    </div>
                                    {n.message && <p className="mt-0.5 line-clamp-2 text-xs text-slate-400">{n.message}</p>}
                                    <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-slate-500">
                                        <Badge variant="outline" className="h-4 border-slate-700 bg-slate-800/60 px-1.5 text-[10px] text-slate-400">
                                            {eventLabel(n.event_type)}
                                        </Badge>
                                        {n.actor && (
                                            <span className="flex items-center gap-1"><UserIcon className="h-3 w-3" />{userRefName(n, 'actor')}</span>
                                        )}
                                        <span title={formatDateTime(parseUTCDate(n.created_at))}>
                                            {formatDistanceToNow(parseUTCDate(n.created_at), { addSuffix: true })}
                                        </span>
                                    </div>
                                </button>
                                <div className="flex shrink-0 items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                                    {n.is_read ? (
                                        <button aria-label="Mark unread"
                                            type="button"
                                            title="Mark unread"
                                            onClick={() => markUnread.mutate(n.id, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not mark the notification unread')) })}
                                            className="rounded p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                                        >
                                            <Mail className="h-3.5 w-3.5" />
                                        </button>
                                    ) : (
                                        <button aria-label="Mark read"
                                            type="button"
                                            title="Mark read"
                                            onClick={() => markRead.mutate(n.id, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not mark the notification read')) })}
                                            className="rounded p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                                        >
                                            <MailOpen className="h-3.5 w-3.5" />
                                        </button>
                                    )}
                                    <button aria-label="Delete"
                                        type="button"
                                        title="Delete"
                                        onClick={() => del.mutate(n.id, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not delete the notification')) })}
                                        className="rounded p-1.5 text-slate-400 hover:bg-red-500/10 hover:text-red-400"
                                    >
                                        <Trash2 className="h-3.5 w-3.5" />
                                    </button>
                                </div>
                            </div>
                        ))}
                    </div>
                )}

                <ListPagination
                    {...paging.pager} total={total} isFetching={isFetching}
                />
            </PageShell>
            <ConfirmDialog />
        </DashboardLayout>
    );
}
