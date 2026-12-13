'use client';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { useDetectionResults } from '@/lib/hooks/use-detection-results';
import { userRefName } from '@/lib/user-ref';

/**
 * WidgetRenderer — universal widget renderer.
 * Renders stat cards, charts, gauges, and list widgets with premium styling.
 * Chart data hooks use stable memoized params to avoid infinite re-fetch.
 */

import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';
import type { FindingStatuses } from '@/lib/finding-status';
import { useMemo, createContext, useContext, type ReactNode } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import type { DashboardWidgetDef, QueryResultRow, WidgetQueryResult } from '@/lib/hooks/use-dashboard-widgets';
import type { DashboardStats } from '@/lib/hooks/use-analytics';
import { rowLabels, widgetConfig, type ChartRow } from '@/components/dashboard/types';
import {
    Briefcase, Bug, AlertTriangle, CheckSquare, Target, Trash2,
    Activity, BarChart3, CircleDot, Users, Calendar, TrendingUp,
    UserCheck, ClipboardCheck, Server, Clock, ArrowUpRight,
    Shield, Flame, History, MessageSquare, FileText as FileIcon, Eye, Zap,
    type LucideIcon,
} from 'lucide-react';
import { useRouter } from 'next/navigation';
import {
    ResponsiveContainer, BarChart, Bar, PieChart, Pie, Cell, Legend,
    XAxis, YAxis, CartesianGrid, Tooltip, Area, AreaChart, Line, LineChart,
    ScatterChart, Scatter, ZAxis,
} from 'recharts';
import { formatDistanceToNow, format } from 'date-fns';
import { parseDateOnly, parseUTCDate } from '@/lib/utils';
import {
    useSeverityDistribution, useEngagementStatus, useFindingsByStatus, useFindingsTimeline,
    useEngagementTypeStats, useCleanupStats, useUserActivity, useTestCaseStats, useFindingsByCategory,
} from '@/lib/hooks/use-stats';
import { useDashboardStats } from '@/lib/hooks/use-analytics';
import { useCustomWidgetData } from '@/lib/hooks/use-dashboard-widgets';
import { severityHex, SEVERITY_BADGE } from '@/lib/severity';
import { ACCENT_COLORS, TOOLTIP_STYLE } from '@/components/dashboard/chart-style';
import { ENGAGEMENT_STATUS_BADGE, ENGAGEMENT_STATUS_HEX, ENGAGEMENT_STATUS_LABELS } from '@/lib/engagement-status';
import { CLEANUP_STATUS_HEX } from '@/lib/cleanup-status';
import { activate } from '@/lib/a11y';
import { resourceTypeIcons, resourceTypeColors, actionLabel } from '@/lib/activity-style';
import { formatDayMonth } from '@/lib/dates';
import { listFilterHref } from '@/lib/list-filters';
import { CountLink, useCanLinkCounts, useCountedStatuses } from '@/components/ui/count-link';
import { MyQueueWidget } from './my-queue-widget';

// Selects the backend scoping model for custom_query widget data. The
// dashboard leaves the default ('dashboard' → assignment-scoped); a shared
// stats page provides 'stats' so the widget honors the platform Stats Scope
// Mode. Only custom_query widgets read this — built-in /stats/* data sources
// already scope server-side.
export const WidgetDataContext = createContext<'dashboard' | 'stats'>('dashboard');

// The engagement the dashboard is scoped to (null = all). WidgetRenderer
// provides it so every built-in chart passes it to its /stats/* endpoint;
// custom_query widgets can't be narrowed and say "All engagements" instead.
const WidgetScopeContext = createContext<string | null>(null);

/** The state of a widget's request, for its error / loading display. */
interface QueryState {
    isError: boolean;
    isLoading: boolean;
    error: unknown;
    refetch: () => unknown;
}

const IDLE_QUERY: QueryState = { isError: false, isLoading: false, error: null, refetch: () => undefined };

/** In-card error for a widget whose request failed. */
function WidgetError({ query, title = "Couldn't load this widget" }: { query: QueryState; title?: string }) {
    return <QueryError compact title={title} error={query.error} onRetry={() => { void query.refetch(); }} />;
}

function WidgetLoading() {
    return <div className="flex items-center justify-center py-8 flex-1"><Spinner size="md" label="Loading" className="text-primary" /></div>;
}

// ── Icons ──────────────────────────────────────────────────────────
const ICON_MAP: Record<string, LucideIcon> = {
    Briefcase, Bug, AlertTriangle, CheckSquare, Target, Trash2,
    Activity, BarChart3, CircleDot, Users, Calendar, TrendingUp,
    UserCheck, ClipboardCheck, Server, Clock, Shield, Flame, Eye, Zap,
    History, MessageSquare, FileIcon, ArrowUpRight,
};

// ── Theme constants ────────────────────────────────────────────────
// Themed via CSS variables so tooltips follow the user's selected accent
// theme (--popover / --border / --foreground change per theme_preference).
// allowEscapeViewBox is kept false on both axes so the tooltip stays clamped
// inside the chart (and therefore on-screen) — letting it escape the viewBox
// made it run off the bottom of the page for widgets low on the dashboard.
// The card doesn't clip its content, so clamping doesn't reintroduce clipping.


// ── Number formatting ─────────────────────────────────────────────
function formatValue(v: unknown): string {
    if (typeof v !== 'number') return String(v ?? '');
    if (Math.abs(v) >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
    if (Math.abs(v) >= 1_000) return `${(v / 1_000).toFixed(1)}k`;
    return v % 1 === 0 ? v.toString() : v.toFixed(1);
}

// ── Types ──────────────────────────────────────────────────────────

/** A string field of a chart row, or undefined. */
const str = (v: unknown): string | undefined => (typeof v === 'string' ? v : undefined);

/** The dashboard stats the list widget reads. */
type ListWidgetStats = DashboardStats;

/** The `results` of a composite widget response, if `raw` carries one. */
function compositeResults(raw: unknown): WidgetQueryResult[] | undefined {
    const results = (raw as { results?: unknown } | null | undefined)?.results;
    return Array.isArray(results) ? (results as WidgetQueryResult[]) : undefined;
}

interface WidgetRendererProps {
    widget: DashboardWidgetDef;
    isEditing?: boolean;
    engagementId?: string | null;
    onRemove?: () => void;
}

// ══════════════════════════════════════════════════════════════════
//  MAIN ENTRY
// ══════════════════════════════════════════════════════════════════

export default function WidgetRenderer({ widget, isEditing, engagementId, onRemove }: WidgetRendererProps) {
    // Only stat cards read these totals; every other widget type used to
    // trigger the request too.
    // (gauge and list read them too; they share the stat cards' cached query.)
    const usesStats = widget.widget_type === 'stat_card' || widget.widget_type === 'gauge' || widget.widget_type === 'list';
    const statsQuery = useDashboardStats(engagementId, usesStats);
    const dashStats = statsQuery.data;
    const statsState: QueryState = {
        isError: statsQuery.isError, isLoading: statsQuery.isLoading,
        error: statsQuery.error, refetch: statsQuery.refetch,
    };

    return (
        <WidgetScopeContext.Provider value={engagementId ?? null}>
            {renderWidget(widget, dashStats, statsState, isEditing, onRemove)}
        </WidgetScopeContext.Provider>
    );
}

function renderWidget(
    widget: DashboardWidgetDef, dashStats: DashboardStats | undefined, statsState: QueryState,
    isEditing: boolean | undefined, onRemove: (() => void) | undefined,
): ReactNode {
    switch (widget.widget_type) {
        case 'stat_card':
            return <StatCardWidget widget={widget} stats={dashStats} statsState={statsState} isEditing={isEditing} onRemove={onRemove} />;
        case 'bar_chart':
        case 'stacked_bar':
            return <BarChartWidget widget={widget} isEditing={isEditing} onRemove={onRemove} />;
        case 'pie_chart':
            return <PieChartWidget widget={widget} isEditing={isEditing} onRemove={onRemove} />;
        case 'area_chart':
            return <AreaChartWidget widget={widget} isEditing={isEditing} onRemove={onRemove} />;
        case 'gauge':
            return <GaugeWidget widget={widget} stats={dashStats} statsState={statsState} isEditing={isEditing} onRemove={onRemove} />;
        case 'list':
            return <ListWidget widget={widget} stats={dashStats} statsState={statsState} isEditing={isEditing} onRemove={onRemove} />;
        case 'heatmap':
            return <HeatmapWidget widget={widget} isEditing={isEditing} onRemove={onRemove} />;
        case 'scatter':
            return <ScatterWidget widget={widget} isEditing={isEditing} onRemove={onRemove} />;
        case 'ratio':
        case 'percentage':
            return <RatioWidget widget={widget} isEditing={isEditing} onRemove={onRemove} mode={widget.widget_type as 'ratio' | 'percentage'} />;
        case 'delta':
            return <DeltaWidget widget={widget} isEditing={isEditing} onRemove={onRemove} />;
        case 'overlay':
            return <OverlayWidget widget={widget} isEditing={isEditing} onRemove={onRemove} />;
        default:
            return (
                <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                    <p className="text-slate-500 text-xs italic text-center py-4">Unsupported widget type: {widget.widget_type}</p>
                </WidgetShell>
            );
    }
}

// ══════════════════════════════════════════════════════════════════
//  WIDGET SHELL (shared card wrapper — flex column so content fills)
// ══════════════════════════════════════════════════════════════════

function WidgetShell({ widget, children, isEditing, onRemove }: {
    widget: DashboardWidgetDef; children: React.ReactNode;
    isEditing?: boolean; onRemove?: () => void;
}) {
    const Icon = ICON_MAP[widget.icon || ''] || BarChart3;
    const scopedTo = useContext(WidgetScopeContext);
    // A custom query isn't narrowed to the dashboard's engagement scope.
    const unscoped = !!scopedTo && widget.data_source === 'custom_query';
    return (
        <Card className="border-slate-800/60 bg-slate-900/50 backdrop-blur-md h-full relative group/widget flex flex-col">
            {isEditing && onRemove && (
                <button
                    onClick={onRemove}
                    className="absolute -top-2 -right-2 z-10 w-5 h-5 rounded-full bg-red-500 text-white flex items-center justify-center text-xs font-bold opacity-0 group-hover/widget:opacity-100 transition-opacity hover:bg-red-400"
                >
                    ×
                </button>
            )}
            <CardHeader className="pb-1 pt-4 px-5 shrink-0">
                <CardTitle className="text-sm font-bold text-white flex items-center gap-2">
                    <div className="w-6 h-6 rounded-md bg-slate-800/80 flex items-center justify-center shrink-0">
                        <Icon className="h-3.5 w-3.5 text-slate-400" />
                    </div>
                    <span className="truncate">{widget.name}</span>
                    {unscoped && (
                        <span className="ml-auto shrink-0 text-[9px] font-semibold uppercase tracking-wider text-slate-500"
                            title="Custom query widgets aren't narrowed to the selected engagement">
                            All engagements
                        </span>
                    )}
                </CardTitle>
            </CardHeader>
            <CardContent className="px-4 pb-3 flex-1 min-h-0 flex flex-col">
                {children}
            </CardContent>
        </Card>
    );
}

// ══════════════════════════════════════════════════════════════════
//  STAT CARD
// ══════════════════════════════════════════════════════════════════

function StatCardWidget({ widget, stats, statsState, isEditing, onRemove }: {
    widget: DashboardWidgetDef; stats: DashboardStats | undefined; statsState: QueryState; isEditing?: boolean; onRemove?: () => void;
}) {
    const Icon = ICON_MAP[widget.icon || ''] || BarChart3;
    const variant = widgetConfig(widget)?.variant || 'default';

    const parts = widget.data_source.split('.');
    let value: unknown = stats;
    for (const p of parts) value = (value as Record<string, unknown> | null | undefined)?.[p];
    value = value ?? 0;

    const styles: Record<string, { bg: string; border: string; icon: string; glow: string }> = {
        default: { bg: 'from-blue-500/5 via-cyan-500/5 to-transparent', border: 'border-blue-500/15 hover:border-blue-500/30', icon: 'text-blue-400 bg-blue-500/10', glow: 'shadow-blue-500/5' },
        danger: { bg: 'from-red-500/5 via-rose-500/5 to-transparent', border: 'border-red-500/15 hover:border-red-500/30', icon: 'text-red-400 bg-red-500/10', glow: 'shadow-red-500/5' },
        warning: { bg: 'from-amber-500/5 via-orange-500/5 to-transparent', border: 'border-amber-500/15 hover:border-amber-500/30', icon: 'text-amber-400 bg-amber-500/10', glow: 'shadow-amber-500/5' },
        success: { bg: 'from-green-500/5 via-emerald-500/5 to-transparent', border: 'border-green-500/15 hover:border-green-500/30', icon: 'text-green-400 bg-green-500/10', glow: 'shadow-green-500/5' },
        purple: { bg: 'from-purple-500/5 via-violet-500/5 to-transparent', border: 'border-purple-500/15 hover:border-purple-500/30', icon: 'text-purple-400 bg-purple-500/10', glow: 'shadow-purple-500/5' },
        cyan: { bg: 'from-cyan-500/5 via-teal-500/5 to-transparent', border: 'border-cyan-500/15 hover:border-cyan-500/30', icon: 'text-cyan-400 bg-cyan-500/10', glow: 'shadow-cyan-500/5' },
    };
    const s = styles[variant] || styles.default;
    const href = useStatCardHref(widget.data_source);

    return (
        <div className={`relative rounded-xl border bg-gradient-to-br ${s.bg} ${s.border} backdrop-blur-sm p-4 transition-all duration-300 hover:shadow-lg ${s.glow} h-full group/widget`}>
            {isEditing && onRemove && (
                <button onClick={onRemove}
                    className="absolute -top-2 -right-2 z-10 w-5 h-5 rounded-full bg-red-500 text-white flex items-center justify-center text-xs font-bold opacity-0 group-hover/widget:opacity-100 transition-opacity hover:bg-red-400">×</button>
            )}
            <div className="flex items-center justify-between mb-3">
                <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-widest">{widget.name}</span>
                <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${s.icon}`}>
                    <Icon className="h-4 w-4" />
                </div>
            </div>
            {statsState.isError ? (
                <div role="alert">
                    <div className="text-3xl font-black text-slate-600 tracking-tight">—</div>
                    <p className="text-[11px] text-muted-foreground mt-1.5">
                        Couldn&apos;t load.{' '}
                        <button type="button" onClick={() => { void statsState.refetch(); }}
                            className="font-semibold text-primary hover:underline">Retry</button>
                    </p>
                </div>
            ) : (
                <>
                    <div className="text-3xl font-black text-white tracking-tight">
                        <CountLink href={href} title={`Open the ${widget.name.toLowerCase()} in the findings list`}>{formatValue(value)}</CountLink>
                    </div>
                    {widget.description && <p className="text-[11px] text-slate-500 mt-1.5">{widget.description}</p>}
                </>
            )}
        </div>
    );
}

/** The findings list a stat card's number counts, or null. Only the
 *  dashboard-stats finding totals map onto a list filter exactly: both leave
 *  out the excluded statuses, and follow the dashboard's engagement scope
 *  (see components/ui/count-link). The personal_stats cards (created by
 *  me, assigned to me, this month) have no list filter that reproduces them. */
function useStatCardHref(dataSource: string): string | null {
    const engagementId = useContext(WidgetScopeContext);
    const canLink = useCanLinkCounts(engagementId);
    const statuses = useCountedStatuses();
    if (!canLink || !statuses) return null;
    const scope = { engagement_id: engagementId ? [engagementId] : [], status: statuses.counted };
    if (dataSource === 'findings.total') return listFilterHref('findings', scope);
    if (dataSource === 'findings.critical') return listFilterHref('findings', { ...scope, severity: ['CRITICAL'] });
    return null;
}

/** The built-in charts' window: the last 30 days by UTC day, today
 *  included (a bare end date counts its whole day on the backend). */
function chartWindow(): { startDate: string; endDate: string } {
    const end = new Date();
    const start = new Date();
    start.setDate(start.getDate() - 30);
    return { startDate: start.toISOString().split('T')[0], endDate: end.toISOString().split('T')[0] };
}

/** For the finding charts a list filter reproduces exactly (severity,
 *  status, category: every status, created in the chart's window, in the
 *  dashboard's engagement scope), the findings list behind one slice; null
 *  for any other chart, a slice with no filter value ("Uncategorized" also
 *  holds findings with no category), or a scope the list can't match
 *  (see components/ui/count-link). */
function useChartSliceHref(widget: DashboardWidgetDef): ((entry: ChartRow) => string | null) | null {
    const engagementId = useContext(WidgetScopeContext);
    const canLink = useCanLinkCounts(engagementId);
    const source = widget.data_source;
    return useMemo(() => {
        if (!canLink || !['severity_distribution', 'findings_by_status', 'findings_by_category'].includes(source)) return null;
        const { startDate, endDate } = chartWindow();
        const base = { engagement_id: engagementId ? [engagementId] : [], created_after: startDate, created_before: endDate };
        return (entry: ChartRow) => {
            if (source === 'severity_distribution') {
                const v = str(entry.severity);
                return v ? listFilterHref('findings', { ...base, severity: [v] }) : null;
            }
            if (source === 'findings_by_status') {
                const v = str(entry.status_key ?? entry.status);
                return v ? listFilterHref('findings', { ...base, status: [v] }) : null;
            }
            const v = str(entry.category);
            return v && v !== 'Uncategorized' ? listFilterHref('findings', { ...base, category: [v] }) : null;
        };
    }, [canLink, engagementId, source]);
}

/** The keyboard path to a chart's slices: their links, visually hidden
 *  until one is focused. */
function ChartSliceLinks({ items }: { items: { key: string; label: string; count: unknown; href: string }[] }) {
    if (items.length === 0) return null;
    return (
        <nav aria-label="Open the findings behind a slice"
            className="sr-only focus-within:not-sr-only focus-within:flex flex-wrap gap-2 pt-1 text-[10px] text-muted-foreground">
            {items.map((i) => (
                <CountLink key={i.key} href={i.href}>{i.label}: {String(i.count)}</CountLink>
            ))}
        </nav>
    );
}

/** A slice's click / cursor / hover props, when it links. */
function sliceProps(href: string | null, router: ReturnType<typeof useRouter>) {
    return href
        ? { onClick: () => router.push(href), cursor: 'pointer', className: 'transition-opacity hover:opacity-75' }
        : {};
}

function sliceLinkItems(chartData: ChartRow[], nameKey: string, valueKey: string, hrefOf: ((e: ChartRow) => string | null) | null) {
    if (!hrefOf) return [];
    return chartData.flatMap((e, i) => {
        const href = hrefOf(e);
        return href ? [{ key: `${i}-${href}`, label: String(e[nameKey] ?? ''), count: e[valueKey], href }] : [];
    });
}

// ══════════════════════════════════════════════════════════════════
//  BAR CHART — with Tooltip, axis labels, colored bars
// ══════════════════════════════════════════════════════════════════

function BarChartWidget({ widget, isEditing, onRemove }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void;
}) {
    const findingStatuses = useFindingStatuses();
    const resolved = useResolvedChartData(widget);
    const chartData = resolved.data ?? null;
    const seriesKeys = resolved.series;
    const isVertical = widgetConfig(widget)?.layout === 'vertical';
    const dataKey = getDataKey(widget);
    const valueKey = widget.data_source === 'custom_query' ? 'value' : 'count';
    const router = useRouter();
    const hrefOf = useChartSliceHref(widget);

    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            {resolved.query.isError ? (
                <WidgetError query={resolved.query} title="Couldn't load chart data" />
            ) : !chartData ? (
                <WidgetLoading />
            ) : chartData.length === 0 ? (
                <p className="text-slate-600 text-xs italic text-center py-8 flex-1">No data</p>
            ) : (
                <div className="flex-1 min-h-0">
                    <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={chartData} layout={isVertical ? 'vertical' : 'horizontal'}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                            {isVertical ? (
                                <>
                                    <XAxis type="number" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                                    <YAxis type="category" dataKey={dataKey} stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} width={80} />
                                </>
                            ) : (
                                <>
                                    <XAxis dataKey={dataKey} stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                                    <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false}
                                        tickFormatter={(v: number) => formatValue(v)} />
                                </>
                            )}
                            <Tooltip {...TOOLTIP_STYLE} />
                            {seriesKeys && seriesKeys.length > 0 ? (
                                <>
                                    {seriesKeys.map((s: string, i: number) => (
                                        <Bar key={s} dataKey={s} stackId="stack" fill={ACCENT_COLORS[i % ACCENT_COLORS.length]}
                                            radius={i === seriesKeys.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]} />
                                    ))}
                                    <Legend verticalAlign="bottom" iconType="circle" iconSize={8}
                                        wrapperStyle={{ fontSize: '10px', paddingTop: '4px' }}
                                        formatter={(value: string) => <span className="text-slate-300 text-[10px]">{value}</span>} />
                                </>
                            ) : (
                                <Bar dataKey={valueKey} radius={isVertical ? [0, 6, 6, 0] : [6, 6, 0, 0]} name="Count">
                                    {chartData.map((entry, i) => (
                                        <Cell key={i} fill={getColor(widget, entry, i, findingStatuses)}
                                            {...sliceProps(hrefOf?.(entry) ?? null, router)} />
                                    ))}
                                </Bar>
                            )}
                        </BarChart>
                    </ResponsiveContainer>
                    {!(seriesKeys && seriesKeys.length > 0) && <ChartSliceLinks items={sliceLinkItems(chartData, dataKey, valueKey, hrefOf)} />}
                </div>
            )}
        </WidgetShell>
    );
}

// ══════════════════════════════════════════════════════════════════
//  PIE CHART — Legend + Tooltip only (no inline labels to overflow)
// ══════════════════════════════════════════════════════════════════

function PieChartWidget({ widget, isEditing, onRemove }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void;
}) {
    const findingStatuses = useFindingStatuses();
    const resolved = useResolvedChartData(widget);
    const chartData = resolved.data ?? null;
    const nameKey = getDataKey(widget);
    const valueKey = widget.data_source === 'custom_query' ? 'value' : 'count';
    const router = useRouter();
    const hrefOf = useChartSliceHref(widget);

    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            {resolved.query.isError ? (
                <WidgetError query={resolved.query} title="Couldn't load chart data" />
            ) : !chartData ? (
                <WidgetLoading />
            ) : chartData.length === 0 ? (
                <p className="text-slate-600 text-xs italic text-center py-8 flex-1">No data</p>
            ) : (
                <div className="flex-1 min-h-0">
                    <ResponsiveContainer width="100%" height="100%">
                        <PieChart>
                            <Pie
                                data={chartData}
                                cx="50%"
                                cy="45%"
                                innerRadius="40%"
                                outerRadius="70%"
                                dataKey={valueKey}
                                nameKey={nameKey}
                                paddingAngle={2}
                            >
                                {chartData.map((entry, i) => (
                                    <Cell key={i} fill={getColor(widget, entry, i, findingStatuses)}
                                        {...sliceProps(hrefOf?.(entry) ?? null, router)} />
                                ))}
                            </Pie>
                            <Tooltip
                                {...TOOLTIP_STYLE}
                                formatter={(value, name) => [`${value}`, `${name}`]}
                            />
                            <Legend
                                verticalAlign="bottom"
                                iconType="circle"
                                iconSize={8}
                                wrapperStyle={{ fontSize: '11px', paddingTop: '4px' }}
                                formatter={(value: string) => <span className="text-slate-300 text-[11px]">{value}</span>}
                            />
                        </PieChart>
                    </ResponsiveContainer>
                    <ChartSliceLinks items={sliceLinkItems(chartData, nameKey, valueKey, hrefOf)} />
                </div>
            )}
        </WidgetShell>
    );
}

// ══════════════════════════════════════════════════════════════════
//  AREA CHART — with gradient fill
// ══════════════════════════════════════════════════════════════════

function AreaChartWidget({ widget, isEditing, onRemove }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void;
}) {
    const resolved = useResolvedChartData(widget);
    const chartData = resolved.data ?? null;
    const seriesKeys = resolved.series;
    const isTimeSeries = resolved.mode === 'time_series' || resolved?.mode === 'multi_series';
    const xKey = isTimeSeries ? 'date' : 'date';

    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            {resolved.query.isError ? (
                <WidgetError query={resolved.query} title="Couldn't load chart data" />
            ) : !chartData ? (
                <WidgetLoading />
            ) : (
                <div className="flex-1 min-h-0">
                    <ResponsiveContainer width="100%" height="100%">
                        <AreaChart data={chartData}>
                            <defs>
                                {seriesKeys && seriesKeys.length > 0 ? (
                                    seriesKeys.map((s: string, i: number) => (
                                        <linearGradient key={s} id={`grad-${widget.id}-${i}`} x1="0" y1="0" x2="0" y2="1">
                                            <stop offset="5%" stopColor={ACCENT_COLORS[i % ACCENT_COLORS.length]} stopOpacity={0.2} />
                                            <stop offset="95%" stopColor={ACCENT_COLORS[i % ACCENT_COLORS.length]} stopOpacity={0} />
                                        </linearGradient>
                                    ))
                                ) : (
                                    <linearGradient id={`grad-${widget.id}`} x1="0" y1="0" x2="0" y2="1">
                                        <stop offset="5%" stopColor="#818cf8" stopOpacity={0.3} />
                                        <stop offset="95%" stopColor="#818cf8" stopOpacity={0} />
                                    </linearGradient>
                                )}
                            </defs>
                            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                            <XAxis dataKey={xKey} stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }}
                                tickFormatter={v => {
                                    if (!v) return '';
                                    try { return formatDayMonth(parseDateOnly(String(v).slice(0, 10))); } catch { return v; }
                                }} />
                            <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} allowDecimals={false}
                                tickFormatter={(v: number) => formatValue(v)} />
                            <Tooltip {...TOOLTIP_STYLE}
                                labelFormatter={v => {
                                    try { return parseDateOnly(String(v).slice(0, 10)).toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' }); } catch { return v; }
                                }} />
                            {seriesKeys && seriesKeys.length > 0 ? (
                                <>
                                    {seriesKeys.map((s: string, i: number) => (
                                        <Area key={s} type="monotone" dataKey={s}
                                            stroke={ACCENT_COLORS[i % ACCENT_COLORS.length]} strokeWidth={2}
                                            fill={`url(#grad-${widget.id}-${i})`}
                                            dot={false} />
                                    ))}
                                    <Legend verticalAlign="bottom" iconType="circle" iconSize={8}
                                        wrapperStyle={{ fontSize: '10px', paddingTop: '4px' }}
                                        formatter={(value: string) => <span className="text-slate-300 text-[10px]">{value}</span>} />
                                </>
                            ) : (
                                <Area type="monotone" dataKey={isTimeSeries ? 'value' : 'count'} stroke="#818cf8" strokeWidth={2}
                                    fill={`url(#grad-${widget.id})`} dot={{ fill: '#818cf8', r: 2 }} activeDot={{ r: 5 }} />
                            )}
                        </AreaChart>
                    </ResponsiveContainer>
                </div>
            )}
        </WidgetShell>
    );
}

// ══════════════════════════════════════════════════════════════════
//  GAUGE — SVG ring gauge
// ══════════════════════════════════════════════════════════════════

function GaugeWidget({ widget, stats, statsState, isEditing, onRemove }: {
    widget: DashboardWidgetDef; stats: DashboardStats | undefined; statsState: QueryState; isEditing?: boolean; onRemove?: () => void;
}) {
    if (statsState.isError) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <WidgetError query={statsState} />
            </WidgetShell>
        );
    }
    const utilData = stats?.team_utilization || { total_operators: 0, assigned_operators: 0, utilization_pct: 0 };
    const pct = utilData.utilization_pct;
    const circumference = 2 * Math.PI * 36;
    const dashOffset = circumference - (pct / 100) * circumference;
    const color = pct >= 80 ? 'text-green-400' : pct >= 50 ? 'text-amber-400' : 'text-red-400';
    const strokeColor = pct >= 80 ? 'stroke-green-500' : pct >= 50 ? 'stroke-amber-500' : 'stroke-red-500';

    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            <div className="flex flex-col items-center justify-center gap-2 flex-1">
                <div className="relative w-20 h-20">
                    <svg className="w-20 h-20 -rotate-90" viewBox="0 0 80 80">
                        <circle cx="40" cy="40" r="36" fill="none" stroke="currentColor" strokeWidth="6" className="text-slate-800" />
                        <circle cx="40" cy="40" r="36" fill="none" strokeWidth="6" strokeLinecap="round"
                            className={`${strokeColor} transition-all duration-1000`}
                            strokeDasharray={circumference} strokeDashoffset={dashOffset} />
                    </svg>
                    <div className="absolute inset-0 flex flex-col items-center justify-center">
                        <span className={`text-lg font-black ${color}`}>{pct}%</span>
                    </div>
                </div>
                <span className="text-[10px] text-slate-500 text-center">
                    {utilData.assigned_operators}/{utilData.total_operators} deployed
                </span>
            </div>
        </WidgetShell>
    );
}

// ══════════════════════════════════════════════════════════════════
//  LIST — engagement list, findings, upcoming, activity feed
//  Uses flex-1 + overflow-y-auto so it fills available space
// ══════════════════════════════════════════════════════════════════

function ListWidget({ widget, stats, statsState, isEditing, onRemove }: {
    widget: DashboardWidgetDef; stats: ListWidgetStats | undefined; statsState: QueryState; isEditing?: boolean; onRemove?: () => void;
}) {
    const router = useRouter();
    const listType = widgetConfig(widget)?.list_type || widget.data_source;
    // An engagement's finding_count leaves out the excluded statuses.
    const counted = useCountedStatuses();

    const renderItem = () => {
        // My queue loads its own data (GET /users/me/queue), not the dashboard stats.
        if (listType === 'my_queue') return <MyQueueWidget compact />;
        // A failed or pending request must not read as "No active engagements".
        if (statsState.isError) return <WidgetError query={statsState} />;
        if (!stats) return <WidgetLoading />;
        switch (listType) {
            case 'engagements':
            case 'my_engagements': {
                // user_role is sent by the backend but not declared on DashboardStats.
                const items: Array<DashboardStats['my_engagements'][number] & { user_role?: string | null }> = stats?.my_engagements || [];
                if (items.length === 0) return <p className="text-slate-600 text-xs italic text-center py-4">No active engagements</p>;
                return (
                    <div className="flex-1 overflow-y-auto custom-scrollbar pr-1 space-y-1">
                        {items.map((e) => {
                            const badgeClass = ENGAGEMENT_STATUS_BADGE[e.status] || 'bg-slate-500/10 text-slate-400 border-slate-500/30';
                            return (
                                <div key={e.id} {...activate(() => router.push(`/engagements/${e.id}`))}
                                    className="flex items-center gap-2.5 p-2.5 rounded-lg hover:bg-slate-800/40 cursor-pointer transition-all group border border-transparent hover:border-slate-700/50">
                                    <div className="flex-1 min-w-0">
                                        <span className="text-sm font-semibold text-white group-hover:text-blue-400 transition-colors truncate block">{e.name}</span>
                                        <span className="text-[10px] text-slate-500">
                                            {e.client_name} ·{' '}
                                            <CountLink stopPropagation
                                                href={counted ? listFilterHref('findings', { engagement_id: [e.id], status: counted.counted }) : null}
                                                title={`Open ${e.name}'s findings`}>
                                                {e.finding_count} findings
                                            </CountLink>
                                        </span>
                                        {e.user_role && (
                                            <span className="text-[9px] text-cyan-400/70 font-medium block mt-0.5">{e.user_role}</span>
                                        )}
                                    </div>
                                    <Badge variant="outline" className={`text-[9px] px-2 h-5 border shrink-0 font-bold ${badgeClass}`}>
                                        {ENGAGEMENT_STATUS_LABELS[e.status] ?? e.status}
                                    </Badge>
                                </div>
                            );
                        })}
                    </div>
                );
            }
            case 'findings':
            case 'top_findings': {
                const items = stats?.top_findings || [];
                if (items.length === 0) return <p className="text-slate-600 text-xs italic text-center py-4">No critical/high findings 🎉</p>;
                return (
                    <div className="flex-1 overflow-y-auto custom-scrollbar pr-1 space-y-1">
                        {items.map((f) => {
                            const sevColor = SEVERITY_BADGE[f.severity] ?? SEVERITY_BADGE.INFO;
                            return (
                                <div key={f.id} {...activate(() => router.push(`/findings/${f.id}?engagementId=${f.engagement_id}`))}
                                    className="flex items-start gap-2 p-2.5 rounded-lg hover:bg-red-500/5 cursor-pointer transition-all group border border-transparent hover:border-red-500/10">
                                    <div className="flex-1 min-w-0">
                                        <p className="text-sm font-semibold text-white group-hover:text-red-400 transition-colors line-clamp-1">{f.title}</p>
                                        <div className="flex items-center gap-1.5 mt-0.5 text-[10px] text-slate-500">
                                            <Badge variant="outline" className={`text-[9px] px-1.5 h-4 border font-bold ${sevColor}`}>
                                                {f.severity}
                                            </Badge>
                                            <span className="truncate">{f.engagement_name}</span>
                                        </div>
                                    </div>
                                </div>
                            );
                        })}
                    </div>
                );
            }
            case 'upcoming':
            case 'upcoming_engagements': {
                const items = stats?.upcoming_engagements || [];
                if (items.length === 0) return <p className="text-slate-600 text-xs italic text-center py-4">No upcoming engagements</p>;
                return (
                    <div className="flex-1 overflow-y-auto custom-scrollbar pr-1 space-y-1">
                        {items.map((e) => (
                            <div key={e.id} {...activate(() => router.push(`/engagements/${e.id}`))}
                                className="flex items-center gap-3 p-2.5 rounded-lg hover:bg-slate-800/40 cursor-pointer transition-all group border border-transparent hover:border-slate-700/50">
                                <div className="w-9 text-center shrink-0 rounded-lg bg-slate-800/60 py-1">
                                    <div className="text-[8px] font-bold text-slate-500 uppercase leading-tight">
                                        {e.start_date ? format(parseDateOnly(e.start_date), 'MMM') : '—'}
                                    </div>
                                    <div className="text-base font-black text-white leading-tight">
                                        {e.start_date ? format(parseDateOnly(e.start_date), 'd') : '—'}
                                    </div>
                                </div>
                                <div className="flex-1 min-w-0">
                                    <p className="text-sm font-semibold text-white group-hover:text-blue-400 transition-colors truncate">{e.name}</p>
                                    <p className="text-[10px] text-slate-500 truncate">{e.client_name}</p>
                                </div>
                            </div>
                        ))}
                    </div>
                );
            }
            case 'activity':
            case 'recent_activity': {
                const items = stats?.recent_activity || [];
                if (items.length === 0) return <p className="text-slate-600 text-xs italic text-center py-6">No recent activity</p>;
                return (
                    <div className="flex-1 overflow-y-auto custom-scrollbar pr-1 space-y-0.5">
                        {items.map((a) => {
                            const type = a.type?.toLowerCase();
                            const AIcon = resourceTypeIcons[type] || History;
                            const colors = resourceTypeColors[type] || 'bg-slate-800 text-slate-400 border-slate-700';
                            return (
                                <div key={a.id} className="flex items-start gap-2.5 p-2.5 rounded-lg hover:bg-slate-800/40 transition-all cursor-pointer"
                                    {...((type === 'engagement' || type === 'finding') ? activate(() => {
                                        if (type === 'engagement') router.push(`/engagements/${a.resource_id}`);
                                        else if (type === 'finding') router.push(`/findings/${a.resource_id}?engagementId=${a.engagement_id}`);
                                    }) : {})}>
                                    <div className={`w-6 h-6 rounded-md flex items-center justify-center border shrink-0 mt-0.5 ${colors}`}>
                                        <AIcon className="h-3 w-3" />
                                    </div>
                                    <div className="flex-1 min-w-0">
                                        <div className="flex items-center gap-2 mb-0.5">
                                            <span className="text-[9px] font-bold text-slate-600 uppercase tracking-wider">{actionLabel(a.action)}</span>
                                            <span className="text-[9px] text-slate-600 ml-auto shrink-0 flex items-center gap-0.5">
                                                <Clock className="h-2 w-2" />
                                                {formatDistanceToNow(parseUTCDate(a.time), { addSuffix: true })}
                                            </span>
                                        </div>
                                        <p className="text-[12px] font-medium text-slate-200 line-clamp-1">{a.title}</p>
                                        <div className="flex items-center gap-1.5 mt-0.5">
                                            {a.actor && <span className="text-[9px] text-slate-500">{userRefName(a, 'actor')}</span>}
                                            {a.engagement_name && (
                                                <span className="text-[9px] text-indigo-400/60 flex items-center gap-0.5 truncate">
                                                    · {a.engagement_name}
                                                </span>
                                            )}
                                        </div>
                                    </div>
                                </div>
                            );
                        })}
                    </div>
                );
            }
            default:
                return <p className="text-slate-600 text-xs italic text-center py-4">Unknown list type</p>;
        }
    };

    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            {renderItem()}
        </WidgetShell>
    );
}

// ══════════════════════════════════════════════════════════════════
//  DATA HOOKS — stable params, supports both built-in + custom_query
// ══════════════════════════════════════════════════════════════════

interface ResolvedChart {
    data: ChartRow[] | null;
    series?: string[];
    mode?: string;
    /** The request behind `data`, for the error / loading display. */
    query: QueryState;
}

function useResolvedChartData(widget: DashboardWidgetDef): ResolvedChart {
    const dataContext = useContext(WidgetDataContext);
    const engagementId = useContext(WidgetScopeContext);
    const builtIn = useWidgetChartData(widget.data_source === 'custom_query' ? '__none__' : widget.data_source, engagementId);
    const builtInData = builtIn.rows;
    const customQuery = useCustomWidgetData(
        widget.data_source === 'custom_query' ? widget.id : undefined,
        dataContext,
    );
    const customData = customQuery.data;
    // Finding statuses are configured: chart them by label, coloured by
    // their configured colour (status_key keeps the key for getColor).
    const findingStatuses = useFindingStatuses();
    // Detection results likewise: by label, in the configured colour (_color).
    const detection = useDetectionResults();
    const data = useMemo(() => {
        if (!builtInData) return builtInData;
        if (widget.data_source === 'findings_by_status')
            return builtInData.map((e) => ({ ...e, status_key: e.status, status: findingStatuses.label(str(e.status)) }));
        if (widget.data_source === 'testcase_detection')
            return builtInData.filter((e) => typeof e.count === 'number' && e.count > 0)
                .map((e) => ({ ...e, result_key: e.result, result: detection.label(str(e.result)), _color: detection.color(str(e.result)) }));
        return builtInData;
    }, [builtInData, widget.data_source, findingStatuses, detection]);

    if (widget.data_source === 'custom_query') {
        return {
            data: customData?.data || null,
            series: customData?.series,
            mode: customData?.mode,
            query: {
                isError: customQuery.isError, isLoading: customQuery.isLoading,
                error: customQuery.error, refetch: customQuery.refetch,
            },
        };
    }
    return { data, query: builtIn.query };
}

/** Built-in /stats rows are typed per endpoint; the charts read them by key. */
function asRows<T extends object>(rows: T[] | null | undefined): ChartRow[] | null {
    return (rows as ChartRow[] | null | undefined) || null;
}

function useWidgetChartData(dataSource: string, engagementId: string | null): { rows: ChartRow[] | null; query: QueryState } {
    // CRITICAL: useMemo creates stable param objects. engagementId narrows
    // every built-in chart to the dashboard's engagement scope.
    const stableParams = useMemo(() => ({ ...chartWindow(), engagementId: engagementId ?? undefined }), [engagementId]);
    const timelineParams = useMemo(() => ({ days: 30, engagementId: engagementId ?? undefined }), [engagementId]);

    const skip = dataSource === '__none__';

    // One request per widget: each hook is enabled only for its own data
    // source. (Passing undefined params didn't disable the others — they
    // still fetched, under a different key, for every chart on the page.)
    const on = (source: string) => ({ enabled: !skip && dataSource === source });
    const severityQ = useSeverityDistribution(stableParams, on('severity_distribution'));
    const engStatusQ = useEngagementStatus(stableParams, on('engagement_status'));
    const findingStatusQ = useFindingsByStatus(stableParams, on('findings_by_status'));
    const timelineQ = useFindingsTimeline(timelineParams, on('findings_timeline'));
    const engTypesQ = useEngagementTypeStats(stableParams, on('engagement_types'));
    const cleanupQ = useCleanupStats(stableParams, on('cleanup_status'));
    const activityQ = useUserActivity(stableParams, on('top_contributors'));
    const tcStatsQ = useTestCaseStats(stableParams, { enabled: !skip && (dataSource === 'testcase_coverage' || dataSource === 'testcase_detection') });
    const catStatsQ = useFindingsByCategory(stableParams, on('findings_by_category'));

    if (skip) return { rows: null, query: IDLE_QUERY };

    const state = (q: QueryState): QueryState => ({ isError: q.isError, isLoading: q.isLoading, error: q.error, refetch: q.refetch });

    switch (dataSource) {
        case 'severity_distribution': return { rows: asRows(severityQ.data?.distribution), query: state(severityQ) };
        case 'engagement_status': return { rows: asRows(engStatusQ.data?.distribution), query: state(engStatusQ) };
        case 'findings_by_status': return { rows: asRows(findingStatusQ.data?.statuses), query: state(findingStatusQ) };
        case 'findings_timeline': return { rows: asRows(timelineQ.data?.timeline), query: state(timelineQ) };
        case 'engagement_types': return { rows: asRows(engTypesQ.data?.types), query: state(engTypesQ) };
        case 'cleanup_status': return { rows: asRows(cleanupQ.data?.distribution), query: state(cleanupQ) };
        case 'top_contributors': return {
            rows: (activityQ.data?.top_contributors || null)?.map((r) => ({ ...r, display: r.full_name || r.username || '—' })) ?? null,
            query: state(activityQ),
        };
        case 'testcase_coverage': return { rows: asRows(tcStatsQ.data?.by_category), query: state(tcStatsQ) };
        case 'testcase_detection': return { rows: asRows(tcStatsQ.data?.by_detection), query: state(tcStatsQ) };
        case 'findings_by_category': return { rows: asRows(catStatsQ.data?.categories), query: state(catStatsQ) };
        default: return { rows: null, query: IDLE_QUERY };
    }
}

/** The shell a composite / custom widget shows while its data is failed or
 *  still loading, else null (render the widget). */
function pendingShell(widget: DashboardWidgetDef, resolved: ResolvedChart, isEditing?: boolean, onRemove?: () => void): ReactNode {
    if (resolved.query.isError) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <WidgetError query={resolved.query} title="Couldn't load chart data" />
            </WidgetShell>
        );
    }
    if (resolved.query.isLoading) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <WidgetLoading />
            </WidgetShell>
        );
    }
    return null;
}

// ── Helper: identify the label key for each data source ──────────

function getDataKey(widget: DashboardWidgetDef): string {
    if (widget.data_source === 'custom_query') return 'label';
    switch (widget.data_source) {
        case 'severity_distribution': return 'severity';
        case 'engagement_status': return 'status';
        case 'findings_by_status': return 'status';
        case 'engagement_types': return 'type';
        case 'cleanup_status': return 'status';
        case 'top_contributors': return 'display';
        case 'testcase_coverage': return 'category';
        case 'testcase_detection': return 'result';
        case 'findings_by_category': return 'category';
        default: return 'name';
    }
}

// ── Helper: color per bar/cell ───────────────────────────────────

function getColor(widget: DashboardWidgetDef, entry: ChartRow, index: number, findingStatuses: FindingStatuses): string {
    if (widget.data_source === 'custom_query') return ACCENT_COLORS[index % ACCENT_COLORS.length];
    switch (widget.data_source) {
        case 'severity_distribution': return severityHex(str(entry.severity)) || ACCENT_COLORS[index % ACCENT_COLORS.length];
        case 'engagement_status': return ENGAGEMENT_STATUS_HEX[String(entry.status)] || ACCENT_COLORS[index % ACCENT_COLORS.length];
        case 'findings_by_status': return findingStatuses.get(str(entry.status_key ?? entry.status))?.color || ACCENT_COLORS[index % ACCENT_COLORS.length];
        case 'cleanup_status': return CLEANUP_STATUS_HEX[String(entry.status)] || ACCENT_COLORS[index % ACCENT_COLORS.length];
        case 'testcase_detection': return str(entry._color) || ACCENT_COLORS[index % ACCENT_COLORS.length];
        default: return widgetConfig(widget)?.colors?.[String(entry[getDataKey(widget)])] || ACCENT_COLORS[index % ACCENT_COLORS.length];
    }
}


// ══════════════════════════════════════════════════════════════════
//  P4/P5 — new widget flavors (heatmap, scatter, ratio, delta, overlay)
// ══════════════════════════════════════════════════════════════════

/** Given an array of {value: number} entries (or {value} shaped rows),
 *  return the numeric sum. Used by ratio/percentage/delta collapsors. */
function sumValues(rows: Array<{ value?: number }> | null | undefined): number {
    if (!rows) return 0;
    return rows.reduce((s, r) => s + (typeof r.value === 'number' ? r.value : 0), 0);
}

/** Pearson correlation coefficient for two parallel numeric arrays. */
function pearsonR(xs: number[], ys: number[]): number {
    const n = Math.min(xs.length, ys.length);
    if (n < 2) return 0;
    const mx = xs.slice(0, n).reduce((a, b) => a + b, 0) / n;
    const my = ys.slice(0, n).reduce((a, b) => a + b, 0) / n;
    let num = 0, dx = 0, dy = 0;
    for (let i = 0; i < n; i++) {
        const a = xs[i] - mx, b = ys[i] - my;
        num += a * b;
        dx += a * a;
        dy += b * b;
    }
    const denom = Math.sqrt(dx * dy);
    return denom === 0 ? 0 : num / denom;
}

// Heatmap — consumes 2D group_by results. Each row carries `labels: [x, y]`
// and `value`. We pivot to a matrix and colour cells by intensity.
function HeatmapWidget({ widget, isEditing, onRemove }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void;
}) {
    const resolved = useResolvedChartData(widget);
    const raw = resolved.data;
    const pending = pendingShell(widget, resolved, isEditing, onRemove);
    if (pending) return pending;
    const cells: QueryResultRow[] = Array.isArray(raw) ? raw : [];
    // Extract axis dims from the first row's labels[]; skip if not 2D.
    if (!cells.length || !Array.isArray(cells[0]?.labels) || cells[0].labels.length < 2) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <p className="text-slate-500 text-xs italic text-center py-4">
                    Heatmap needs a 2D group-by (e.g. severity × status).
                </p>
            </WidgetShell>
        );
    }
    const xVals = Array.from(new Set(cells.map(c => rowLabels(c)[0])));
    const yVals = Array.from(new Set(cells.map(c => rowLabels(c)[1])));
    // Map cellKey → value
    const grid: Record<string, number | undefined> = {};
    let maxVal = 0;
    for (const c of cells) {
        const k = `${rowLabels(c)[0]}||${rowLabels(c)[1]}`;
        grid[k] = c.value;
        if (c.value !== undefined && c.value > maxVal) maxVal = c.value;
    }
    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            <div className="overflow-x-auto max-w-full">
                <table className="w-full text-[10px] border-collapse">
                    <thead>
                        <tr>
                            <th className="p-1 text-left text-slate-500"></th>
                            {xVals.map(x => (
                                <th key={String(x)} className="p-1 text-slate-400 font-medium text-center">{String(x)}</th>
                            ))}
                        </tr>
                    </thead>
                    <tbody>
                        {yVals.map(y => (
                            <tr key={String(y)}>
                                <td className="p-1 text-slate-400 font-medium whitespace-nowrap pr-2">{String(y)}</td>
                                {xVals.map(x => {
                                    const v = grid[`${x}||${y}`] || 0;
                                    const alpha = maxVal === 0 ? 0 : v / maxVal;
                                    return (
                                        <td
                                            key={String(x)}
                                            className="p-1 text-center text-white font-mono rounded"
                                            style={{ backgroundColor: `rgba(139, 92, 246, ${0.15 + alpha * 0.75})` }}
                                            title={`${y} × ${x}: ${v}`}
                                        >
                                            {v || ''}
                                        </td>
                                    );
                                })}
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        </WidgetShell>
    );
}

// Scatter widget: consumes composite results (2+ queries with a shared
// bucket key). Bucket keys come from group_by columns; we join on the
// primary label. Shows Pearson r underneath.
function ScatterWidget({ widget, isEditing, onRemove }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void;
}) {
    const resolved = useResolvedChartData(widget);
    const raw = resolved.data;
    const pending = pendingShell(widget, resolved, isEditing, onRemove);
    if (pending) return pending;
    // Composite response? { results: [{data:[...]}, {data:[...]}] } lives on `raw`.
    const results = compositeResults(raw);
    if (!results || results.length < 2) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <p className="text-slate-500 text-xs italic text-center py-4">
                    Scatter needs a composite widget with at least 2 sub-queries.
                </p>
            </WidgetShell>
        );
    }
    const A: QueryResultRow[] = results[0].data || [];
    const B: QueryResultRow[] = results[1].data || [];
    const byLabel = new Map<string | undefined, { x?: number; y?: number }>();
    for (const r of A) byLabel.set(r.label, { ...(byLabel.get(r.label) || {}), x: r.value });
    for (const r of B) byLabel.set(r.label, { ...(byLabel.get(r.label) || {}), y: r.value });
    const points = Array.from(byLabel.entries())
        .filter(([, v]) => v.x !== undefined && v.y !== undefined)
        .map(([label, v]) => ({ label, x: v.x!, y: v.y! }));
    const r = pearsonR(points.map(p => p.x), points.map(p => p.y));
    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            <ResponsiveContainer width="100%" height={200}>
                <ScatterChart>
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                    <XAxis dataKey="x" name="A" stroke="#94a3b8" fontSize={10} />
                    <YAxis dataKey="y" name="B" stroke="#94a3b8" fontSize={10} />
                    <ZAxis range={[60, 60]} />
                    <Tooltip {...TOOLTIP_STYLE} cursor={{ strokeDasharray: '3 3' }} />
                    <Scatter data={points} fill="#8b5cf6" />
                </ScatterChart>
            </ResponsiveContainer>
            <div className="text-center mt-1 text-[11px] text-slate-400">
                Pearson r = <span className={r > 0.3 ? 'text-green-400 font-semibold' : r < -0.3 ? 'text-red-400 font-semibold' : 'text-slate-400'}>{r.toFixed(3)}</span>
                <span className="ml-2 text-slate-600">({points.length} points)</span>
            </div>
        </WidgetShell>
    );
}

// Ratio / Percentage: sum(query0.data) op sum(query1.data). Rendered as a
// giant stat card. Zero-denominator surfaces as em-dash.
function RatioWidget({ widget, isEditing, onRemove, mode }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void; mode: 'ratio' | 'percentage';
}) {
    const resolved = useResolvedChartData(widget);
    const pending = pendingShell(widget, resolved, isEditing, onRemove);
    if (pending) return pending;
    const results = compositeResults(resolved.data);
    if (!results || results.length < 2) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <p className="text-slate-500 text-xs italic text-center py-4">
                    {mode === 'ratio' ? 'Ratio' : 'Percentage'} needs 2 sub-queries in config.queries.
                </p>
            </WidgetShell>
        );
    }
    const a = sumValues(results[0].data);
    const b = sumValues(results[1].data);
    let display = '—';
    if (b !== 0) {
        const v = mode === 'ratio' ? a / b : (a / b) * 100;
        display = mode === 'ratio' ? v.toFixed(2) : `${v.toFixed(1)}%`;
    }
    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            <div className="text-center py-6">
                <div className="text-4xl font-bold text-white">{display}</div>
                <div className="text-[10px] text-slate-500 uppercase tracking-wider mt-2">
                    {formatValue(a)} of {formatValue(b)}
                </div>
            </div>
        </WidgetShell>
    );
}

// Delta: results[0] = current period, results[1] = previous period.
// Show current + percent-change chip.
function DeltaWidget({ widget, isEditing, onRemove }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void;
}) {
    const resolved = useResolvedChartData(widget);
    const pending = pendingShell(widget, resolved, isEditing, onRemove);
    if (pending) return pending;
    const results = compositeResults(resolved.data);
    if (!results || results.length < 2) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <p className="text-slate-500 text-xs italic text-center py-4">
                    Delta needs 2 sub-queries (current + previous period).
                </p>
            </WidgetShell>
        );
    }
    const curr = sumValues(results[0].data);
    const prev = sumValues(results[1].data);
    const delta = prev === 0 ? null : ((curr - prev) / prev) * 100;
    const arrow = delta === null ? '' : delta > 0 ? '▲' : delta < 0 ? '▼' : '=';
    const color = delta === null ? 'text-slate-500' : delta > 0 ? 'text-red-400' : 'text-green-400';
    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            <div className="text-center py-6">
                <div className="text-4xl font-bold text-white">{formatValue(curr)}</div>
                <div className={`mt-2 text-sm font-semibold ${color}`}>
                    {arrow} {delta === null ? 'no baseline' : `${Math.abs(delta).toFixed(1)}%`}
                </div>
                <div className="text-[10px] text-slate-500 uppercase tracking-wider mt-1">
                    vs previous ({formatValue(prev)})
                </div>
            </div>
        </WidgetShell>
    );
}

// Overlay time-series: multiple sub-queries with time_bucket → LineChart
// with one Line per sub-query, joined on the shared date key.
function OverlayWidget({ widget, isEditing, onRemove }: {
    widget: DashboardWidgetDef; isEditing?: boolean; onRemove?: () => void;
}) {
    const resolved = useResolvedChartData(widget);
    const pending = pendingShell(widget, resolved, isEditing, onRemove);
    if (pending) return pending;
    const results = compositeResults(resolved.data);
    if (!results || results.length < 2) {
        return (
            <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
                <p className="text-slate-500 text-xs italic text-center py-4">
                    Overlay needs 2+ time-series sub-queries.
                </p>
            </WidgetShell>
        );
    }
    // Merge on `date` key. Each sub-query contributes a column named
    // ``s${i}`` for the line to reference.
    const dateMap: Record<string, Record<string, number | string>> = {};
    results.forEach((r, i) => {
        (r.data || []).forEach((row) => {
            const d = row.date;
            if (!d) return;
            if (!dateMap[d]) dateMap[d] = { date: d };
            dateMap[d][`s${i}`] = row.value || 0;
        });
    });
    const merged = Object.values(dateMap).sort((a, b) => String(a.date).localeCompare(String(b.date)));
    const labels = widgetConfig(widget)?.series_labels || results.map((_, i) => `Series ${i + 1}`);
    return (
        <WidgetShell widget={widget} isEditing={isEditing} onRemove={onRemove}>
            <ResponsiveContainer width="100%" height={200}>
                <LineChart data={merged}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                    <XAxis
                        dataKey="date"
                        tickFormatter={(v: string) => v ? format(parseDateOnly(v), 'MMM d') : ''}
                        stroke="#94a3b8"
                        fontSize={10}
                    />
                    <YAxis stroke="#94a3b8" fontSize={10} />
                    <Tooltip {...TOOLTIP_STYLE} />
                    <Legend wrapperStyle={{ fontSize: 10 }} />
                    {results.map((_, i) => (
                        <Line
                            key={i}
                            type="monotone"
                            dataKey={`s${i}`}
                            name={labels[i] || `Series ${i + 1}`}
                            stroke={ACCENT_COLORS[i % ACCENT_COLORS.length]}
                            strokeWidth={2}
                            dot={false}
                        />
                    ))}
                </LineChart>
            </ResponsiveContainer>
        </WidgetShell>
    );
}
