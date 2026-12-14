/**
 * stats/page.tsx — Operations Analytics Dashboard
 *
 * Comprehensive analytics page with five tabs and a configurable
 * time-range selector (7d / 30d / 90d / 6mo / custom date range).
 * Optionally scopes all queries to the currently-selected engagement, and
 * the engagement-scoped ones to a client (and its sub-clients) picked from
 * the clients the user can see.
 *
 * **Overview tab** — KPI strip (total findings, active engagements,
 * avg CVSS, team members), findings discovery timeline (area chart),
 * severity distribution (donut), engagement pipeline (horizontal bar).
 *
 * **Findings tab** — Finding status breakdown (donut), severity bar
 * chart, findings by category (horizontal bar), avg CVSS by engagement
 * (dual-axis bar).
 *
 * **Engagements tab** — Avg duration, engagement count, test-case
 * execution rate, cleanup items KPIs. Type pie, client bar, test-case
 * coverage progress bars, cleanup status donut, findings-per-engagement
 * bar.
 *
 * **Clients tab** — Client performance table (engagements, findings,
 * severity split, avg CVSS, avg duration, types), stacked severity bar,
 * engagement volume bar.
 *
 * **Operators tab** — Top contributors bar, operator performance table
 * (avatar, findings, severity split, engagements, test cases, last
 * active), stacked severity per operator bar.
 *
 * **Click-through.** A number links to the list it counts when that list's
 * filters reproduce it exactly (lib/list-filters, ui/count-link): the
 * page's range is whole UTC days, as the list's created_after /
 * created_before are; bars and slices take a click, with a hidden row of
 * keyboard links (ChartSliceLinks).
 *
 * Recharts: `BarChart`, `PieChart`, `AreaChart`, `RadialBarChart`.
 * Helpers: `StatCard`, `LoadingPlaceholder`, `EmptyState`.
 * Colour maps: `SEVERITY_COLORS`, the configured finding status colours, `ENGAGEMENT_STATUS_HEX`,
 * `CLEANUP_STATUS_HEX`, `ACCENT_COLORS`.
 */
'use client';

import { listFilterHref, type FindingFilters, type TestCaseFilters } from '@/lib/list-filters';
import { ChartSliceLinks, CountLink, sliceProps, useCanLinkCounts, type SliceLink } from '@/components/ui/count-link';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useRouter } from 'next/navigation';
import { Spinner } from '@/components/ui/spinner';
import { useDetectionResults } from '@/lib/hooks/use-detection-results';
import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';
import { useState, useMemo } from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { parseUTCDate, parseDateOnly } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useClients } from '@/lib/hooks/use-clients';
import {
    useOverviewStats,
    useFindingsTimeline,
    useSeverityDistribution,
    useUserActivity,
    useEngagementStatus,
    useFindingsByCategory,
    useFindingsByStatus,
    useEngagementTypeStats,
    useEngagementMetrics,
    useOperatorPerformance,
    useTestCaseStats,
    useCleanupStats,
    useStatsByClient,
    useTimeOnTask,
} from '@/lib/hooks/use-stats';
import { useEngagementContext } from '@/stores/engagement-store';
import { useEngagements } from '@/lib/hooks/use-engagements';
import {
    BarChart, Bar, PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Area,
    AreaChart, Legend, type PieLabelRenderProps,
} from 'recharts';
import { Activity, FileText, Target, Shield, Users, TrendingUp, ClipboardCheck, Trash2, Briefcase, Clock, Building2, type LucideIcon } from 'lucide-react';
import { AuthedImg } from '@/lib/hooks/use-authed-image';
import { SEVERITY_HEX as SEVERITY_COLORS } from '@/lib/severity';
import { ENGAGEMENT_PIPELINE, ENGAGEMENT_STATUS_HEX } from '@/lib/engagement-status';
import { CLEANUP_STATUS_HEX } from '@/lib/cleanup-status';
import { EmptyState } from '@/components/ui/empty-state';
import { QueryError } from '@/components/ui/query-error';
import { ACCENT_COLORS, TOOLTIP_STYLE } from '@/components/dashboard/chart-style';
import { formatDayMonth } from '@/lib/dates';

type TimeRange = '7d' | '30d' | '90d' | '180d' | 'custom';


/** Cap for growing chart datasets on this page. Recharts silently
 *  degrades once bars overlap or labels collide; keeping a hard cap
 *  means the visual stays readable at 20 clients / 200 clients /
 *  2000 clients. If you need more, drill into the underlying resource
 *  list page, not the summary chart. */
const TOP_N = 20;

/** Sort by a numeric key desc, then take the top N. Bounded rendering
 *  helper used by every unbounded chart on this page. */
function topN<T>(rows: T[] | undefined | null, key: keyof T, n: number = TOP_N): T[] {
    if (!rows || rows.length === 0) return [];
    return [...rows]
        .sort((a, b) => (Number(b[key]) || 0) - (Number(a[key]) || 0))
        .slice(0, n);
}

/** A UTC calendar day (YYYY-MM-DD): the stats ranges and the list
 *  created_after / created_before filters both count whole UTC days. */
function utcDay(d: Date): string {
    return d.toISOString().slice(0, 10);
}

/** The keyboard links of a chart's rows that link. */
function sliceLinks<T>(rows: T[], label: (r: T) => string, count: (r: T) => unknown, hrefOf: (r: T) => string | null): SliceLink[] {
    return rows.flatMap((r, i) => {
        const href = hrefOf(r);
        return href ? [{ key: `${i}-${href}`, label: label(r), count: count(r), href }] : [];
    });
}

/** A Pie label "<row[field]>: <percent>%". Recharts spreads each data row
 *  into the label props, so the row's own fields are read off them. */
function pieLabel(field: string) {
    return (props: PieLabelRenderProps) =>
        `${(props as unknown as Record<string, unknown>)[field]}: ${(Number(props.percent) * 100).toFixed(0)}%`;
}

function LoadingPlaceholder({ height = 300 }: { height?: number }) {
    return <div className="flex items-center justify-center" style={{ height }}><Spinner size="lg" label="Loading" className="text-primary" /></div>;
}

/** A chart / table whose request failed: the error and a Retry, in the
 *  space the chart would take, instead of "No data available". */
function SectionError({ query, height = 300 }: { query: { error: unknown; refetch: () => unknown }; height?: number }) {
    return (
        <div className="flex items-center justify-center" style={{ minHeight: height }}>
            <QueryError compact title="Couldn't load this data" error={query.error} onRetry={() => { void query.refetch(); }} />
        </div>
    );
}


// ─── Stat card helper ───
function StatCard({ title, value, subtitle, icon: Icon, color, bgColor, href }: {
    title: string; value: string | number; subtitle?: string;
    icon: LucideIcon; color: string; bgColor: string;
    /** The list this number counts, when a list filter reproduces it exactly. */
    href?: string | null;
}) {
    return (
        <div className="relative overflow-hidden rounded-xl border border-slate-800 bg-slate-900/60 backdrop-blur-md p-4">
            <div className="flex items-center justify-between">
                <div>
                    <p className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">{title}</p>
                    <p className="text-2xl font-black text-white mt-1">
                        <CountLink href={typeof value === 'number' ? href : null} title={`Open ${title.toLowerCase()} in the list`}>{value}</CountLink>
                    </p>
                    {subtitle && <p className="text-[10px] text-slate-600 mt-0.5">{subtitle}</p>}
                </div>
                <div className={`h-10 w-10 rounded-lg ${bgColor} flex items-center justify-center`}>
                    <Icon className={`h-5 w-5 ${color}`} />
                </div>
            </div>
        </div>
    );
}

/**
 * AnalyticsOverview — the original rich Recharts stats view (Overview /
 * Findings / Engagements / Clients / Operators sub-tabs). Rendered as the
 * pinned first tab of the tabbed /stats page; the outer DashboardLayout and
 * top-level tab bar are provided by stats/page.tsx.
 */
export default function AnalyticsOverview() {
    const { selectedEngagementId } = useEngagementContext();
    const { data: engagements } = useEngagements();
    const [timeRange, setTimeRange] = useState<TimeRange>('30d');
    const [customStartDate, setCustomStartDate] = useState('');
    const [customEndDate, setCustomEndDate] = useState('');
    const [appliedCustomDates, setAppliedCustomDates] = useState<{ start: string; end: string } | null>(null);
    // '' = every client. The list is the clients this user can see.
    const [clientFilter, setClientFilter] = useState('');
    const { data: clients } = useClients();
    const clientId = clientFilter || undefined;
    const selectedClient = clients?.find(c => c.id === clientId);

    const engagementId = selectedEngagementId && selectedEngagementId !== 'global' ? selectedEngagementId : undefined;
    const selectedEngagement = engagements?.find(e => e.id === engagementId);
    // /stats/overview isn't date-ranged, so its finding total maps onto the
    // findings list (same engagement / client scope; see ui/count-link).
    // The date-ranged charts add the range (see the hrefs below).
    const canLink = useCanLinkCounts(engagementId);
    const findingsHref = canLink ? listFilterHref('findings', {
        engagement_id: engagementId ? [engagementId] : [],
        client_id: clientId ? [clientId] : [],
    }) : null;
    const router = useRouter();
    // The endpoints with no engagement / client parameter (engagement
    // metrics and types, clients, operators) count every engagement the
    // caller's stats scope covers: they link only for someone whose list
    // scope is the same (see ui/count-link).
    const canLinkUnscoped = useCanLinkCounts(null);
    // Those engagement charts count PROPOSED engagements too, which the
    // engagements list shows only with include_proposed (view_all_engagements).
    const canListProposed = useGlobalPermission('view_all_engagements');

    // Memoize query params
    const queryParams = useMemo(() => {
        if (timeRange === 'custom' && appliedCustomDates) {
            return { startDate: appliedCustomDates.start, endDate: appliedCustomDates.end, engagementId, clientId };
        }
        const daysMap = { '7d': 7, '30d': 30, '90d': 90, '180d': 180, custom: 30 };
        return { days: daysMap[timeRange], engagementId, clientId };
    }, [timeRange, appliedCustomDates, engagementId, clientId]);

    // Whole UTC days, the end day included (a bare end date counts its
    // whole day on the backend), so a number matches the list filtered on
    // created_after / created_before with the same two days.
    const dateRangeParams = useMemo(() => {
        if (timeRange === 'custom' && appliedCustomDates) {
            return { startDate: appliedCustomDates.start, endDate: appliedCustomDates.end, engagementId, clientId };
        }
        const daysMap = { '7d': 7, '30d': 30, '90d': 90, '180d': 180, custom: 30 };
        const end = new Date();
        const start = new Date(end.getTime() - daysMap[timeRange] * 86_400_000);
        return { startDate: utcDay(start), endDate: utcDay(end), engagementId, clientId };
    }, [timeRange, appliedCustomDates, engagementId, clientId]);

    // The endpoints with no engagement / client scope get the range alone.
    const rangeOnly = useMemo(
        () => ({ startDate: dateRangeParams.startDate, endDate: dateRangeParams.endDate }),
        [dateRangeParams.startDate, dateRangeParams.endDate],
    );

    // ─── Click-through hrefs (null: no list filter reproduces the number) ───
    // Every date-ranged chart counts records created in the page's range.
    const created = { created_after: dateRangeParams.startDate, created_before: dateRangeParams.endDate };
    const scoped = { engagement_id: engagementId ? [engagementId] : [], client_id: clientId ? [clientId] : [] };
    /** Findings in the page's engagement / client scope and range: severity,
     *  status and category charts count every status, as the list does. */
    const findingHref = (f: Partial<FindingFilters>) =>
        canLink ? listFilterHref('findings', { ...scoped, ...created, ...f }) : null;
    /** Test cases in the page's scope and range (testcase-stats counts by
     *  created_at, every test case, executed or not). */
    const testcaseHref = (f: Partial<TestCaseFilters>) =>
        canLink ? listFilterHref('testcases', { ...scoped, ...created, ...f }) : null;
    /** Engagement Pipeline: engagements created in the range, in the client
     *  scope. Not with one engagement picked (it's a single row), and the
     *  PROPOSED bar only for those who may list proposed engagements. */
    const pipelineHref = (status: string) => {
        if (!canLink || engagementId || (status === ENGAGEMENT_PIPELINE && !canListProposed)) return null;
        return listFilterHref('engagements', {
            status: [status], client_id: clientId ? [clientId] : [], ...created,
            include_proposed: status === ENGAGEMENT_PIPELINE ? 'true' : 'false',
        });
    };
    /** Engagements by Type / by Client: every engagement created in the
     *  range, PROPOSED included, across all clients. */
    const engagementTypeHref = (type: string | null) => canLinkUnscoped && canListProposed && type
        ? listFilterHref('engagements', { type: [type], ...created, include_proposed: 'true' }) : null;
    const engagementClientHref = (cid: string | null) => canLinkUnscoped && canListProposed && cid
        ? listFilterHref('engagements', { client_id: [cid], include_descendants: 'false', ...created, include_proposed: 'true' }) : null;
    /** Findings per Engagement / Avg CVSS by Engagement: every finding of an
     *  engagement (the range picks the engagements, by their created_at). */
    const engagementFindingsHref = (id: string | null) =>
        id ? listFilterHref('findings', { engagement_id: [id] }) : null;
    /** Client Performance: findings created in the range on that client's
     *  own engagements (the row doesn't fold in sub-clients). */
    const clientFindingsHref = (cid: string | null, severity?: string) => canLinkUnscoped && cid
        ? listFilterHref('findings', { client_id: [cid], include_descendants: 'false', ...created, ...(severity ? { severity: [severity] } : {}) })
        : null;
    /** Operator Performance: findings that user created in the range. */
    const operatorFindingsHref = (uid: string | null, severity?: string) => canLinkUnscoped && uid
        ? listFilterHref('findings', { created_by_id: [uid], ...created, ...(severity ? { severity: [severity] } : {}) })
        : null;
    const severityHref = (sev: string) => findingHref({ severity: [sev] });
    const categoryHref = (cat: string | null) =>
        // "Uncategorized" also holds the findings with no category.
        cat && cat !== 'Uncategorized' ? findingHref({ category: [cat] }) : null;

    // ─── Data hooks ───
    const overviewQ = useOverviewStats(engagementId, clientId);
    const { data: overview, isLoading: overviewLoading } = overviewQ;
    const timelineQ = useFindingsTimeline(queryParams);
    const { data: timeline, isLoading: timelineLoading } = timelineQ;
    const severityQ = useSeverityDistribution(dateRangeParams);
    const { data: severity, isLoading: severityLoading } = severityQ;
    const activityQ = useUserActivity(dateRangeParams);
    const { data: activity, isLoading: activityLoading } = activityQ;
    const engStatusQ = useEngagementStatus(dateRangeParams);
    const { data: engagementStatus, isLoading: engStatusLoading } = engStatusQ;
    const catQ = useFindingsByCategory(dateRangeParams);
    const { data: findingsByCategory, isLoading: catLoading } = catQ;
    const fStatusQ = useFindingsByStatus(dateRangeParams);
    const { data: findingsByStatus, isLoading: fStatusLoading } = fStatusQ;
    const findingStatuses = useFindingStatuses();
    const statusSlices = (findingsByStatus?.statuses || []).map(e => ({ ...e, key: e.status, status: findingStatuses.label(e.status) }));
    const typesQ = useEngagementTypeStats(rangeOnly);
    const { data: engTypes, isLoading: typesLoading } = typesQ;
    const metricsQ = useEngagementMetrics(rangeOnly);
    const { data: engMetrics, isLoading: metricsLoading } = metricsQ;
    const opsQ = useOperatorPerformance(rangeOnly);
    const { data: operators, isLoading: opsLoading } = opsQ;
    const tcQ = useTestCaseStats(dateRangeParams);
    const { data: tcStats, isLoading: tcLoading } = tcQ;
    const detection = useDetectionResults();
    const cleanupQ = useCleanupStats(dateRangeParams);
    const { data: cleanupStats, isLoading: cleanupLoading } = cleanupQ;
    const clientsQ = useStatsByClient(rangeOnly);
    const { data: clientStats, isLoading: clientsLoading } = clientsQ;
    const totQ = useTimeOnTask(engagementId, queryParams.days, clientId);
    const { data: timeOnTask, isLoading: totLoading } = totQ;

    const handleCustomDateApply = () => {
        // The picked days as they are (UTC days, end day included).
        if (customStartDate && customEndDate) {
            setAppliedCustomDates({ start: customStartDate, end: customEndDate });
        }
    };

    const timeRangeOptions = [
        { value: '7d' as TimeRange, label: '7 Days' },
        { value: '30d' as TimeRange, label: '30 Days' },
        { value: '90d' as TimeRange, label: '90 Days' },
        { value: '180d' as TimeRange, label: '6 Months' },
        { value: 'custom' as TimeRange, label: 'Custom' },
    ];

    return (
            <div className="space-y-6">
                {/* Scope note + date controls (the page title/tab bar is the
                    shell's responsibility). */}
                <div className="flex items-center justify-between gap-3 flex-wrap">
                    <div className="flex items-center gap-3 flex-wrap">
                        <Select value={clientFilter || 'all'} onValueChange={v => setClientFilter(v === 'all' ? '' : v)}>
                            <SelectTrigger className="h-8 w-56 text-xs" aria-label="Client">
                                <Building2 className="h-3.5 w-3.5 mr-1.5 text-muted-foreground" />
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="all">All clients</SelectItem>
                                {(clients ?? []).map(c => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
                            </SelectContent>
                        </Select>
                        {selectedEngagement && (
                            <p className="text-slate-400 text-sm">
                                Scoped to <span className="text-white font-medium">{selectedEngagement.name}</span> · {selectedEngagement.client_name}
                            </p>
                        )}
                        {selectedClient && (
                            <p className="text-muted-foreground text-xs">
                                Findings, engagements, test cases and cleanup for {selectedClient.name} and its sub-clients.
                                Engagement types and durations, Clients and Operators stay across all clients.
                            </p>
                        )}
                    </div>

                    {/* Date Controls */}
                    <div className="flex items-center gap-1.5">
                        {timeRangeOptions.map(opt => (
                            <Button
                                key={opt.value} size="sm" variant={timeRange === opt.value ? 'default' : 'outline'}
                                onClick={() => setTimeRange(opt.value)}
                                className={timeRange === opt.value
                                    ? 'bg-primary hover:bg-primary/90 h-8 text-xs'
                                    : 'border-slate-700 text-slate-400 hover:bg-slate-800 h-8 text-xs'}
                            >
                                {opt.label}
                            </Button>
                        ))}
                    </div>
                </div>

                {/* Custom date picker */}
                {timeRange === 'custom' && (
                    <div className="flex gap-3 items-end">
                        <div className="space-y-1">
                            <Label className="text-slate-400 text-xs">Start</Label>
                            <Input type="date" value={customStartDate} onChange={e => setCustomStartDate(e.target.value)}
                                className="bg-slate-800 border-slate-700 text-white h-8 text-xs w-40" />
                        </div>
                        <div className="space-y-1">
                            <Label className="text-slate-400 text-xs">End</Label>
                            <Input type="date" value={customEndDate} onChange={e => setCustomEndDate(e.target.value)}
                                className="bg-slate-800 border-slate-700 text-white h-8 text-xs w-40" />
                        </div>
                        <Button size="sm" onClick={handleCustomDateApply} disabled={!customStartDate || !customEndDate}
                            className="bg-primary hover:bg-primary/90 h-8">Apply</Button>
                    </div>
                )}

                {/* Tabs */}
                <Tabs defaultValue="overview" className="space-y-6">
                    <TabsList className="bg-slate-900 border border-slate-800 p-1">
                        <TabsTrigger value="overview" className="data-[state=active]:bg-primary/15 data-[state=active]:text-primary text-slate-400 hover:text-slate-200">
                            <Activity className="h-4 w-4 mr-1.5" /> Overview
                        </TabsTrigger>
                        <TabsTrigger value="findings" className="data-[state=active]:bg-primary/15 data-[state=active]:text-primary text-slate-400 hover:text-slate-200">
                            <FileText className="h-4 w-4 mr-1.5" /> Findings
                        </TabsTrigger>
                        <TabsTrigger value="engagements" className="data-[state=active]:bg-primary/15 data-[state=active]:text-primary text-slate-400 hover:text-slate-200">
                            <Briefcase className="h-4 w-4 mr-1.5" /> Engagements
                        </TabsTrigger>
                        <TabsTrigger value="clients" className="data-[state=active]:bg-primary/15 data-[state=active]:text-primary text-slate-400 hover:text-slate-200">
                            <Building2 className="h-4 w-4 mr-1.5" /> Clients
                        </TabsTrigger>
                        <TabsTrigger value="operators" className="data-[state=active]:bg-primary/15 data-[state=active]:text-primary text-slate-400 hover:text-slate-200">
                            <Users className="h-4 w-4 mr-1.5" /> Operators
                        </TabsTrigger>
                    </TabsList>

                    {/* ═══════════ OVERVIEW TAB ═══════════ */}
                    <TabsContent value="overview" className="space-y-6">
                        {/* KPI Cards */}
                        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                            <StatCard title="Total Findings" href={findingsHref} value={overviewQ.isError ? '—' : overviewLoading ? '...' : overview?.total_findings || 0}
                                subtitle={`${overview?.critical_findings || 0} critical`}
                                icon={FileText} color="text-blue-400" bgColor="bg-blue-500/10" />
                            <StatCard title="Active Engagements" value={overviewQ.isError ? '—' : overviewLoading ? '...' : overview?.active_engagements || 0}
                                subtitle={`${overview?.total_engagements || 0} total`}
                                icon={Target} color="text-purple-400" bgColor="bg-purple-500/10" />
                            <StatCard title="Avg CVSS" value={overviewQ.isError ? '—' : overviewLoading ? '...' : overview?.avg_cvss || 0}
                                subtitle="across all findings"
                                icon={Shield} color="text-red-400" bgColor="bg-red-500/10" />
                            <StatCard title="Team Members" value={overviewQ.isError ? '—' : overviewLoading ? '...' : overview?.total_users || 0}
                                subtitle={`${overview?.active_users || 0} active (30d)`}
                                icon={Users} color="text-green-400" bgColor="bg-green-500/10" />
                        </div>

                        {/* Findings timeline */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm flex items-center gap-2">
                                    <TrendingUp className="h-4 w-4 text-blue-500" /> Findings Discovery Timeline
                                </CardTitle>
                            </CardHeader>
                            <CardContent>
                                {timelineQ.isError ? <SectionError query={timelineQ} /> : timelineLoading ? <LoadingPlaceholder /> : (
                                    <ResponsiveContainer width="100%" height={300}>
                                        <AreaChart data={timeline?.timeline || []}>
                                            <defs>
                                                <linearGradient id="colorCount" x1="0" y1="0" x2="0" y2="1">
                                                    <stop offset="5%" stopColor={ACCENT_COLORS[0]} stopOpacity={0.3} />
                                                    <stop offset="95%" stopColor={ACCENT_COLORS[0]} stopOpacity={0} />
                                                </linearGradient>
                                            </defs>
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis dataKey="date" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }}
                                                tickFormatter={v => formatDayMonth(parseDateOnly(String(v).slice(0, 10)))} />
                                            <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                            <Tooltip {...TOOLTIP_STYLE} labelFormatter={v => parseDateOnly(String(v).slice(0, 10)).toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })} />
                                            <Area type="monotone" dataKey="count" stroke={ACCENT_COLORS[0]} strokeWidth={2} fill="url(#colorCount)" dot={{ fill: ACCENT_COLORS[0], r: 3 }} activeDot={{ r: 5 }} />
                                        </AreaChart>
                                    </ResponsiveContainer>
                                )}
                            </CardContent>
                        </Card>

                        {/* Severity + Engagement Status Row */}
                        <div className="grid gap-6 lg:grid-cols-2">
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Severity Distribution</CardTitle>
                                </CardHeader>
                                <CardContent>
                                    {severityQ.isError ? <SectionError query={severityQ} /> : severityLoading ? <LoadingPlaceholder /> : (
                                        <ResponsiveContainer width="100%" height={260}>
                                            <PieChart>
                                                <Pie data={severity?.distribution || []} cx="50%" cy="50%" innerRadius={55} outerRadius={95}
                                                    labelLine={false} label={pieLabel('severity')}
                                                    dataKey="count" paddingAngle={2}>
                                                    {severity?.distribution.map((e, i) => (
                                                        <Cell key={i} fill={SEVERITY_COLORS[e.severity] || '#64748b'}
                                                            {...sliceProps(severityHref(e.severity), router)} />
                                                    ))}
                                                </Pie>
                                                <Tooltip {...TOOLTIP_STYLE} />
                                            </PieChart>
                                        </ResponsiveContainer>
                                    )}
                                    <ChartSliceLinks items={sliceLinks(severity?.distribution ?? [], (e) => e.severity, (e) => e.count, (e) => severityHref(e.severity))} />
                                </CardContent>
                            </Card>
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Engagement Pipeline</CardTitle>
                                </CardHeader>
                                <CardContent>
                                    {engStatusQ.isError ? <SectionError query={engStatusQ} /> : engStatusLoading ? <LoadingPlaceholder /> : (
                                        <ResponsiveContainer width="100%" height={260}>
                                            <BarChart data={engagementStatus?.distribution || []} layout="vertical">
                                                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                                <XAxis type="number" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                                                <YAxis type="category" dataKey="status" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} width={100} />
                                                <Tooltip {...TOOLTIP_STYLE} />
                                                <Bar dataKey="count" radius={[0, 6, 6, 0]}>
                                                    {engagementStatus?.distribution.map((e, i) => (
                                                        <Cell key={i} fill={ENGAGEMENT_STATUS_HEX[e.status] || ACCENT_COLORS[0]}
                                                            {...sliceProps(pipelineHref(e.status), router)} />
                                                    ))}
                                                </Bar>
                                            </BarChart>
                                        </ResponsiveContainer>
                                    )}
                                    <ChartSliceLinks label="Open the engagements behind a bar"
                                        items={sliceLinks(engagementStatus?.distribution ?? [], (e) => e.status, (e) => e.count, (e) => pipelineHref(e.status))} />
                                </CardContent>
                            </Card>
                        </div>
                    </TabsContent>

                    {/* ═══════════ FINDINGS TAB ═══════════ */}
                    <TabsContent value="findings" className="space-y-6">
                        {/* Status + Severity Row */}
                        <div className="grid gap-6 lg:grid-cols-2">
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Finding Status Breakdown</CardTitle>
                                    <CardDescription>Current status of all findings</CardDescription>
                                </CardHeader>
                                <CardContent>
                                    {fStatusQ.isError ? <SectionError query={fStatusQ} /> : fStatusLoading ? <LoadingPlaceholder /> : (
                                        <ResponsiveContainer width="100%" height={280}>
                                            <PieChart>
                                                <Pie data={statusSlices} nameKey="status" cx="50%" cy="50%" innerRadius={50} outerRadius={90}
                                                    labelLine={false} label={pieLabel('status')}
                                                    dataKey="count" paddingAngle={2}>
                                                    {statusSlices.map((e, i) => (
                                                        <Cell key={i} fill={findingStatuses.color(e.key)}
                                                            {...sliceProps(findingHref({ status: [e.key] }), router)} />
                                                    ))}
                                                </Pie>
                                                <Tooltip {...TOOLTIP_STYLE} />
                                            </PieChart>
                                        </ResponsiveContainer>
                                    )}
                                    <ChartSliceLinks items={sliceLinks(statusSlices, (e) => e.status, (e) => e.count, (e) => findingHref({ status: [e.key] }))} />
                                </CardContent>
                            </Card>
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Severity Distribution</CardTitle>
                                    <CardDescription>Breakdown by severity level</CardDescription>
                                </CardHeader>
                                <CardContent>
                                    {severityQ.isError ? <SectionError query={severityQ} /> : severityLoading ? <LoadingPlaceholder /> : (
                                        <ResponsiveContainer width="100%" height={280}>
                                            <BarChart data={severity?.distribution || []}>
                                                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                                <XAxis dataKey="severity" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                                                <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                                <Tooltip {...TOOLTIP_STYLE} />
                                                <Bar dataKey="count" radius={[6, 6, 0, 0]}>
                                                    {severity?.distribution.map((e, i) => (
                                                        <Cell key={i} fill={SEVERITY_COLORS[e.severity] || '#64748b'}
                                                            {...sliceProps(severityHref(e.severity), router)} />
                                                    ))}
                                                </Bar>
                                            </BarChart>
                                        </ResponsiveContainer>
                                    )}
                                    <ChartSliceLinks items={sliceLinks(severity?.distribution ?? [], (e) => e.severity, (e) => e.count, (e) => severityHref(e.severity))} />
                                </CardContent>
                            </Card>
                        </div>

                        {/* Category Chart */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Findings by Category</CardTitle>
                                <CardDescription>Top vulnerability categories</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {catQ.isError ? <SectionError query={catQ} /> : catLoading ? <LoadingPlaceholder /> : (findingsByCategory?.categories?.length ?? 0) === 0 ? <EmptyState title="No data available" /> : (() => {
                                    const rows = topN(findingsByCategory?.categories, 'count');
                                    return (
                                    <>
                                    <ResponsiveContainer width="100%" height={Math.min(700, Math.max(200, rows.length * 35))}>
                                        <BarChart data={rows} layout="vertical">
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis type="number" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                                            <YAxis type="category" dataKey="category" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} width={160} />
                                            <Tooltip {...TOOLTIP_STYLE} />
                                            <Bar dataKey="count" fill={ACCENT_COLORS[0]} radius={[0, 6, 6, 0]}>
                                                {rows.map((e, i) => (
                                                    <Cell key={i} fill={ACCENT_COLORS[0]} {...sliceProps(categoryHref(e.category), router)} />
                                                ))}
                                            </Bar>
                                        </BarChart>
                                    </ResponsiveContainer>
                                    <ChartSliceLinks items={sliceLinks(rows, (e) => e.category, (e) => e.count, (e) => categoryHref(e.category))} />
                                    </>
                                    );
                                })()}
                            </CardContent>
                        </Card>

                        {/* Avg CVSS per Engagement */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Avg CVSS by Engagement</CardTitle>
                                <CardDescription>Average CVSS score and finding count per engagement</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {metricsQ.isError ? <SectionError query={metricsQ} /> : metricsLoading ? <LoadingPlaceholder /> : (engMetrics?.per_engagement?.length ?? 0) === 0 ? <EmptyState title="No data available" /> : (() => {
                                    const rows = topN(engMetrics?.per_engagement, 'findings_count');
                                    return (
                                    <>
                                    <ResponsiveContainer width="100%" height={300}>
                                        <BarChart data={rows}>
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis dataKey="engagement" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 9 }} interval={0} angle={-20} textAnchor="end" height={60} />
                                            <YAxis yAxisId="left" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                            <YAxis yAxisId="right" orientation="right" stroke="#94a3b8" tick={{ fill: '#f59e0b', fontSize: 10 }} domain={[0, 10]} />
                                            <Tooltip {...TOOLTIP_STYLE} />
                                            <Bar yAxisId="left" dataKey="findings_count" fill={ACCENT_COLORS[0]} radius={[6, 6, 0, 0]} name="Findings">
                                                {rows.map((e, i) => (
                                                    <Cell key={i} fill={ACCENT_COLORS[0]} {...sliceProps(engagementFindingsHref(e.engagement_id), router)} />
                                                ))}
                                            </Bar>
                                            <Bar yAxisId="right" dataKey="avg_cvss" fill="#f59e0b" radius={[6, 6, 0, 0]} name="Avg CVSS">
                                                {rows.map((e, i) => (
                                                    <Cell key={i} fill="#f59e0b" {...sliceProps(engagementFindingsHref(e.engagement_id), router)} />
                                                ))}
                                            </Bar>
                                        </BarChart>
                                    </ResponsiveContainer>
                                    <ChartSliceLinks label="Open an engagement's findings"
                                        items={sliceLinks(rows, (e) => e.engagement ?? '—', (e) => e.findings_count, (e) => engagementFindingsHref(e.engagement_id))} />
                                    </>
                                    );
                                })()}
                            </CardContent>
                        </Card>
                    </TabsContent>

                    {/* ═══════════ ENGAGEMENTS TAB ═══════════ */}
                    <TabsContent value="engagements" className="space-y-6">
                        {/* KPI Row */}
                        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                            <StatCard title="Avg Duration" value={metricsQ.isError ? '—' : metricsLoading ? '...' : `${engMetrics?.avg_duration_days || 0}d`}
                                subtitle="start to end" icon={Clock} color="text-blue-400" bgColor="bg-blue-500/10" />
                            <StatCard title="Total Engagements" value={overviewQ.isError ? '—' : overviewLoading ? '...' : overview?.total_engagements || 0}
                                subtitle={`${overview?.active_engagements || 0} active`} icon={Target} color="text-purple-400" bgColor="bg-purple-500/10" />
                            <StatCard title="Test Case Exec Rate" value={tcQ.isError ? '—' : tcLoading ? '...' : `${tcStats?.execution_rate || 0}%`}
                                subtitle={`${tcStats?.executed || 0} of ${tcStats?.total || 0} executed`}
                                icon={ClipboardCheck} color="text-cyan-400" bgColor="bg-cyan-500/10" />
                            <StatCard title="Cleanup Items" value={cleanupQ.isError ? '—' : cleanupLoading ? '...' : cleanupStats?.total || 0}
                                icon={Trash2} color="text-amber-400" bgColor="bg-amber-500/10" />
                        </div>

                        {/* Type + Client Row */}
                        <div className="grid gap-6 lg:grid-cols-2">
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Engagements by Type</CardTitle>
                                </CardHeader>
                                <CardContent>
                                    {typesQ.isError ? <SectionError query={typesQ} height={250} /> : typesLoading ? <LoadingPlaceholder height={250} /> : (
                                        <ResponsiveContainer width="100%" height={250}>
                                            <PieChart>
                                                <Pie data={engTypes?.types || []} cx="50%" cy="45%" innerRadius={50} outerRadius={90}
                                                    dataKey="count" nameKey="type" paddingAngle={2}>
                                                    {engTypes?.types.map((t, i) => <Cell key={i} fill={ACCENT_COLORS[i % ACCENT_COLORS.length]}
                                                        {...sliceProps(engagementTypeHref(t.type), router)} />)}
                                                </Pie>
                                                <Tooltip {...TOOLTIP_STYLE} />
                                                <Legend verticalAlign="bottom" iconType="circle" iconSize={8}
                                                    formatter={(value: string) => <span className="text-slate-300 text-xs">{value}</span>} />
                                            </PieChart>
                                        </ResponsiveContainer>
                                    )}
                                    <ChartSliceLinks label="Open the engagements behind a slice"
                                        items={sliceLinks(engTypes?.types ?? [], (t) => t.type, (t) => t.count, (t) => engagementTypeHref(t.type))} />
                                </CardContent>
                            </Card>
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Engagements by Client</CardTitle>
                                </CardHeader>
                                <CardContent>
                                    {metricsQ.isError ? <SectionError query={metricsQ} height={250} /> : metricsLoading ? <LoadingPlaceholder height={250} /> : (() => {
                                        const rows = topN(engMetrics?.by_client, 'count');
                                        return (
                                        <>
                                        <ResponsiveContainer width="100%" height={250}>
                                            <BarChart data={rows} layout="vertical">
                                                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                                <XAxis type="number" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                                <YAxis type="category" dataKey="client" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} width={120} />
                                                <Tooltip {...TOOLTIP_STYLE} />
                                                <Bar dataKey="count" fill="#8b5cf6" radius={[0, 6, 6, 0]}>
                                                    {rows.map((r, i) => (
                                                        <Cell key={i} fill="#8b5cf6" {...sliceProps(engagementClientHref(r.client_id), router)} />
                                                    ))}
                                                </Bar>
                                            </BarChart>
                                        </ResponsiveContainer>
                                        <ChartSliceLinks label="Open a client's engagements"
                                            items={sliceLinks(rows, (r) => r.client ?? '—', (r) => r.count, (r) => engagementClientHref(r.client_id))} />
                                        </>
                                        );
                                    })()}
                                </CardContent>
                            </Card>
                        </div>

                        {/* Effort / Time on Task */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Effort — Time on Task</CardTitle>
                                <CardDescription className="text-xs">
                                    Estimated active time per work type, from real editing activity. Aggregated and anonymised — never per-person.
                                </CardDescription>
                            </CardHeader>
                            <CardContent>
                                {totQ.isError ? (
                                    <SectionError query={totQ} height={120} />
                                ) : totLoading ? (
                                    <LoadingPlaceholder height={120} />
                                ) : !timeOnTask || timeOnTask.by_resource_type.length === 0 ? (
                                    <EmptyState title="No activity recorded yet for this period." />
                                ) : (() => {
                                    const rows = [...timeOnTask.by_resource_type].sort((a, b) => b.total_minutes - a.total_minutes);
                                    const max = Math.max(...rows.map(r => r.total_minutes), 1);
                                    const fmt = (m: number) => m >= 60 ? `${(m / 60).toFixed(1)}h` : `${Math.round(m)}m`;
                                    const label: Record<string, string> = { finding: 'Findings', testcase: 'Test Cases', asset: 'Assets', note: 'Notes' };
                                    return (
                                        <div className="space-y-3">
                                            {rows.map((r) => (
                                                <div key={r.resource_type}>
                                                    <div className="flex items-center justify-between text-xs mb-1">
                                                        <span className="text-slate-300 font-medium">{label[r.resource_type] || r.resource_type}</span>
                                                        <span className="text-slate-400">{fmt(r.total_minutes)}
                                                            <span className="text-slate-600 ml-2">{r.contributors} {r.contributors === 1 ? 'contributor' : 'contributors'} · {r.sessions} sessions</span>
                                                        </span>
                                                    </div>
                                                    <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                                                        <div className="h-full rounded-full bg-indigo-500/70" style={{ width: `${Math.max(3, (r.total_minutes / max) * 100)}%` }} />
                                                    </div>
                                                </div>
                                            ))}
                                            <div className="pt-1 text-[11px] text-slate-500">
                                                ~{fmt(timeOnTask.total_minutes)} total over the last {timeOnTask.days} days · estimated from active-editing sessions.
                                            </div>
                                        </div>
                                    );
                                })()}
                            </CardContent>
                        </Card>

                        {/* Blue-team detection (configured results, in their colours) */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <div className="flex items-center justify-between gap-2">
                                    <CardTitle className="text-white text-sm">Blue Team Detection</CardTitle>
                                    {!tcLoading && (tcStats?.assessed ?? 0) > 0 && (
                                        <span className="text-xs text-muted-foreground">
                                            <span className="text-slate-200 font-semibold">{tcStats?.detection_rate ?? 0}%</span> detected
                                            {' '}· {tcStats?.assessed} of {tcStats?.total} assessed
                                        </span>
                                    )}
                                </div>
                            </CardHeader>
                            <CardContent>
                                {tcQ.isError ? <SectionError query={tcQ} /> : tcLoading ? <LoadingPlaceholder /> : (tcStats?.assessed ?? 0) === 0 ? (
                                    <EmptyState title="No detection verdicts recorded yet" />
                                ) : (
                                    <div className="space-y-3">
                                        <div className="h-3 bg-slate-800 rounded-full overflow-hidden flex">
                                            {tcStats?.by_detection.filter(d => d.count > 0).map(d => (
                                                <div key={d.result} className="transition-all" title={`${detection.label(d.result)}: ${d.count}`}
                                                    style={{ width: `${(d.count / Math.max(tcStats.total, 1)) * 100}%`, backgroundColor: detection.color(d.result) }} />
                                            ))}
                                        </div>
                                        <div className="flex flex-wrap gap-x-5 gap-y-1.5 text-xs">
                                            {tcStats?.by_detection.map(d => (
                                                <span key={d.result} className="flex items-center gap-1.5 text-slate-400">
                                                    <span className="h-2 w-2 rounded-full" style={{ backgroundColor: detection.color(d.result) }} />
                                                    {detection.label(d.result)}
                                                    <CountLink href={d.count > 0 ? testcaseHref({ detection: [d.result] }) : null}
                                                        title={`Open the test cases with ${detection.label(d.result)}`}
                                                        className="text-slate-200 font-medium tabular-nums">{d.count}</CountLink>
                                                </span>
                                            ))}
                                        </div>
                                    </div>
                                )}
                            </CardContent>
                        </Card>

                        {/* Test Case Coverage + Cleanup */}
                        <div className="grid gap-6 lg:grid-cols-2">
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Test Case Coverage by Category</CardTitle>
                                </CardHeader>
                                <CardContent>
                                    {tcQ.isError ? <SectionError query={tcQ} /> : tcLoading ? <LoadingPlaceholder /> : (tcStats?.by_category?.length ?? 0) === 0 ? <EmptyState title="No test cases" /> : (
                                        <div className="space-y-3 max-h-[300px] overflow-y-auto pr-2">
                                            {tcStats?.by_category.map((cat) => {
                                                return (
                                                    <div key={cat.category ?? ''} className="space-y-1.5">
                                                        <div className="flex items-center justify-between text-xs">
                                                            <span className="text-slate-300 font-medium truncate max-w-[180px]">{cat.category ?? 'Uncategorized'}</span>
                                                            {/* No list filter for "no category". */}
                                                            <span className="text-slate-500">
                                                                <CountLink href={cat.category ? testcaseHref({ category: [cat.category], result: ['passed', 'failed', 'no_result'] }) : null}
                                                                    title="Open the executed test cases of this category">{cat.executed}</CountLink>
                                                                /
                                                                <CountLink href={cat.category ? testcaseHref({ category: [cat.category] }) : null}
                                                                    title="Open the test cases of this category">{cat.total}</CountLink>
                                                                {' '}executed
                                                            </span>
                                                        </div>
                                                        <div className="h-2 bg-slate-800 rounded-full overflow-hidden flex">
                                                            <div className="bg-green-500 transition-all" style={{ width: `${(cat.successful / Math.max(cat.total, 1)) * 100}%` }} />
                                                            <div className="bg-amber-500 transition-all" style={{ width: `${((cat.executed - cat.successful) / Math.max(cat.total, 1)) * 100}%` }} />
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    )}
                                </CardContent>
                            </Card>
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-white text-sm">Cleanup Status</CardTitle>
                                </CardHeader>
                                <CardContent>
                                    {cleanupQ.isError ? <SectionError query={cleanupQ} /> : cleanupLoading ? <LoadingPlaceholder /> : (cleanupStats?.distribution?.length ?? 0) === 0 ? <EmptyState title="No cleanup artifacts" /> : (
                                        <ResponsiveContainer width="100%" height={250}>
                                            <PieChart>
                                                <Pie data={cleanupStats?.distribution || []} cx="50%" cy="50%" innerRadius={50} outerRadius={90}
                                                    labelLine={false} label={pieLabel('status')}
                                                    dataKey="count" paddingAngle={2}>
                                                    {cleanupStats?.distribution.map((e, i) => (
                                                        <Cell key={i} fill={CLEANUP_STATUS_HEX[e.status] || '#64748b'} />
                                                    ))}
                                                </Pie>
                                                <Tooltip {...TOOLTIP_STYLE} />
                                            </PieChart>
                                        </ResponsiveContainer>
                                    )}
                                </CardContent>
                            </Card>
                        </div>

                        {/* Findings per Engagement */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Findings per Engagement</CardTitle>
                            </CardHeader>
                            <CardContent>
                                {metricsQ.isError ? <SectionError query={metricsQ} /> : metricsLoading ? <LoadingPlaceholder /> : (engMetrics?.per_engagement?.length ?? 0) === 0 ? <EmptyState title="No data available" /> : (() => {
                                    const rows = topN(engMetrics?.per_engagement, 'findings_count');
                                    return (
                                    <>
                                    <ResponsiveContainer width="100%" height={300}>
                                        <BarChart data={rows}>
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis dataKey="engagement" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 9 }} interval={0} angle={-20} textAnchor="end" height={60} />
                                            <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                            <Tooltip {...TOOLTIP_STYLE} />
                                            <Bar dataKey="findings_count" fill="#3b82f6" radius={[6, 6, 0, 0]} name="Findings">
                                                {rows.map((e, i) => (
                                                    <Cell key={i} fill="#3b82f6" {...sliceProps(engagementFindingsHref(e.engagement_id), router)} />
                                                ))}
                                            </Bar>
                                        </BarChart>
                                    </ResponsiveContainer>
                                    <ChartSliceLinks label="Open an engagement's findings"
                                        items={sliceLinks(rows, (e) => e.engagement ?? '—', (e) => e.findings_count, (e) => engagementFindingsHref(e.engagement_id))} />
                                    </>
                                    );
                                })()}
                            </CardContent>
                        </Card>
                    </TabsContent>

                    {/* ═══════════ CLIENTS TAB ═══════════ */}
                    <TabsContent value="clients" className="space-y-6">
                        {/* KPI Cards */}
                        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                            <StatCard title="Total Clients" value={clientsQ.isError ? '—' : clientsLoading ? '...' : clientStats?.clients?.length || 0}
                                subtitle="with engagements" icon={Building2} color="text-violet-400" bgColor="bg-violet-500/10" />
                            <StatCard title="Avg Findings / Client"
                                value={clientsQ.isError ? '—' : clientsLoading ? '...' : clientStats?.clients?.length
                                    ? Math.round(clientStats.clients.reduce((s, c) => s + c.total_findings, 0) / clientStats.clients.length)
                                    : 0}
                                icon={FileText} color="text-blue-400" bgColor="bg-blue-500/10" />
                            <StatCard title="Avg CVSS"
                                value={clientsQ.isError ? '—' : clientsLoading ? '...' : clientStats?.clients?.length
                                    ? (clientStats.clients.reduce((s, c) => s + c.avg_cvss, 0) / clientStats.clients.filter(c => c.avg_cvss > 0).length || 0).toFixed(1)
                                    : 0}
                                icon={Shield} color="text-red-400" bgColor="bg-red-500/10" />
                            <StatCard title="Avg Duration"
                                value={clientsQ.isError ? '—' : clientsLoading ? '...' : clientStats?.clients?.length
                                    ? `${Math.round(clientStats.clients.reduce((s, c) => s + c.avg_duration_days, 0) / clientStats.clients.filter(c => c.avg_duration_days > 0).length || 0)}d`
                                    : '0d'}
                                icon={Clock} color="text-amber-400" bgColor="bg-amber-500/10" />
                        </div>

                        {/* Client Table */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Client Performance</CardTitle>
                                <CardDescription>Findings, severity breakdown, and CVSS by client</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {clientsQ.isError ? <SectionError query={clientsQ} height={200} /> : clientsLoading ? <LoadingPlaceholder height={200} /> : (clientStats?.clients?.length ?? 0) === 0 ? <EmptyState title="No data available" /> : (() => {
                                    const shown = topN(clientStats?.clients, 'total_findings');
                                    const total = clientStats?.clients?.length ?? 0;
                                    return (
                                    <div className="overflow-x-auto">
                                        <table className="w-full text-xs">
                                            <thead>
                                                <tr className="border-b border-slate-800 text-slate-400">
                                                    <th className="text-left py-2 px-3 font-medium">Client</th>
                                                    <th className="text-center py-2 px-2 font-medium">Engagements</th>
                                                    <th className="text-center py-2 px-2 font-medium">Findings</th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-red-500 mr-1" />C
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-orange-500 mr-1" />H
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-amber-500 mr-1" />M
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-blue-500 mr-1" />L
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">Avg CVSS</th>
                                                    <th className="text-center py-2 px-2 font-medium">Avg Duration</th>
                                                    <th className="text-left py-2 px-3 font-medium">Types</th>
                                                </tr>
                                            </thead>
                                            <tbody>
                                                {shown.map((c, idx) => {
                                                    // Client name is null in global stats mode for non-admins.
                                                    const label = c.client ?? '—';
                                                    const initial = (c.client?.[0] ?? '·').toUpperCase();
                                                    return (
                                                    <tr key={c.client_id ?? c.client ?? `anon-${idx}`} className="border-b border-slate-800/50 hover:bg-slate-800/30 transition-colors">
                                                        <td className="py-2.5 px-3">
                                                            <div className="flex items-center gap-2">
                                                                <div className="h-7 w-7 rounded-lg bg-violet-500/10 flex items-center justify-center text-[11px] text-violet-400 font-bold shrink-0">
                                                                    {initial}
                                                                </div>
                                                                <span className="text-white font-medium">{label}</span>
                                                            </div>
                                                        </td>
                                                        {/* Engagements: only those with both dates count here, which the list can't filter on. */}
                                                        <td className="text-center py-2.5 px-2 text-primary font-bold">{c.engagement_count}</td>
                                                        <td className="text-center py-2.5 px-2 text-white font-bold">
                                                            <CountLink href={c.total_findings ? clientFindingsHref(c.client_id) : null} title={`Open ${label}'s findings`}>{c.total_findings}</CountLink>
                                                        </td>
                                                        <td className="text-center py-2.5 px-2 text-red-400">{c.critical ? <CountLink href={clientFindingsHref(c.client_id, 'CRITICAL')}>{c.critical}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2 text-orange-400">{c.high ? <CountLink href={clientFindingsHref(c.client_id, 'HIGH')}>{c.high}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2 text-amber-400">{c.medium ? <CountLink href={clientFindingsHref(c.client_id, 'MEDIUM')}>{c.medium}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2 text-blue-400">{c.low ? <CountLink href={clientFindingsHref(c.client_id, 'LOW')}>{c.low}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2">
                                                            <span className={c.avg_cvss >= 7 ? 'text-red-400 font-bold' : c.avg_cvss >= 4 ? 'text-amber-400' : 'text-green-400'}>
                                                                {c.avg_cvss || '—'}
                                                            </span>
                                                        </td>
                                                        <td className="text-center py-2.5 px-2 text-slate-400">{c.avg_duration_days ? `${c.avg_duration_days}d` : '—'}</td>
                                                        <td className="py-2.5 px-3">
                                                            <div className="flex flex-wrap gap-1">
                                                                {c.engagement_types.map(t => (
                                                                    <span key={t.type} className="text-[9px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">
                                                                        {t.type}
                                                                    </span>
                                                                ))}
                                                            </div>
                                                        </td>
                                                    </tr>
                                                    );
                                                })}
                                            </tbody>
                                        </table>
                                        {total > shown.length && (
                                            <p className="text-[10px] text-slate-500 text-center pt-2 border-t border-slate-800/50 mt-1">
                                                Showing top {shown.length} of {total} clients by findings.
                                            </p>
                                        )}
                                    </div>
                                    );
                                })()}
                            </CardContent>
                        </Card>

                        {/* Findings by Client (stacked severity) */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Findings by Severity per Client</CardTitle>
                                <CardDescription>Stacked vulnerability output per client</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {clientsQ.isError ? <SectionError query={clientsQ} /> : clientsLoading ? <LoadingPlaceholder /> : (clientStats?.clients?.filter(c => c.total_findings > 0).length ?? 0) === 0 ? <EmptyState title="No data available" /> : (
                                    <ResponsiveContainer width="100%" height={300}>
                                        <BarChart data={topN((clientStats?.clients || []).filter(c => c.total_findings > 0), 'total_findings')}>
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis dataKey="client" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} interval={0} angle={-20} textAnchor="end" height={60} />
                                            <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                            <Tooltip {...TOOLTIP_STYLE} />
                                            <Bar dataKey="critical" stackId="sev" fill={SEVERITY_COLORS.CRITICAL} name="Critical" />
                                            <Bar dataKey="high" stackId="sev" fill={SEVERITY_COLORS.HIGH} name="High" />
                                            <Bar dataKey="medium" stackId="sev" fill={SEVERITY_COLORS.MEDIUM} name="Medium" />
                                            <Bar dataKey="low" stackId="sev" fill={SEVERITY_COLORS.LOW} name="Low" />
                                            <Bar dataKey="info" stackId="sev" fill={SEVERITY_COLORS.INFO} name="Info" radius={[6, 6, 0, 0]} />
                                        </BarChart>
                                    </ResponsiveContainer>
                                )}
                            </CardContent>
                        </Card>

                        {/* Engagements by Client */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Engagement Volume by Client</CardTitle>
                                <CardDescription>Number of engagements per client</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {clientsQ.isError ? <SectionError query={clientsQ} height={250} /> : clientsLoading ? <LoadingPlaceholder height={250} /> : (clientStats?.clients?.length ?? 0) === 0 ? <EmptyState title="No data available" /> : (
                                    <ResponsiveContainer width="100%" height={250}>
                                        <BarChart data={topN(clientStats?.clients, 'engagement_count')} layout="vertical">
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis type="number" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                            <YAxis type="category" dataKey="client" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} width={120} />
                                            <Tooltip {...TOOLTIP_STYLE} />
                                            <Bar dataKey="engagement_count" fill="#8b5cf6" radius={[0, 6, 6, 0]} name="Engagements" />
                                        </BarChart>
                                    </ResponsiveContainer>
                                )}
                            </CardContent>
                        </Card>
                    </TabsContent>

                    {/* ═══════════ OPERATORS TAB ═══════════ */}
                    <TabsContent value="operators" className="space-y-6">
                        {/* Top Contributors */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Top Contributors</CardTitle>
                                <CardDescription>Most active operators by all logged activity</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {activityQ.isError ? <SectionError query={activityQ} /> : activityLoading ? <LoadingPlaceholder /> : (
                                    <ResponsiveContainer width="100%" height={280}>
                                        <BarChart data={topN(activity?.top_contributors, 'activity_count').map((r) => ({ ...r, display: r.full_name || r.username || '—' }))}>
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis dataKey="display" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                                            <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                            <Tooltip {...TOOLTIP_STYLE} />
                                            <Bar dataKey="activity_count" fill="#10b981" radius={[6, 6, 0, 0]} name="Activity" />
                                        </BarChart>
                                    </ResponsiveContainer>
                                )}
                            </CardContent>
                        </Card>

                        {/* Operator Table */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Operator Performance</CardTitle>
                                <CardDescription>Comprehensive per-operator breakdown</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {opsQ.isError ? <SectionError query={opsQ} height={200} /> : opsLoading ? <LoadingPlaceholder height={200} /> : (operators?.operators?.length ?? 0) === 0 ? <EmptyState title="No data available" /> : (() => {
                                    const shownOps = topN(operators?.operators, 'total_findings');
                                    const totalOps = operators?.operators?.length ?? 0;
                                    return (
                                    <div className="overflow-x-auto">
                                        <table className="w-full text-xs">
                                            <thead>
                                                <tr className="border-b border-slate-800 text-slate-400">
                                                    <th className="text-left py-2 px-3 font-medium">Operator</th>
                                                    <th className="text-center py-2 px-2 font-medium">Findings</th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-red-500 mr-1" />C
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-orange-500 mr-1" />H
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-amber-500 mr-1" />M
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">
                                                        <span className="inline-block w-2 h-2 rounded-full bg-blue-500 mr-1" />L
                                                    </th>
                                                    <th className="text-center py-2 px-2 font-medium">Engagements</th>
                                                    <th className="text-center py-2 px-2 font-medium">Test Cases</th>
                                                    <th className="text-left py-2 px-3 font-medium">Last Active</th>
                                                </tr>
                                            </thead>
                                            <tbody>
                                                {shownOps.map((op, idx) => {
                                                    // username / full_name are null in global stats mode for non-admins.
                                                    const label = op.full_name || op.username || '—';
                                                    const initial = (op.full_name?.[0] || op.username?.[0] || '·').toUpperCase();
                                                    return (
                                                    <tr key={op.user_id ?? `anon-${idx}`} className="border-b border-slate-800/50 hover:bg-slate-800/30 transition-colors">
                                                        <td className="py-2.5 px-3">
                                                            <div className="flex items-center gap-2">
                                                                {op.profile_photo ? (
                                                                    <AuthedImg src={op.profile_photo} className="h-6 w-6 rounded-full object-cover" alt="" />
                                                                ) : (
                                                                    <div className="h-6 w-6 rounded-full bg-slate-700 flex items-center justify-center text-[10px] text-slate-400 font-bold">
                                                                        {initial}
                                                                    </div>
                                                                )}
                                                                <div>
                                                                    <span className="text-white font-medium">{label}</span>
                                                                    <span className="text-slate-600 ml-1.5 text-[10px]">{op.role}</span>
                                                                </div>
                                                            </div>
                                                        </td>
                                                        <td className="text-center py-2.5 px-2 text-white font-bold">
                                                            <CountLink href={op.total_findings ? operatorFindingsHref(op.user_id) : null} title={`Open the findings ${label} created`}>{op.total_findings}</CountLink>
                                                        </td>
                                                        <td className="text-center py-2.5 px-2 text-red-400">{op.critical ? <CountLink href={operatorFindingsHref(op.user_id, 'CRITICAL')}>{op.critical}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2 text-orange-400">{op.high ? <CountLink href={operatorFindingsHref(op.user_id, 'HIGH')}>{op.high}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2 text-amber-400">{op.medium ? <CountLink href={operatorFindingsHref(op.user_id, 'MEDIUM')}>{op.medium}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2 text-blue-400">{op.low ? <CountLink href={operatorFindingsHref(op.user_id, 'LOW')}>{op.low}</CountLink> : '—'}</td>
                                                        <td className="text-center py-2.5 px-2 text-primary">{op.engagement_count}</td>
                                                        <td className="text-center py-2.5 px-2">
                                                            <span className="text-cyan-400">{op.testcases_executed}</span>
                                                            <span className="text-slate-600">/{op.testcases_total}</span>
                                                        </td>
                                                        <td className="py-2.5 px-3 text-slate-500">
                                                            {op.last_active ? formatDayMonth(parseUTCDate(op.last_active)) : '—'}
                                                        </td>
                                                    </tr>
                                                    );
                                                })}
                                            </tbody>
                                        </table>
                                        {totalOps > shownOps.length && (
                                            <p className="text-[10px] text-slate-500 text-center pt-2 border-t border-slate-800/50 mt-1">
                                                Showing top {shownOps.length} of {totalOps} operators by findings.
                                            </p>
                                        )}
                                    </div>
                                    );
                                })()}
                            </CardContent>
                        </Card>

                        {/* Severity Breakdown per Operator Chart */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-white text-sm">Findings by Severity per Operator</CardTitle>
                                <CardDescription>Stacked view of operator vulnerability output</CardDescription>
                            </CardHeader>
                            <CardContent>
                                {opsQ.isError ? <SectionError query={opsQ} /> : opsLoading ? <LoadingPlaceholder /> : (
                                    <ResponsiveContainer width="100%" height={300}>
                                        <BarChart data={topN((operators?.operators || []).filter(o => o.total_findings > 0), 'total_findings').map((r) => ({ ...r, display: r.full_name || r.username || '—' }))}>
                                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                                            <XAxis dataKey="display" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                                            <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false} />
                                            <Tooltip {...TOOLTIP_STYLE} />
                                            <Bar dataKey="critical" stackId="sev" fill={SEVERITY_COLORS.CRITICAL} name="Critical" />
                                            <Bar dataKey="high" stackId="sev" fill={SEVERITY_COLORS.HIGH} name="High" />
                                            <Bar dataKey="medium" stackId="sev" fill={SEVERITY_COLORS.MEDIUM} name="Medium" />
                                            <Bar dataKey="low" stackId="sev" fill={SEVERITY_COLORS.LOW} name="Low" />
                                            <Bar dataKey="info" stackId="sev" fill={SEVERITY_COLORS.INFO} name="Info" radius={[6, 6, 0, 0]} />
                                        </BarChart>
                                    </ResponsiveContainer>
                                )}
                            </CardContent>
                        </Card>
                    </TabsContent>
                </Tabs>
            </div>
    );
}
