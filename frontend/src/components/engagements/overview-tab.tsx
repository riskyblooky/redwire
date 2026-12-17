/**
 * overview-tab.tsx — Engagement Overview Tab
 *
 * Renders the "Overview" tab on the engagement detail page. Displays:
 *  - Stats cards (findings count, test cases, assets, evidence)
 *  - Finding timeline sparkline chart (via Recharts AreaChart)
 *  - Engagement metadata (type, status, scope, dates, client info)
 *  - Team preview with avatar carousel
 *  - Recent activity feed (latest engagement actions)
 *  - Skills radar card (delegated to EngagementSkillsOverviewCard)
 *  - Infrastructure card: assigned servers / domains (EngagementInfraOverviewCard, infra_view)
 *
 * Props are injected by the parent page.tsx, which acts as the controller
 * for all cross-tab state (edit/delete callbacks, client detail modal, etc).
 */
'use client';

import { Skeleton } from '@/components/ui/skeleton';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { QueryError } from '@/components/ui/query-error';
import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Target, CheckSquare, FileText, Pencil, Trash2, Users, Calendar, Flag, AlertCircle, TrendingUp, Building2, Eye, Clock, Mail, User, Activity as ActivityIcon, History as HistoryIcon, Upload, Plus } from 'lucide-react';
import { cn, parseDateOnly, parseUTCDate } from '@/lib/utils';
import { useFindingsTimeline } from '@/lib/hooks/use-stats';
import { useEngagementCounts } from '@/lib/hooks/use-engagements';
import { useEngagementTypes } from '@/lib/hooks/use-engagement-types';
import { usePermission } from '@/lib/hooks/use-permissions';
import { EngagementClientDialog } from '@/components/engagements/engagement-client-dialog';
import { CustomFieldsDisplay } from '@/components/custom-fields/custom-fields-display';
import { UserAvatar } from '@/components/ui/user-avatar';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { EngagementSkillsOverviewCard } from '@/components/engagements/engagement-skills-overview-card';
import { EngagementInfraOverviewCard } from '@/components/engagements/engagement-infra-overview-card';

import { formatDistanceToNow } from 'date-fns';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
    ResponsiveContainer,
    AreaChart,
    Area,
    Tooltip,
} from 'recharts';
import { ENGAGEMENT_STATUS_LABELS } from '@/lib/engagement-status';
import { userRefAvatar, userRefName } from '@/lib/user-ref';
import { useRecentActivity, type ActivityLog as DiscussionActivityLog } from '@/lib/hooks/use-discussions';
import { resourceLink } from '@/lib/resource-link';
import { openThreadFromLog } from './logs-tab';
import { resourceTypeIcons, resourceTypeColors, actionLabel } from '@/lib/activity-style';
import { formatDate, formatDayMonth } from '@/lib/dates';
import { activate } from '@/lib/a11y';
import type { EngagementDetail } from './types';

// Types
type ActivityLog = DiscussionActivityLog;

/** Where an activity row opens. Comment / thread rows carry the thread id,
 *  resolved on click by openThreadFromLog (see the logs tab). */
const isThreadLog = (type?: string) => type === 'comment' || type === 'thread';

/**
 * OverviewTab — Main component for the engagement overview.
 *
 * Fetches its own data (findings, test cases, activity logs, timeline)
 * and renders a dashboard-style layout. Cross-tab actions like edit,
 * delete, and view-client-detail are delegated to the parent via callbacks.
 */
interface OverviewTabProps {
    engagement: EngagementDetail;
    engagementId: string;
    onTabChange: (tab: string) => void;
    onEdit: () => void;
    onDelete: () => void;
    canEditEngagement: boolean;
    canDeleteEngagement: boolean;
    onViewClientDetail?: () => void;
}


export function OverviewTab({ engagement, engagementId, onTabChange, onEdit, onDelete, canEditEngagement, canDeleteEngagement, onViewClientDetail }: OverviewTabProps) {
    const router = useRouter();

    const [clientPickerOpen, setClientPickerOpen] = useState(false);

    // Data hooks
    // Summary stats come from the lightweight counts endpoint — the overview
    // never needs the full findings / test-case lists.
    const countsQuery = useEngagementCounts(engagementId);
    const counts = countsQuery.data;
    const canImport = usePermission(engagementId, 'asset_create');
    const timelineQuery = useFindingsTimeline({ engagementId, days: 30 });
    const timelineData = timelineQuery.data;
    const { data: engagementTypes = [] } = useEngagementTypes();

    const typeLabels: Record<string, string> = {};
    engagementTypes.forEach((t) => { typeLabels[t.name] = t.description || t.name; });

    const activityQuery = useRecentActivity(engagementId);
    const activities = activityQuery.data ?? [];

    // Stats
    const getDuration = () => {
        if (!engagement?.start_date || !engagement?.end_date) return '—';
        const start = new Date(engagement.start_date);
        const end = new Date(engagement.end_date);
        const days = Math.ceil((end.getTime() - start.getTime()) / (1000 * 60 * 60 * 24));
        return `${days} days`;
    };

    const findingStats = {
        critical: counts?.findings_critical ?? 0,
        total: counts?.findings ?? 0,
    };

    const testCaseStats = {
        total: counts?.testcases ?? 0,
        executed: counts?.testcases_executed ?? 0,
    };
    // The counts leave out what the caller can't view; say so rather than 0.
    const noFindingAccess = !!counts && counts.findings === undefined;
    const noTestCaseAccess = !!counts && counts.testcases === undefined;
    // A failed counts request must not read as "0 critical findings".
    const countsFailed = countsQuery.isError;
    const countsLoading = countsQuery.isLoading;

    return (
        <>
        <div className="space-y-6">
            {/* Header Actions */}
            <div className="flex items-center justify-between bg-slate-900/40 p-4 rounded-xl border border-slate-800 backdrop-blur-xs">
                <div className="flex items-center gap-4">
                    <div className="p-2 rounded-lg bg-primary/10 border border-primary/20">
                        <Target className="h-5 w-5 text-primary" />
                    </div>
                    <div>
                        <h3 className="text-lg font-semibold text-white">Engagement Overview</h3>
                        <p className="text-sm text-slate-400">View and manage engagement metadata</p>
                    </div>
                </div>
                <div className="flex gap-2">
                    {/* Import scanner output pre-scoped to this engagement.
                        Opens the wizard at /imports?engagement=<id>, which
                        pre-fills the target and hides the engagement
                        selector. Shown with asset_create, which the import
                        itself requires (routers/imports.py). */}
                    {canImport && (
                    <Button
                        onClick={() => router.push(`/imports?engagement=${engagementId}`)}
                        variant="outline"
                        className="border-slate-700 bg-slate-800/50 hover:bg-slate-800 text-slate-300"
                    >
                        <Upload className="h-4 w-4 mr-2" />
                        Import
                    </Button>
                    )}
                    {canEditEngagement && (
                        <Button onClick={onEdit} variant="outline" className="border-slate-700 bg-slate-800/50 hover:bg-slate-800 text-slate-300">
                            <Pencil className="h-4 w-4 mr-2" />Edit Engagement
                        </Button>
                    )}
                    {canDeleteEngagement && (
                        <Button onClick={onDelete} variant="outline" className="border-red-500/30 bg-red-500/5 hover:bg-red-500/10 text-red-400">
                            <Trash2 className="h-4 w-4 mr-2" />Delete
                        </Button>
                    )}
                </div>
            </div>

            {/* Top Stats Hub */}
            {countsFailed && (
                <QueryError compact title="Couldn't load the engagement's counts" error={countsQuery.error}
                    onRetry={() => { void countsQuery.refetch(); }} className="rounded-xl border border-border bg-card" />
            )}
            <div className="grid gap-6 md:grid-cols-4">
                <Card className="border-slate-800 bg-linear-to-br from-slate-900 to-slate-950 shadow-xl overflow-hidden relative">
                    <div className="absolute top-0 right-0 w-24 h-24 bg-red-500/5 rounded-full blur-3xl -mr-12 -mt-12" />
                    <CardHeader className="pb-2">
                        <CardDescription className="flex items-center gap-2"><AlertCircle className="h-3 w-3 text-red-500" />Critical Findings</CardDescription>
                    </CardHeader>
                    <CardContent>
                        {countsLoading ? <Skeleton className="h-9 w-12" /> : (
                        <div className="text-3xl font-bold text-white">{noFindingAccess || countsFailed ? '—' : findingStats.critical}</div>
                        )}
                        <p className="text-xs text-slate-500 mt-1">{countsFailed ? "Couldn't load" : noFindingAccess ? 'No access to findings' : 'Requires immediate attention'}</p>
                    </CardContent>
                </Card>

                <Card className="border-slate-800 bg-linear-to-br from-slate-900 to-slate-950 shadow-xl overflow-hidden relative">
                    <CardHeader className="pb-0">
                        <div className="flex items-center justify-between">
                            <CardDescription className="flex items-center gap-2"><TrendingUp className="h-3 w-3 text-primary" />Finding Discovery</CardDescription>
                            <Badge variant="outline" className="text-[10px] bg-primary/10 text-primary border-none">LAST 30 DAYS</Badge>
                        </div>
                    </CardHeader>
                    <CardContent className="p-0 h-[80px] mt-4">
                        {timelineQuery.isError ? (
                            <div role="alert" className="flex h-full items-center justify-center gap-1.5 text-xs text-muted-foreground">
                                Couldn&apos;t load.
                                <button type="button" onClick={() => { void timelineQuery.refetch(); }}
                                    className="font-semibold text-primary hover:underline">Retry</button>
                            </div>
                        ) : (
                        <ResponsiveContainer width="100%" height="100%">
                            <AreaChart data={timelineData?.timeline || []} margin={{ top: 0, right: 0, left: 0, bottom: 0 }}>
                                <defs>
                                    <linearGradient id="colorCount" x1="0" y1="0" x2="0" y2="1">
                                        <stop offset="5%" stopColor="#a855f7" stopOpacity={0.3} />
                                        <stop offset="95%" stopColor="#a855f7" stopOpacity={0} />
                                    </linearGradient>
                                </defs>
                                <Area type="monotone" dataKey="count" stroke="#a855f7" fillOpacity={1} fill="url(#colorCount)" strokeWidth={2} isAnimationActive={true} />
                                <Tooltip content={({ active, payload }) => {
                                    if (active && payload && payload.length) {
                                        return (<div className="bg-slate-900 border border-slate-800 p-2 rounded-lg shadow-xl text-xs"><p className="text-slate-400 font-medium">{payload[0].payload.date}</p><p className="text-white font-bold">{payload[0].value} findings</p></div>);
                                    }
                                    return null;
                                }} />
                            </AreaChart>
                        </ResponsiveContainer>
                        )}
                    </CardContent>
                </Card>

                <Card className="border-slate-800 bg-linear-to-br from-slate-900 to-slate-950 shadow-xl overflow-hidden relative">
                    <div className="absolute top-0 right-0 w-24 h-24 bg-blue-500/5 rounded-full blur-3xl -mr-12 -mt-12" />
                    <CardHeader className="pb-2">
                        <CardDescription className="flex items-center gap-2"><CheckSquare className="h-3 w-3 text-blue-500" />Test Progress</CardDescription>
                    </CardHeader>
                    <CardContent>
                        {countsLoading ? (<>
                            <Skeleton className="h-9 w-16" />
                            <Skeleton className="h-1 mt-3 rounded-full" />
                        </>) : noTestCaseAccess || countsFailed ? (<>
                            <div className="text-3xl font-bold text-white">—</div>
                            <p className="text-xs text-slate-500 mt-1">{countsFailed ? "Couldn't load" : 'No access to test cases'}</p>
                        </>) : (<>
                        <div className="text-3xl font-bold text-white">{testCaseStats.total > 0 ? Math.round((testCaseStats.executed / testCaseStats.total) * 100) : 0}%</div>
                        <div className="w-full bg-slate-800 h-1 mt-3 rounded-full overflow-hidden">
                            <div className="bg-blue-500 h-full rounded-full transition-all duration-500" style={{ width: `${testCaseStats.total > 0 ? (testCaseStats.executed / testCaseStats.total) * 100 : 0}%` }} />
                        </div>
                        </>)}
                    </CardContent>
                </Card>

                <Card className="border-slate-800 bg-linear-to-br from-slate-900 to-slate-950 shadow-xl overflow-hidden relative">
                    <div className="absolute top-0 right-0 w-24 h-24 bg-green-500/5 rounded-full blur-3xl -mr-12 -mt-12" />
                    <CardHeader className="pb-2">
                        <CardDescription className="flex items-center gap-2"><Calendar className="h-3 w-3 text-green-500" />Time Remaining</CardDescription>
                    </CardHeader>
                    <CardContent>
                        <div className="text-3xl font-bold text-white">{getDuration()}</div>
                        <p className="text-xs text-slate-500 mt-1">Assessment window</p>
                    </CardContent>
                </Card>
            </div>

            <div className="grid gap-6 md:grid-cols-3">
                {/* Left Column: Metadata */}
                <div className="md:col-span-1 space-y-6">
                    <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                        <CardHeader className="pb-3 border-b border-slate-800/50">
                            <CardTitle className="text-sm font-medium text-slate-400 flex items-center gap-2"><FileText className="h-4 w-4" />Engagement Specs</CardTitle>
                        </CardHeader>
                        <CardContent className="pt-4 space-y-5">
                            <div className="flex items-center justify-between">
                                <span className="text-sm text-slate-500">Assessment Type</span>
                                <span className="text-sm text-white font-medium">{typeLabels[engagement.engagement_type] || engagement.engagement_type}</span>
                            </div>
                            <Separator className="bg-slate-800/50" />
                            <div className="space-y-3">
                                <div className="flex items-center gap-3">
                                    <div className="p-1.5 rounded-md bg-green-500/10"><Calendar className="h-3.5 w-3.5 text-green-500" /></div>
                                    <div><p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Start Date</p><p className="text-sm text-white">{engagement.start_date ? formatDate(parseDateOnly(engagement.start_date)) : '—'}</p></div>
                                </div>
                                <div className="flex items-center gap-3">
                                    <div className="p-1.5 rounded-md bg-red-500/10"><Calendar className="h-3.5 w-3.5 text-red-500" /></div>
                                    <div><p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">End Date</p><p className="text-sm text-white">{engagement.end_date ? formatDate(parseDateOnly(engagement.end_date)) : '—'}</p></div>
                                </div>
                            </div>
                            {engagement.phases && engagement.phases.length > 0 && (
                                <>
                                    <Separator className="bg-slate-800/50" />
                                    <div className="space-y-2">
                                        <p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Phases</p>
                                        {[...engagement.phases].sort((a, b) => a.sort_order - b.sort_order).map(ph => (
                                            <div key={ph.id} className="flex items-center justify-between gap-2">
                                                <span className="text-sm text-white">{ENGAGEMENT_STATUS_LABELS[ph.phase_name] || ph.phase_name}</span>
                                                <span className="text-xs text-slate-400 tabular-nums whitespace-nowrap">
                                                    {ph.planned_start ? formatDayMonth(new Date(ph.planned_start)) : '—'}
                                                    {' – '}
                                                    {ph.planned_end ? formatDayMonth(new Date(ph.planned_end)) : '—'}
                                                </span>
                                            </div>
                                        ))}
                                    </div>
                                </>
                            )}
                        </CardContent>
                    </Card>

                    {/* Client Information */}
                    <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-3 border-b border-slate-800/50">
                                <CardTitle className="text-sm font-medium text-slate-400 flex items-center justify-between">
                                    <div className="flex items-center gap-2"><Building2 className="h-4 w-4" />Client Information</div>
                                    <div className="flex items-center gap-1">
                                        {canEditEngagement && (
                                            <Button aria-label={engagement.client_name ? 'Edit client' : 'Assign client'} variant="ghost" size="icon" className="h-6 w-6 text-slate-500 hover:text-white" onClick={() => setClientPickerOpen(true)} title={engagement.client_name ? 'Edit client' : 'Assign client'}>
                                                <Pencil className="h-3.5 w-3.5" />
                                            </Button>
                                        )}
                                        {engagement.client && (
                                            <Button aria-label="View client" variant="ghost" size="icon" className="h-6 w-6 text-slate-500 hover:text-primary" onClick={() => onViewClientDetail?.()} title="View client">
                                                <Eye className="h-3.5 w-3.5" />
                                            </Button>
                                        )}
                                    </div>
                                </CardTitle>
                            </CardHeader>
                            <CardContent className="pt-4 space-y-4">
                                {!engagement.client_name ? (
                                    <div className="flex flex-col items-center justify-center py-4 text-center">
                                        <Building2 className="h-7 w-7 text-slate-600 mb-2" />
                                        <p className="text-sm text-slate-500">No client assigned</p>
                                        {canEditEngagement && (
                                            <Button variant="outline" size="sm" className="mt-3 border-slate-700 text-slate-300 hover:text-white" onClick={() => setClientPickerOpen(true)}>
                                                <Plus className="h-3.5 w-3.5 mr-1.5" /> Assign a client
                                            </Button>
                                        )}
                                    </div>
                                ) : (
                                <>
                                <div className={`flex items-center gap-3 ${engagement.client ? 'cursor-pointer group' : ''}`} {...(engagement.client ? activate(() => onViewClientDetail?.()) : {})}>
                                    <div className="p-1.5 rounded-md bg-indigo-500/10"><Building2 className="h-3.5 w-3.5 text-indigo-400" /></div>
                                    <div><p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Client</p><p className="text-sm text-white font-medium group-hover:text-primary transition-colors">{engagement.client_name}</p></div>
                                </div>
                                {engagement.client?.client_type && (
                                    <div className="flex items-center gap-3">
                                        <div className="p-1.5 rounded-md bg-primary/10"><Flag className="h-3.5 w-3.5 text-primary" /></div>
                                        <div><p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Type</p>
                                            <Badge className="mt-0.5 text-[10px] font-bold uppercase tracking-wider border" style={{ backgroundColor: `${engagement.client.client_type.color}15`, color: engagement.client.client_type.color, borderColor: `${engagement.client.client_type.color}30` }}>
                                                {engagement.client.client_type.name}
                                            </Badge>
                                        </div>
                                    </div>
                                )}
                                {engagement.client?.description && (
                                    <div className="flex items-start gap-3">
                                        <div className="p-1.5 rounded-md bg-slate-500/10 mt-0.5"><FileText className="h-3.5 w-3.5 text-slate-400" /></div>
                                        <div><p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Description</p><p className="text-sm text-slate-300 leading-relaxed line-clamp-3">{engagement.client.description}</p></div>
                                    </div>
                                )}
                                {engagement.client?.contact_name && (
                                    <div className="flex items-center gap-3">
                                        <div className="p-1.5 rounded-md bg-blue-500/10"><User className="h-3.5 w-3.5 text-blue-400" /></div>
                                        <div><p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Contact</p><p className="text-sm text-white">{engagement.client.contact_name}</p></div>
                                    </div>
                                )}
                                {engagement.client?.contact_email && (
                                    <div className="flex items-center gap-3">
                                        <div className="p-1.5 rounded-md bg-teal-500/10"><Mail className="h-3.5 w-3.5 text-teal-400" /></div>
                                        <div><p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Email</p><a href={`mailto:${engagement.client.contact_email}`} className="text-sm text-teal-400 hover:text-teal-300 transition-colors">{engagement.client.contact_email}</a></div>
                                    </div>
                                )}
                                </>
                                )}
                            </CardContent>
                        </Card>

                    {/* Team Assignments */}
                    <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                        <CardHeader className="pb-3 border-b border-slate-800/50">
                            <CardTitle className="text-sm font-medium text-slate-400 flex items-center justify-between">
                                <div className="flex items-center gap-2"><Users className="h-4 w-4" />Team Assignments</div>
                                <Badge variant="outline" className="text-[10px] h-5 bg-slate-800 border-slate-700 text-slate-400">{engagement.assigned_users?.length || 0}</Badge>
                            </CardTitle>
                        </CardHeader>
                        <CardContent className="pt-4">
                            {(!engagement.assignment_details || engagement.assignment_details.length === 0) ? (
                                <p className="text-xs text-slate-500 italic text-center py-2">No team members assigned</p>
                            ) : (
                                <div className="space-y-4">
                                    {engagement.assignment_details.slice(0, 4).map((assignment) => {
                                        const u = engagement.assigned_users?.find((user) => user.id === assignment.user_id);
                                        const displayName = u?.full_name || u?.username || `User ${assignment.user_id.slice(0, 8)}`;
                                        const isLeadRole = assignment.role?.name === 'Engagement Lead' || u?.role === 'admin' || u?.role === 'team_lead';
                                        return (
                                            <div key={assignment.user_id} className="flex items-center gap-3">
                                                <UserAvatar user={u} className="h-8 w-8 border border-slate-700" />
                                                <div className="overflow-hidden">
                                                    <p className="text-sm text-white font-medium truncate">{displayName}</p>
                                                    <p className="text-[11px] text-slate-500 truncate flex items-center gap-1.5">
                                                        {assignment.role?.name || 'Operator'}
                                                        {isLeadRole && <span className="text-amber-500 text-[10px] bg-amber-500/10 px-1 rounded">LEAD</span>}
                                                    </p>
                                                </div>
                                            </div>
                                        );
                                    })}
                                    {(engagement.assignment_details.length > 4) && (
                                        <div className="pt-2 border-t border-slate-800/50 text-center">
                                            <Button variant="link" className="text-xs text-primary h-auto p-0 hover:text-primary/80" onClick={() => onTabChange('team')}>
                                                View {engagement.assignment_details.length - 4} more members
                                            </Button>
                                        </div>
                                    )}
                                </div>
                            )}
                        </CardContent>
                    </Card>

                    <EngagementSkillsOverviewCard engagementId={engagement.id} />

                    <EngagementInfraOverviewCard engagementId={engagement.id} />
                </div>

                {/* Main Content Area */}
                <div className="md:col-span-2 space-y-6">
                    <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs overflow-hidden border-l-4 border-l-primary/40">
                        <CardHeader><CardTitle className="text-lg font-bold text-white">Description</CardTitle></CardHeader>
                        <CardContent>
                            {engagement.description
                                ? <MarkdownPreview value={engagement.description} />
                                : <p className="text-slate-400 text-sm italic">No description provided for this engagement.</p>}
                        </CardContent>
                    </Card>

                    <div className="grid gap-6 md:grid-cols-2">
                        <Card className="border-slate-800 bg-slate-900/50 border-t-2 border-t-blue-500/20">
                            <CardHeader className="pb-2"><CardTitle className="text-sm font-bold text-blue-400 uppercase tracking-tight">Scope</CardTitle></CardHeader>
                            <CardContent>
                                {engagement.scope
                                    ? <MarkdownPreview value={engagement.scope} />
                                    : <p className="text-slate-500 text-xs italic">No specific scope defined.</p>}
                            </CardContent>
                        </Card>
                        <Card className="border-slate-800 bg-slate-900/50 border-t-2 border-t-green-500/20">
                            <CardHeader className="pb-2"><CardTitle className="text-sm font-bold text-green-400 uppercase tracking-tight">Objectives</CardTitle></CardHeader>
                            <CardContent>
                                {engagement.objectives
                                    ? <MarkdownPreview value={engagement.objectives} />
                                    : <p className="text-slate-500 text-xs italic">No objectives defined.</p>}
                            </CardContent>
                        </Card>
                    </div>

                    {/* Custom Fields */}
                    <CustomFieldsDisplay entity="engagement" value={engagement.custom_fields} />

                    {/* Tags */}
                    {engagement.tags && engagement.tags.length > 0 && (
                        <Card className="border-slate-800 bg-slate-900/50 border-t-2 border-t-purple-500/20">
                            <CardHeader className="pb-2">
                                <CardTitle className="text-sm font-bold text-purple-400 uppercase tracking-tight">Tags</CardTitle>
                            </CardHeader>
                            <CardContent>
                                <div className="flex flex-wrap gap-1.5">
                                    {engagement.tags.map((tag: { id: string; name: string; color: string | null }) => (
                                        <Badge
                                            key={tag.id}
                                            variant="outline"
                                            className="text-[10px] font-medium border py-0.5"
                                            style={{
                                                backgroundColor: tag.color ? `${tag.color}18` : undefined,
                                                borderColor: tag.color ? `${tag.color}40` : undefined,
                                                color: tag.color ?? undefined,
                                            }}
                                        >
                                            <span
                                                className="inline-block w-1.5 h-1.5 rounded-full mr-1.5"
                                                style={{ backgroundColor: tag.color ?? undefined }}
                                            />
                                            {tag.name}
                                        </Badge>
                                    ))}
                                </div>
                            </CardContent>
                        </Card>
                    )}

                    {/* Recent Activity */}
                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs border-l-4 border-l-blue-500/30">
                        <CardHeader className="pb-3 flex flex-row items-center justify-between">
                            <div>
                                <CardTitle className="text-md font-bold text-white flex items-center gap-2"><ActivityIcon className="h-4 w-4 text-blue-400" />Recent Engagement Activity</CardTitle>
                                <CardDescription>Latest updates for this project</CardDescription>
                            </div>
                            <Button variant="ghost" size="sm" className="h-8 text-[11px] text-slate-500 hover:text-white" onClick={() => onTabChange('logs')}>View All</Button>
                        </CardHeader>
                        <CardContent>
                            <div className="space-y-4">
                                {activityQuery.isError ? (
                                    <QueryError compact title="Couldn't load recent activity" error={activityQuery.error}
                                        onRetry={() => { void activityQuery.refetch(); }} />
                                ) : activityQuery.isLoading ? (
                                    <TableRowsSkeleton rows={4} header={false} rowClassName="h-[60px]" label="Loading recent activity" />
                                ) : activities.length > 0 ? activities.map((activity: ActivityLog) => {
                                    const type = activity.resource_type?.toLowerCase();
                                    const Icon = resourceTypeIcons[type] || HistoryIcon;
                                    const thread = isThreadLog(type) && !!activity.resource_id;
                                    const link = thread ? null : resourceLink(type, activity.resource_id, activity.engagement_id, 'overview');
                                    const clickable = !!link || thread;
                                    const open = () => {
                                        if (link) router.push(link);
                                        else if (thread) openThreadFromLog(activity.resource_id!, engagementId, 'overview');
                                    };
                                    return (
                                        <div key={activity.id} className={cn("flex items-start gap-4 pb-4 border-b border-slate-800/50 last:border-0 last:pb-0 group transition-all duration-200", clickable && "cursor-pointer hover:bg-slate-800/20 -mx-2 px-2 rounded-lg")} {...(clickable ? activate(open) : {})}>
                                            <div className={`w-8 h-8 rounded-md flex items-center justify-center border shrink-0 ${resourceTypeColors[type] || 'bg-slate-800 text-slate-400 border-slate-700'}`}><Icon className="h-4 w-4" /></div>
                                            <div className="flex-1 min-w-0">
                                                <div className="flex items-center justify-between gap-2">
                                                    <p className="text-[10px] font-bold text-slate-500 uppercase tracking-wider truncate">{actionLabel(activity.action)}</p>
                                                    <span className="flex items-center gap-1 text-[9px] text-slate-600 shrink-0"><Clock className="h-2.5 w-2.5" />{formatDistanceToNow(parseUTCDate(activity.created_at), { addSuffix: true })}</span>
                                                </div>
                                                <p className="text-sm font-medium text-slate-200 group-hover:text-blue-400 transition-colors truncate">{activity.details}</p>
                                                <div className="flex items-center gap-2 mt-1">
                                                    <UserAvatar user={userRefAvatar(activity, 'actor')} userId={activity.actor ?? undefined} username={userRefName(activity, 'actor')} className="h-4 w-4" />
                                                    <span className="text-[11px] text-slate-500">{userRefName(activity, 'actor')}</span>
                                                    {activity.resource_name && (<><span className="text-slate-700 mx-1">•</span><span className="text-[11px] text-slate-600 truncate italic">{activity.resource_name}</span></>)}
                                                </div>
                                            </div>
                                        </div>
                                    );
                                }) : (
                                    <div className="text-center py-6 border border-dashed border-slate-800 rounded-lg"><p className="text-xs text-slate-500 italic">No recent activity recorded</p></div>
                                )}
                            </div>
                        </CardContent>
                    </Card>
                </div>
            </div>
        </div>
        <EngagementClientDialog
            open={clientPickerOpen}
            onOpenChange={setClientPickerOpen}
            engagementId={engagementId}
            currentClientId={engagement.client_id ?? engagement.client?.id ?? null}
            currentClientName={engagement.client_name ?? null}
        />
        </>
    );
}
