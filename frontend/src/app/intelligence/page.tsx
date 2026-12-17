/**
 * intelligence/page.tsx — Threat Intelligence Hub
 *
 * Tabbed view for managing threat-intel items and RSS/Atom/JSON feed
 * sources. Features:
 *  - **Intel Items tab**: a working queue. Paginated card grid with search,
 *    review state (default: New), feed, type and severity filters; select
 *    cards to mark them reviewed / dismissed / new in bulk (intel_edit).
 *    Each `IntelCard` shows title, CVE, severity, type, review state,
 *    source, published time, linked-entity count, and a delete action.
 *    Clicking opens `IntelDetailDialog` (review, edit, link, create finding).
 *  - **Feed Sources tab**: each feed's health (last success, last error,
 *    item count), enable/disable switch, edit, TLS toggle and delete; the
 *    retention setting (manage_site_settings).
 *  - Create Intel dialog: rich-text (TipTap) content, type + severity
 *    selectors, CVE ID, source URL, and multi-file attachment upload.
 *  - Add Feed dialog: name, URL, and feed type (RSS/Atom/JSON).
 *  - "Refresh Feeds" action fetches new items from all enabled feeds.
 *  - Permission-gated create, delete, and feed-management actions.
 *  - Live WebSocket updates invalidate queries on intel_item / intel_feed
 *    activity events.
 *
 * Helper components: `IntelCard`, `IntelDetailDialog` (shared).
 * Utility: `formatTimeAgo` — human-readable relative timestamps.
 */
'use client';

import { Tabs } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { Suspense, useEffect, useState } from 'react';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { PageReminder } from '@/components/page-reminder';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import TiptapEditor from '@/components/ui/tiptap-editor';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogDescription,
} from '@/components/ui/dialog';
import {
    Radar, Plus, Search, ExternalLink, RefreshCw, Trash2, Link2, Rss, Globe, Clock, ChevronRight, Paperclip,
    ShieldCheck, ShieldOff, Pencil, CheckCircle2, XCircle, RotateCcw, AlertTriangle, Archive,
} from 'lucide-react';
import { Checkbox } from '@/components/ui/checkbox';
import { toast } from 'sonner';
import { Switch } from '@/components/ui/switch';
import {
    useIntelItems, useCreateIntelItem, useDeleteIntelItem, useIntelFeeds, useCreateIntelFeed,
    useUpdateIntelFeed, useDeleteIntelFeed, useRefreshFeeds, useUploadIntelAttachment, type IntelItem,
    type IntelFeed, type IntelReviewStatus, feedHealth, useSetIntelReviewStatus, MAX_INTEL_REVIEW_BATCH,
    useSetIntelReviewStatusByFilter, type IntelItemFilter,
    useIntelSettings, useUpdateIntelSettings,
} from '@/lib/hooks/use-intel';
import {
    IntelDetailDialog, INTEL_TYPE_CONFIG as TYPE_CONFIG, INTEL_SEVERITY_CONFIG as SEVERITY_CONFIG,
    INTEL_REVIEW_CONFIG as REVIEW_CONFIG,
} from '@/components/intel/intel-detail-dialog';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import { apiErrorMessage } from '@/lib/api';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import { ListPagination } from '@/components/ui/list-pagination';
import { pluralize, timeAgo, formatBytes } from '@/lib/utils';
import { Spinner } from '@/components/ui/spinner';
import { Skeleton } from '@/components/ui/skeleton';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { QueryError } from '@/components/ui/query-error';
import { activate } from '@/lib/a11y';

// ── Constants ───────────────────────────────────────────────────



// ── Main Page ───────────────────────────────────────────────────

/** The page's view state in the URL (tab, search, filters, page). */
const SPEC = {
    tab: { kind: 'enum', values: ['items', 'feeds'], default: 'items' },
    q: { kind: 'string' },
    type: { kind: 'string' },
    severity: { kind: 'string' },
    // The queue: New by default; 'ALL' shows every state.
    status: { kind: 'enum', values: ['NEW', 'REVIEWED', 'DISMISSED', 'ALL'], default: 'NEW' },
    feed: { kind: 'string' },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 50, min: 1, max: 500 },
} satisfies ParamSpec;

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
export default function IntelligencePage() {
    return <Suspense fallback={null}><Intelligence /></Suspense>;
}

function Intelligence() {
    const [p, setP] = useListParams(SPEC);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.intel.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    const activeTab = p.tab as 'items' | 'feeds';
    const setActiveTab = (tab: 'items' | 'feeds') => setP({ tab, page: p.page });
    const [search, setSearch] = useState(p.q);
    const debouncedSearch = useDebounce(search, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearch(p.q); }, [p.q]);
    const typeFilter = p.type;
    const severityFilter = p.severity;
    const [createDialogOpen, setCreateDialogOpen] = useState(false);
    const [detailItem, setDetailItem] = useState<string | null>(null);
    const [addFeedOpen, setAddFeedOpen] = useState(false);
    // The feed being edited in the feed dialog (null: adding a new one).
    const [editingFeed, setEditingFeed] = useState<IntelFeed | null>(null);
    const statusFilter = p.status as IntelReviewStatus | 'ALL';
    const feedFilter = p.feed;
    // Selected cards (bulk review). Cleared whenever the visible list changes.
    const [selected, setSelected] = useState<Set<string>>(new Set());
    // Gmail-style: after selecting the page, "Select all N matching" acts on
    // every item the current filters match (server-side), not just the ids.
    const [allMatching, setAllMatching] = useState(false);
    useEffect(() => { setSelected(new Set()); setAllMatching(false); }, [p.q, p.type, p.severity, p.status, p.feed, p.page, p.size]);

    // ── Live updates via WebSocket ───────────────────────────────
    useLiveInvalidate({ events: ['intel_updated'], keys: [['intel-items'], ['intel-feeds']] });

    const { data: intelTypes = [] } = useConfigurableTypes('intel');

    // Data
    const itemsQuery = useIntelItems({
        q: p.q || undefined,
        item_type: typeFilter || undefined,
        severity: severityFilter || undefined,
        review_status: statusFilter === 'ALL' ? undefined : statusFilter,
        feed_id: feedFilter || undefined,
        ...paging.request,
    });
    const { data: itemsData, isLoading: itemsLoading, isFetching: itemsFetching } = itemsQuery;
    const items = itemsData?.items ?? [];
    const totalItems = itemsData?.total ?? 0;
    // No count before the first load: draw the cards (and pager) this state
    // filter showed last time.
    const expected = useExpectedRows(`intel:${statusFilter}`, {
        cap: paging.request.limit, fallback: 6,
        rendered: itemsLoading || itemsQuery.isError ? undefined : items.length, total: totalItems,
    });
    const feedsQuery = useIntelFeeds();
    const { data: feeds = [], isLoading: feedsLoading } = feedsQuery;
    const refreshFeeds = useRefreshFeeds();
    const createItem = useCreateIntelItem();
    const deleteItem = useDeleteIntelItem();
    const createFeed = useCreateIntelFeed();
    const updateFeed = useUpdateIntelFeed();
    const deleteFeed = useDeleteIntelFeed();
    const uploadAttachment = useUploadIntelAttachment();
    const setReview = useSetIntelReviewStatus();
    const setReviewByFilter = useSetIntelReviewStatusByFilter();

    // Permissions
    const canCreate = useGlobalPermission('intel_create');
    const canEdit = useGlobalPermission('intel_edit');
    const canManageSettings = useGlobalPermission('manage_site_settings');
    const canDelete = useGlobalPermission('intel_delete');
    const canManageFeeds = useGlobalPermission('intel_manage_feeds');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // Create form state
    const [newItem, setNewItem] = useState({
        title: '', content: '', source_url: '', item_type: 'OTHER', severity: '', cve_id: '',
    });
    const [pendingFiles, setPendingFiles] = useState<File[]>([]);

    const handleCreateItem = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            const created = await createItem.mutateAsync({
                ...newItem,
                severity: newItem.severity || undefined,
                cve_id: newItem.cve_id || undefined,
            });
            // Upload pending files if any
            if (pendingFiles.length > 0 && created.id) {
                try {
                    await uploadAttachment.mutateAsync({ itemId: created.id, files: pendingFiles });
                } catch {
                    toast.error('Item created but file upload failed');
                }
            }
            toast.success('Intel item created');
            setCreateDialogOpen(false);
            setNewItem({ title: '', content: '', source_url: '', item_type: 'OTHER', severity: '', cve_id: '' });
            setPendingFiles([]);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to create intel item'));
        }
    };

    // Feed form state
    const [newFeed, setNewFeed] = useState({ name: '', url: '', feed_type: 'RSS', verify_tls: true });

    const openFeedDialog = (feed: IntelFeed | null) => {
        setEditingFeed(feed);
        setNewFeed(feed
            ? { name: feed.name, url: feed.url, feed_type: feed.feed_type, verify_tls: feed.verify_tls }
            : { name: '', url: '', feed_type: 'RSS', verify_tls: true });
        setAddFeedOpen(true);
    };

    const handleCreateFeed = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            if (editingFeed) {
                await updateFeed.mutateAsync({ id: editingFeed.id, feed: newFeed });
                toast.success('Feed updated');
            } else {
                await createFeed.mutateAsync(newFeed);
                toast.success('Feed added');
            }
            setAddFeedOpen(false);
            setEditingFeed(null);
            setNewFeed({ name: '', url: '', feed_type: 'RSS', verify_tls: true });
        } catch (err) {
            toast.error(apiErrorMessage(err, editingFeed ? 'Failed to update feed' : 'Failed to add feed'));
        }
    };

    const toggleFeedEnabled = async (feed: IntelFeed) => {
        try {
            await updateFeed.mutateAsync({ id: feed.id, feed: { enabled: !feed.enabled } });
            toast.success(feed.enabled ? 'Feed disabled' : 'Feed enabled');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to update feed'));
        }
    };

    const bulkReview = async (status: IntelReviewStatus) => {
        const label = REVIEW_CONFIG[status].label.toLowerCase();
        if (allMatching) {
            // Exactly the list's filters, so the action covers what the count says.
            const filter: IntelItemFilter = {
                q: p.q || undefined,
                item_type: typeFilter ? [typeFilter] : [],
                severity: severityFilter ? [severityFilter] : [],
                review_status: statusFilter === 'ALL' ? [] : [statusFilter],
                feed_id: feedFilter ? [feedFilter] : [],
            };
            const ok = await confirm({
                title: `Mark ${totalItems} ${pluralize(totalItems, 'item')} ${label}?`,
                description: `Every intel item matching the current filters (${totalItems}) will be marked ${label}, for the whole team.`,
                confirmLabel: `Mark ${label}`,
            });
            if (!ok) return;
            try {
                const res = await setReviewByFilter.mutateAsync({ filter, status });
                toast.success(`${res.updated} ${pluralize(res.updated, 'item')} marked ${label}`);
                setSelected(new Set());
                setAllMatching(false);
            } catch (err) {
                toast.error(apiErrorMessage(err, 'Failed to update review state'));
            }
            return;
        }
        const ids = [...selected].slice(0, MAX_INTEL_REVIEW_BATCH);
        if (ids.length === 0) return;
        try {
            const res = await setReview.mutateAsync({ ids, status });
            toast.success(`${res.updated} ${pluralize(res.updated, 'item')} marked ${REVIEW_CONFIG[status].label.toLowerCase()}`);
            setSelected(new Set());
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to update review state'));
        }
    };
    const allOnPageSelected = items.length > 0 && items.every(i => selected.has(i.id));
    const reviewBusy = setReview.isPending || setReviewByFilter.isPending;
    const toggleSelected = (id: string) => setSelected(prev => {
        setAllMatching(false);
        const next = new Set(prev);
        if (next.has(id)) next.delete(id); else next.add(id);
        return next;
    });

    const handleRefresh = async () => {
        try {
            const result = await refreshFeeds.mutateAsync();
            toast.success(`Fetched ${result.new_items} new items from ${result.feeds_processed} feeds`);
        } catch (err) {
            toast.error('Failed to refresh feeds');
        }
    };

    const tabs = [
        { key: 'items' as const, label: 'Intel Items', count: totalItems },
        { key: 'feeds' as const, label: 'Feed Sources', count: feeds.length },
    ];

    return (
        <DashboardLayout>
            <PageShell>
                {/* Page Header */}
                <PageHeader icon={Radar} title="Intelligence" actions={<>
                    <div className="flex items-center gap-2">
                        {canManageFeeds && (
                        <Button
                            variant="outline"
                            size="sm"
                            onClick={handleRefresh}
                            disabled={refreshFeeds.isPending}
                            className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                        >
                            {refreshFeeds.isPending ? (
                                <Spinner />
                            ) : (
                                <RefreshCw className="h-4 w-4" />
                            )}
                            Refresh Feeds
                        </Button>
                        )}
                        {canCreate && (
                        <Button
                            size="sm"
                            onClick={() => setCreateDialogOpen(true)}
                            className="bg-primary hover:bg-primary/90 text-white gap-1.5"
                        >
                            <Plus className="h-4 w-4" />
                            Add Intel
                        </Button>
                        )}
                    </div>
                </>} />
                <PageReminder slot="page.intelligence" />

                {/* Tabs */}
                <Tabs value={activeTab} onValueChange={(v) => setActiveTab(v as typeof activeTab)}>
                    <SubTabsList>
                        {tabs.map(tab => (
                            <SubTabsTrigger key={tab.key} value={tab.key} count={tab.count}>{tab.label}</SubTabsTrigger>
                        ))}
                    </SubTabsList>
                </Tabs>

                {/* ── Intel Items Tab ─────────────────────────────── */}
                {activeTab === 'items' && (
                    <div className="space-y-4">
                        {/* Filters */}
                        <div className="flex items-center gap-3 flex-wrap">
                            <div className="relative flex-1 max-w-md">
                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                                <Input
                                    value={search}
                                    onChange={e => setSearch(e.target.value)}
                                    placeholder="Search intel items, CVEs…"
                                    className="pl-9 bg-slate-900/50 border-slate-800 text-white h-9"
                                />
                            </div>
                            <Select value={typeFilter} onValueChange={v => setP({ type: v === 'ALL' ? '' : v })}>
                                <SelectTrigger className="w-36 bg-slate-900/50 border-slate-800 text-white h-9">
                                    <SelectValue placeholder="Type" />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="ALL">All Types</SelectItem>
                                    {intelTypes.map(t => (
                                        <SelectItem key={t.name} value={t.name}>{t.name}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                            <Select value={severityFilter} onValueChange={v => setP({ severity: v === 'ALL' ? '' : v })}>
                                <SelectTrigger className="w-36 bg-slate-900/50 border-slate-800 text-white h-9">
                                    <SelectValue placeholder="Severity" />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="ALL">All Severities</SelectItem>
                                    <SelectItem value="CRITICAL">Critical</SelectItem>
                                    <SelectItem value="HIGH">High</SelectItem>
                                    <SelectItem value="MEDIUM">Medium</SelectItem>
                                    <SelectItem value="LOW">Low</SelectItem>
                                    <SelectItem value="INFO">Info</SelectItem>
                                </SelectContent>
                            </Select>
                            <Select value={statusFilter} onValueChange={v => setP({ status: v })}>
                                <SelectTrigger className="w-36 bg-slate-900/50 border-slate-800 text-white h-9" aria-label="Review state">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="NEW">New</SelectItem>
                                    <SelectItem value="REVIEWED">Reviewed</SelectItem>
                                    <SelectItem value="DISMISSED">Dismissed</SelectItem>
                                    <SelectItem value="ALL">All states</SelectItem>
                                </SelectContent>
                            </Select>
                            <Select value={feedFilter || 'ALL'} onValueChange={v => setP({ feed: v === 'ALL' ? '' : v })}>
                                <SelectTrigger className="w-44 bg-slate-900/50 border-slate-800 text-white h-9" aria-label="Feed">
                                    <SelectValue placeholder="Feed" />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="ALL">All sources</SelectItem>
                                    <SelectItem value="manual">Manual items</SelectItem>
                                    {feeds.map(f => <SelectItem key={f.id} value={f.id}>{f.name}</SelectItem>)}
                                </SelectContent>
                            </Select>
                        </div>

                        {/* Bulk review bar. While the items load, a placeholder of
                            the same height holds its place so the list doesn't
                            jump down when it appears. */}
                        {canEdit && itemsLoading && expected.rows > 0 && <Skeleton className="h-[34px]" />}
                        {canEdit && !itemsLoading && items.length > 0 && (
                            <div className="flex items-center gap-2 flex-wrap rounded-lg border border-slate-800 bg-slate-900/40 px-3 py-2">
                                <Checkbox
                                    checked={allOnPageSelected}
                                    onCheckedChange={() => {
                                        setAllMatching(false);
                                        setSelected(allOnPageSelected ? new Set() : new Set(items.map(i => i.id)));
                                    }}
                                    aria-label={paging.infinite ? 'Select all loaded items' : 'Select all on this page'}
                                />
                                <span className="text-xs text-muted-foreground mr-2">
                                    {allMatching
                                        ? `All ${totalItems} matching items selected`
                                        : selected.size > 0 ? `${selected.size} selected` : 'Select items to review them in bulk'}
                                </span>
                                {allOnPageSelected && !allMatching && totalItems > items.length && (
                                    <Button size="sm" variant="link" className="h-7 px-1 text-primary" onClick={() => setAllMatching(true)}>
                                        Select all {totalItems} matching
                                    </Button>
                                )}
                                {selected.size > 0 && (<>
                                    <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                        disabled={reviewBusy} onClick={() => bulkReview('REVIEWED')}>
                                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Mark reviewed
                                    </Button>
                                    <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                        disabled={reviewBusy} onClick={() => bulkReview('DISMISSED')}>
                                        <XCircle className="h-3.5 w-3.5" /> Dismiss
                                    </Button>
                                    {statusFilter !== 'NEW' && (
                                        <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                            disabled={reviewBusy} onClick={() => bulkReview('NEW')}>
                                            <RotateCcw className="h-3.5 w-3.5" /> Back to new
                                        </Button>
                                    )}
                                    <Button size="sm" variant="ghost" className="h-7 text-muted-foreground" onClick={() => { setSelected(new Set()); setAllMatching(false); }}>
                                        Clear
                                    </Button>
                                </>)}
                            </div>
                        )}

                        {/* Items Grid */}
                        <LoadSwap loading={itemsLoading}>
                            {itemsLoading ? (
                                <TableRowsSkeleton rows={expected.rows} header={false} rowHeight={114.5} gap={12} emptyHeight={238}
                                    rowClassName="rounded-xl" label="Loading intel items" />
                            ) : itemsQuery.isError ? (
                                <QueryError title="Couldn't load intel items" error={itemsQuery.error} onRetry={() => { void itemsQuery.refetch(); }} />
                            ) : items.length === 0 ? (
                                <Card className="border-slate-800 bg-slate-900/30">
                                    <CardContent className="flex flex-col items-center justify-center py-16 text-center">
                                        <Radar className="h-12 w-12 text-slate-700 mb-3" />
                                        {statusFilter === 'NEW' && !p.q && !typeFilter && !severityFilter && !feedFilter ? (<>
                                            <p className="text-slate-400 font-medium">Nothing new to review</p>
                                            <p className="text-slate-500 text-sm mt-1">New feed items land here. Switch the state filter to see reviewed or dismissed items.</p>
                                        </>) : (<>
                                            <p className="text-slate-400 font-medium">No intel items match</p>
                                            <p className="text-slate-500 text-sm mt-1">Change the filters, click &ldquo;Refresh Feeds&rdquo; to fetch from configured sources, or create one manually.</p>
                                        </>)}
                                    </CardContent>
                                </Card>
                            ) : (
                                <div className="grid gap-3">
                                    {items.map(item => (
                                        <IntelCard
                                            key={item.id}
                                            item={item}
                                            onView={() => setDetailItem(item.id)}
                                            onDelete={async () => {
                                                const ok = await confirm({
                                                    title: 'Delete Intel Item',
                                                    description: `Are you sure you want to delete "${item.title}"? This will also remove all attachments and linked entities.`,
                                                    confirmLabel: 'Delete',
                                                    variant: 'destructive',
                                                });
                                                if (!ok) return;
                                                await deleteItem.mutateAsync(item.id);
                                                toast.success('Intel item deleted');
                                            }}
                                            canDelete={canDelete}
                                            selectable={canEdit}
                                            selected={selected.has(item.id)}
                                            onToggleSelected={() => toggleSelected(item.id)}
                                        />
                                    ))}
                                </div>
                            )}
                        </LoadSwap>

                        <ListPagination
                            {...paging.pager} total={itemsLoading ? (expected.total ?? 0) : totalItems} isFetching={itemsFetching} placeholder={itemsLoading}
                        />
                    </div>
                )}

                {/* ── Feeds Config Tab ────────────────────────────── */}
                {activeTab === 'feeds' && (
                    <div className="space-y-4">
                        {canManageFeeds && (
                        <div className="flex justify-end">
                            <Button size="sm" onClick={() => openFeedDialog(null)} className="bg-primary hover:bg-primary/90 text-white gap-1.5">
                                <Plus className="h-4 w-4" /> Add Feed
                            </Button>
                        </div>
                        )}

                        {feedsLoading ? (
                            <TableRowsSkeleton rows={3} header={false} rowClassName="h-[88px] rounded-xl" className="space-y-3" label="Loading feed sources" />
                        ) : feedsQuery.isError ? (
                            <QueryError title="Couldn't load feed sources" error={feedsQuery.error} onRetry={() => { void feedsQuery.refetch(); }} />
                        ) : (
                            <div className="grid gap-3">
                                {feeds.length === 0 && (
                                    <p className="text-sm text-muted-foreground py-8 text-center">No feeds configured.</p>
                                )}
                                {feeds.map(feed => (
                                    <FeedCard
                                        key={feed.id}
                                        feed={feed}
                                        canManage={canManageFeeds}
                                        busy={updateFeed.isPending}
                                        onShowItems={() => setP({ tab: 'items', feed: feed.id, status: 'ALL', page: 1 })}
                                        onToggleEnabled={() => toggleFeedEnabled(feed)}
                                        onEdit={() => openFeedDialog(feed)}
                                        onToggleTls={async () => {
                                            await updateFeed.mutateAsync({ id: feed.id, feed: { verify_tls: !feed.verify_tls } });
                                            toast.success(feed.verify_tls ? 'TLS verification disabled for feed' : 'TLS verification enabled for feed');
                                        }}
                                        onDelete={async () => {
                                            if (!await confirm({ title: 'Delete Feed', description: `Delete feed "${feed.name}" and its ${feed.item_count} ${pluralize(feed.item_count, 'item')}? This cannot be undone.`, confirmLabel: 'Delete' })) return;
                                            await deleteFeed.mutateAsync(feed.id);
                                            toast.success('Feed removed');
                                        }}
                                    />
                                ))}
                            </div>
                        )}
                        <RetentionSetting canEdit={canManageSettings} />
                    </div>
                )}
            </PageShell>

            {/* ── Create Intel Dialog ─────────────────────────────── */}
            <Dialog open={createDialogOpen} onOpenChange={setCreateDialogOpen}>
                <DialogContent className="bg-slate-900 border-slate-700 text-white sm:max-w-2xl">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <Radar className="h-5 w-5 text-cyan-400" />
                            Add Intel Item
                        </DialogTitle>
                        <DialogDescription>Create a manual intelligence entry</DialogDescription>
                    </DialogHeader>
                    <form onSubmit={handleCreateItem} className="space-y-4">
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Title *</Label>
                            <Input
                                value={newItem.title}
                                onChange={e => setNewItem({ ...newItem, title: e.target.value })}
                                required
                                className="bg-slate-800/50 border-slate-700 text-white"
                                placeholder="e.g. CVE-2024-1234: Critical RCE in…"
                            />
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Type</Label>
                                <Select value={newItem.item_type} onValueChange={v => setNewItem({ ...newItem, item_type: v })}>
                                    <SelectTrigger className="bg-slate-800/50 border-slate-700 text-white">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                        {intelTypes.map(t => (
                                            <SelectItem key={t.name} value={t.name}>{t.name}</SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                            </div>
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Severity</Label>
                                <Select value={newItem.severity} onValueChange={v => setNewItem({ ...newItem, severity: v })}>
                                    <SelectTrigger className="bg-slate-800/50 border-slate-700 text-white">
                                        <SelectValue placeholder="Optional" />
                                    </SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="CRITICAL">Critical</SelectItem>
                                        <SelectItem value="HIGH">High</SelectItem>
                                        <SelectItem value="MEDIUM">Medium</SelectItem>
                                        <SelectItem value="LOW">Low</SelectItem>
                                        <SelectItem value="INFO">Info</SelectItem>
                                    </SelectContent>
                                </Select>
                            </div>
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">CVE ID</Label>
                            <Input
                                value={newItem.cve_id}
                                onChange={e => setNewItem({ ...newItem, cve_id: e.target.value })}
                                className="bg-slate-800/50 border-slate-700 text-white"
                                placeholder="CVE-2024-1234 (optional)"
                            />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Source URL</Label>
                            <Input
                                value={newItem.source_url}
                                onChange={e => setNewItem({ ...newItem, source_url: e.target.value })}
                                className="bg-slate-800/50 border-slate-700 text-white"
                                placeholder="https://..."
                            />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Content / Notes</Label>
                            <TiptapEditor
                                imageScope="library"
                                value={newItem.content}
                                onChange={(val) => setNewItem({ ...newItem, content: val })}
                                placeholder="Description, impact, notes…"
                                minHeight="150px"
                                className="bg-slate-800/50 border-slate-700"
                            />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Attachments</Label>
                            <div className="flex items-center gap-2">
                                <label className="flex items-center gap-2 px-3 py-2 rounded-md border border-dashed border-slate-700 bg-slate-800/30 hover:bg-slate-800/50 cursor-pointer transition-colors text-sm text-slate-400 flex-1">
                                    <Paperclip className="h-4 w-4" />
                                    {pendingFiles.length > 0 ? `${pendingFiles.length} ${pluralize(pendingFiles.length, 'file')} selected` : 'Choose files…'}
                                    <input
                                        type="file"
                                        multiple
                                        className="hidden"
                                        onChange={e => {
                                            if (e.target.files) setPendingFiles(Array.from(e.target.files));
                                        }}
                                    />
                                </label>
                                {pendingFiles.length > 0 && (
                                    <Button type="button" variant="ghost" size="sm" className="text-slate-500 hover:text-red-400 h-8" onClick={() => setPendingFiles([])}>
                                        Clear
                                    </Button>
                                )}
                            </div>
                            {pendingFiles.length > 0 && (
                                <div className="text-xs text-slate-500 space-y-0.5">
                                    {pendingFiles.map((f, i) => (
                                        <div key={i} className="truncate">{f.name} ({formatBytes(f.size)})</div>
                                    ))}
                                </div>
                            )}
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <Button type="button" variant="outline" onClick={() => setCreateDialogOpen(false)} className="border-slate-700 text-slate-300 hover:bg-slate-800">Cancel</Button>
                            <Button type="submit" disabled={createItem.isPending} className="bg-primary hover:bg-primary/90 text-white">
                                {createItem.isPending ? <><Spinner className="mr-2" /> Creating…</> : 'Create'}
                            </Button>
                        </div>
                    </form>
                </DialogContent>
            </Dialog>

            {/* ── Add Feed Dialog ─────────────────────────────────── */}
            <Dialog open={addFeedOpen} onOpenChange={(o) => { setAddFeedOpen(o); if (!o) setEditingFeed(null); }}>
                <DialogContent className="bg-slate-900 border-slate-700 text-white sm:max-w-md">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <Rss className="h-5 w-5 text-cyan-400" />
                            {editingFeed ? 'Edit Feed' : 'Add RSS Feed'}
                        </DialogTitle>
                        <DialogDescription>{editingFeed ? 'Change this feed source' : 'Add a new intelligence feed source'}</DialogDescription>
                    </DialogHeader>
                    <form onSubmit={handleCreateFeed} className="space-y-4">
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Feed Name *</Label>
                            <Input
                                value={newFeed.name}
                                onChange={e => setNewFeed({ ...newFeed, name: e.target.value })}
                                required
                                className="bg-slate-800/50 border-slate-700 text-white"
                                placeholder="e.g. SecurityWeek"
                            />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Feed URL *</Label>
                            <Input
                                value={newFeed.url}
                                onChange={e => setNewFeed({ ...newFeed, url: e.target.value })}
                                required
                                className="bg-slate-800/50 border-slate-700 text-white"
                                placeholder="https://example.com/feed.xml"
                            />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Feed Type</Label>
                            <Select value={newFeed.feed_type} onValueChange={v => setNewFeed({ ...newFeed, feed_type: v })}>
                                <SelectTrigger className="bg-slate-800/50 border-slate-700 text-white">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="RSS">RSS</SelectItem>
                                    <SelectItem value="ATOM">Atom</SelectItem>
                                    <SelectItem value="JSON">JSON</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                        <div className="flex items-center justify-between rounded-lg border border-slate-700 bg-slate-800/40 px-3 py-2">
                            <div>
                                <Label className="text-slate-300 text-sm">Verify TLS certificate</Label>
                                <p className="text-[11px] text-slate-500">Turn off only for an internal / self-signed feed.</p>
                            </div>
                            <Switch
                                checked={newFeed.verify_tls}
                                onCheckedChange={v => setNewFeed({ ...newFeed, verify_tls: v })}
                            />
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <Button type="button" variant="outline" onClick={() => setAddFeedOpen(false)} className="border-slate-700 text-slate-300 hover:bg-slate-800">Cancel</Button>
                            <Button type="submit" disabled={createFeed.isPending || updateFeed.isPending} className="bg-primary hover:bg-primary/90 text-white">
                                {createFeed.isPending || updateFeed.isPending
                                    ? <><Spinner className="mr-2" /> Saving…</>
                                    : editingFeed ? 'Save' : 'Add Feed'}
                            </Button>
                        </div>
                    </form>
                </DialogContent>
            </Dialog>

            {/* ── Item Detail Dialog ──────────────────────────────── */}
            {detailItem && (
                <IntelDetailDialog itemId={detailItem} onClose={() => setDetailItem(null)} />
            )}
            <ConfirmDialog />
        </DashboardLayout>
    );
}


// ── Intel Card Component ────────────────────────────────────────

function IntelCard({ item, onView, onDelete, canDelete = false, selectable = false, selected = false, onToggleSelected }: {
    item: IntelItem; onView: () => void; onDelete: () => void; canDelete?: boolean;
    selectable?: boolean; selected?: boolean; onToggleSelected?: () => void;
}) {
    const typeConf = TYPE_CONFIG[item.item_type] || TYPE_CONFIG.OTHER;
    const TypeIcon = typeConf.icon;
    const review = REVIEW_CONFIG[item.review_status] || REVIEW_CONFIG.NEW;

    return (
        <Card className="border-slate-800 bg-slate-900/50 hover:bg-slate-900/80 transition-colors group cursor-pointer" {...activate(onView)}>
            <CardContent className="flex items-start justify-between p-4">
                <div className="flex items-start gap-3 min-w-0 flex-1">
                    {selectable && (
                        // Its own click target: toggling must not open the item.
                        <div className="pt-2 shrink-0" onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
                            <Checkbox checked={selected} onCheckedChange={() => onToggleSelected?.()} aria-label={`Select ${item.title}`} />
                        </div>
                    )}
                    <div className={`p-2 rounded-lg border ${typeConf.color} shrink-0 mt-0.5`}>
                        <TypeIcon className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 mb-1 flex-wrap">
                            <h3 className="text-sm font-semibold text-white truncate max-w-lg">{item.title}</h3>
                            {item.cve_id && (
                                <Badge className="text-[10px] py-0 bg-red-500/10 text-red-400 border-red-500/30 font-mono shrink-0">
                                    {item.cve_id}
                                </Badge>
                            )}
                        </div>
                        {item.content && (
                            <p className="text-xs text-slate-400 line-clamp-2 mb-2">{item.content}</p>
                        )}
                        <div className="flex items-center gap-3 text-[11px] text-slate-500">
                            {item.source && (
                                <span className="flex items-center gap-1">
                                    <Globe className="h-3 w-3" />
                                    {item.source}
                                </span>
                            )}
                            {(item.published_at || item.created_at) && (
                                <span className="flex items-center gap-1">
                                    <Clock className="h-3 w-3" />
                                    {timeAgo(item.published_at || item.created_at)}
                                </span>
                            )}
                            {item.linked_count > 0 && (
                                <span className="flex items-center gap-1 text-cyan-500">
                                    <Link2 className="h-3 w-3" />
                                    {item.linked_count} linked
                                </span>
                            )}
                        </div>
                    </div>
                </div>
                <div className="flex items-center gap-2 shrink-0 ml-3">
                    <Badge className={`text-[10px] py-0 ${review.color}`}>{review.label}</Badge>
                    {item.severity && SEVERITY_CONFIG[item.severity] && (
                        <Badge className={`text-[10px] py-0 ${SEVERITY_CONFIG[item.severity].color}`}>
                            {SEVERITY_CONFIG[item.severity].label}
                        </Badge>
                    )}
                    <Badge className={`text-[10px] py-0 ${typeConf.color}`}>
                        {typeConf.label}
                    </Badge>
                    {item.source_url && /^https?:\/\//i.test(item.source_url) && (
                        <Button aria-label="Open in new tab"
                            variant="ghost"
                            size="icon"
                            className="h-7 w-7 text-slate-500 hover:text-cyan-400 opacity-0 group-hover:opacity-100 transition-opacity"
                            // GHSA-7f5w-xj7p-cjj4: 'noopener,noreferrer' severs the
                            // window.opener back-reference so the destination cannot
                            // navigate the original tab (reverse tabnabbing). The
                            // scheme gate above defends in depth against a legacy
                            // javascript:/data: value that predates the backend
                            // Pydantic validator.
                            onClick={e => { e.stopPropagation(); window.open(item.source_url, '_blank', 'noopener,noreferrer'); }}
                        >
                            <ExternalLink className="h-3.5 w-3.5" />
                        </Button>
                    )}
                    {canDelete && (
                    <Button aria-label="Delete"
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 text-slate-500 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-opacity"
                        onClick={e => { e.stopPropagation(); onDelete(); }}
                    >
                        <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                    )}
                    <ChevronRight className="h-4 w-4 text-slate-600 opacity-0 group-hover:opacity-100 transition-opacity" />
                </div>
            </CardContent>
        </Card>
    );
}


// ── Detail Dialog ───────────────────────────────────────────────


// ── Feed Card ───────────────────────────────────────────────────

function FeedCard({ feed, canManage, busy, onShowItems, onToggleEnabled, onEdit, onToggleTls, onDelete }: {
    feed: IntelFeed; canManage: boolean; busy: boolean; onShowItems: () => void; onToggleEnabled: () => void;
    onEdit: () => void; onToggleTls: () => void; onDelete: () => void;
}) {
    const health = feedHealth(feed);
    const healthBadge = {
        ok: { label: 'Healthy', color: 'bg-green-500/15 text-green-400 border-green-500/30' },
        failing: { label: 'Failing', color: 'bg-red-500/15 text-red-400 border-red-500/30' },
        never: { label: 'Not fetched yet', color: 'bg-slate-500/15 text-slate-400 border-slate-500/30' },
        disabled: { label: 'Disabled', color: 'bg-slate-700 text-slate-500' },
    }[health];
    return (
        <Card className={`border-slate-800 bg-slate-900/50 ${health === 'failing' ? 'border-red-500/30' : ''}`}>
            <CardContent className="p-4 space-y-2">
                <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                        <div className="p-2 rounded-lg bg-cyan-500/10 border border-cyan-500/20 shrink-0">
                            <Rss className="h-4 w-4 text-cyan-400" />
                        </div>
                        <div className="min-w-0">
                            <p className="text-sm font-medium text-white truncate">{feed.name}</p>
                            <p className="text-xs text-slate-500 truncate max-w-md" title={feed.url}>{feed.url}</p>
                        </div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0 flex-wrap justify-end">
                        <Badge className={`text-[10px] ${healthBadge.color}`}>{healthBadge.label}</Badge>
                        <Badge className="text-[10px] bg-slate-800 text-slate-400 border-slate-700">{feed.feed_type}</Badge>
                        {!feed.verify_tls && (
                            <Badge className="text-[10px] bg-amber-500/15 text-amber-400 border-amber-500/30 flex items-center gap-1">
                                <ShieldOff className="h-3 w-3" /> Insecure
                            </Badge>
                        )}
                        {canManage && (
                            <Switch checked={feed.enabled} onCheckedChange={onToggleEnabled} disabled={busy}
                                aria-label={feed.enabled ? 'Disable feed' : 'Enable feed'} title={feed.enabled ? 'Enabled: click to stop fetching' : 'Disabled: click to fetch again'} />
                        )}
                        {canManage && (
                            <Button aria-label="Edit feed" title="Edit feed" variant="ghost" size="icon"
                                className="h-8 w-8 text-slate-500 hover:text-white hover:bg-slate-800" onClick={onEdit}>
                                <Pencil className="h-3.5 w-3.5" />
                            </Button>
                        )}
                        {canManage && (
                            <Button aria-label={feed.verify_tls ? 'TLS verification on — click to disable (insecure)' : 'TLS verification off — click to re-enable'}
                                variant="ghost" size="icon"
                                className={`h-8 w-8 hover:bg-slate-800 ${feed.verify_tls ? 'text-slate-500 hover:text-amber-400' : 'text-amber-400 hover:text-emerald-400'}`}
                                title={feed.verify_tls ? 'TLS verification on — click to disable (insecure)' : 'TLS verification off — click to re-enable'}
                                disabled={busy} onClick={onToggleTls}>
                                {feed.verify_tls ? <ShieldCheck className="h-3.5 w-3.5" /> : <ShieldOff className="h-3.5 w-3.5" />}
                            </Button>
                        )}
                        {canManage && (
                            <Button aria-label="Delete" variant="ghost" size="icon"
                                className="h-8 w-8 text-slate-500 hover:text-red-400 hover:bg-red-500/10" onClick={onDelete}>
                                <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                        )}
                    </div>
                </div>
                <div className="flex items-center gap-4 text-xs text-slate-500 flex-wrap pl-11">
                    <span className="flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        {feed.last_fetched_at ? <>Last success {timeAgo(feed.last_fetched_at)}</> : 'Never fetched successfully'}
                    </span>
                    <button type="button" className="flex items-center gap-1 hover:text-white" onClick={onShowItems}>
                        <Archive className="h-3 w-3" /> {feed.item_count} {pluralize(feed.item_count, 'item')}
                    </button>
                </div>
                {feed.last_error && feed.last_error_at && (
                    <div className={`ml-11 flex items-start gap-1.5 text-xs rounded-md px-2 py-1.5 ${health === 'failing' ? 'bg-red-500/10 text-red-400' : 'text-slate-500'}`}>
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-px" />
                        <span className="min-w-0" style={{ overflowWrap: 'anywhere' }}>
                            {health === 'failing' ? 'Failing since' : 'Last error'} {timeAgo(feed.last_error_at)}: {feed.last_error}
                        </span>
                    </div>
                )}
            </CardContent>
        </Card>
    );
}


// ── Retention setting ───────────────────────────────────────────

function RetentionSetting({ canEdit }: { canEdit: boolean }) {
    const { data } = useIntelSettings();
    const update = useUpdateIntelSettings();
    const [days, setDays] = useState('');
    useEffect(() => { if (data) setDays(String(data.retention_days)); }, [data]);
    if (!data) return null;
    const save = async () => {
        const n = Number(days);
        if (!Number.isInteger(n) || n < 0 || n > 3650) {
            toast.error('Enter a whole number of days from 0 to 3650');
            return;
        }
        try {
            await update.mutateAsync({ retention_days: n });
            toast.success(n ? `Retention set to ${n} days` : 'Retention turned off');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to save retention'));
        }
    };
    return (
        <Card className="border-slate-800 bg-slate-900/30">
            <CardContent className="p-4 flex items-center justify-between gap-4 flex-wrap">
                <div className="min-w-0">
                    <p className="text-sm font-medium text-white">Retention</p>
                    <p className="text-xs text-muted-foreground">
                        Delete feed items that are reviewed or dismissed, linked to nothing and without attachments,
                        this many days after review (at the next refresh). 0 keeps them forever.
                    </p>
                </div>
                {canEdit ? (
                    <div className="flex items-center gap-2">
                        <Input type="number" min={0} max={3650} value={days} onChange={e => setDays(e.target.value)}
                            className="w-24 h-8 bg-slate-800/50 border-slate-700" aria-label="Retention days" />
                        <span className="text-xs text-muted-foreground">days</span>
                        <Button size="sm" className="h-8" disabled={update.isPending || days === String(data.retention_days)} onClick={save}>
                            Save
                        </Button>
                    </div>
                ) : (
                    <span className="text-sm text-slate-300">{data.retention_days ? `${data.retention_days} days` : 'Off'}</span>
                )}
            </CardContent>
        </Card>
    );
}
