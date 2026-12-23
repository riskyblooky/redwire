'use client';

/**
 * The per-client analytics pieces of ClientStatsPanel, fed by
 * GET /clients/{id}/analytics (useClientAnalytics):
 *
 * - RemediationSummary (Overview): MTTR-by-severity chips and an
 *   open-finding ageing table (the remediation-rate KPI sits in the panel's
 *   KPI row).
 * - AnalyticsRangeControl + MonthlyTrend (Trends → By month): opened /
 *   closed bars and the open backlog line.
 * - DetectionCoverage (Trends): stacked detection outcomes per engagement
 *   with the detection-rate line.
 * - RepeatFindings (Recurring tab): finding history recorded by the
 *   engagements (repeat counts, per engagement, and each chain).
 * - RecurringTable (Recurring tab).
 *
 * Severity colours come from lib/severity; surfaces and text use slate /
 * semantic tokens; chart chrome reads the theme's CSS variables.
 */

import { useState } from 'react';
import Link from 'next/link';
import {
    Bar,
    CartesianGrid,
    ComposedChart,
    Legend,
    Line,
    ResponsiveContainer,
    Tooltip,
    XAxis,
    YAxis,
} from 'recharts';
import { Repeat, Target } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { TOOLTIP_STYLE } from '@/components/dashboard/chart-style';
import { SEVERITY_BADGE, SEVERITY_HEX } from '@/lib/severity';
import { CountLink } from '@/components/ui/count-link';
import { formatDate } from '@/lib/dates';
import { parseDateOnly, pluralize } from '@/lib/utils';
import type { AnalyticsRange, ClientAnalytics, RecurringFinding, RepeatChain } from '@/lib/hooks/use-clients';
import { RELATION_LABEL, outcomeTone } from '@/lib/finding-history';

const SEVERITY_ORDER = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'] as const;

/** Chart chrome on theme tokens, so grids and axes follow the palette. */
const GRID = 'hsl(var(--border))';
const AXIS = 'hsl(var(--muted-foreground))';

/** Detection outcome colours: the same hues the default detection results use. */
const OUTCOME = {
    detected: { label: 'Detected', color: '#10b981' },
    partial: { label: 'Partial', color: '#f59e0b' },
    missed: { label: 'Missed', color: '#ef4444' },
    not_assessed: { label: 'Not assessed', color: '#64748b' },
} as const;

const OPENED_COLOR = '#f97316';
const CLOSED_COLOR = '#10b981';
const BACKLOG_COLOR = '#06b6d4';

export function fmtDays(days: number | null | undefined): string {
    if (days === null || days === undefined) return '—';
    if (days < 1) return `${(days * 24).toFixed(1)}h`;
    return `${days.toFixed(1)}d`;
}

export function fmtPct(v: number | null | undefined): string {
    return v === null || v === undefined ? '—' : `${v.toFixed(1)}%`;
}

/** An engagement start date is wall-clock: read the date part, never shift it. */
function fmtStart(s: string | null): string {
    return s ? formatDate(parseDateOnly(s.slice(0, 10))) : 'no start date';
}

function shortLabel(s: string, max = 22): string {
    return s.length > max ? `${s.slice(0, max - 2)}…` : s;
}

function monthLabel(ym: string): string {
    const [y, m] = ym.split('-').map(Number);
    return new Date(y, m - 1, 1).toLocaleDateString(undefined, { month: 'short', year: '2-digit' });
}

// ───────────────────────────── Overview ─────────────────────────────

/** ``openHref``: the findings list of the open findings counted here, when
 *  the caller's list scope matches (the panel decides). The ageing buckets
 *  are age ranges the list can't filter on, so they don't link. */
export function RemediationSummary({ data, openHref }: { data: ClientAnalytics; openHref?: string | null }) {
    const r = data.remediation;
    return (
        <div className="space-y-3">
            <div className="rounded-lg border border-slate-800 bg-slate-900/30 p-3">
                <div className="text-[10px] uppercase tracking-wider text-slate-500 mb-2">
                    MTTR by severity <span className="normal-case tracking-normal text-muted-foreground">· raised → closed as fixed</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                    {SEVERITY_ORDER.map((sev) => {
                        const m = r.mttr_by_severity.find((x) => x.severity === sev);
                        return (
                            <Badge
                                key={sev}
                                variant="outline"
                                className={`text-[11px] font-normal ${SEVERITY_BADGE[sev]}`}
                                title={m?.count ? `Average over ${m.count} fixed ${pluralize(m.count, 'finding')}` : 'No fixed findings'}
                            >
                                {sev} · {fmtDays(m?.mttr_days)}
                            </Badge>
                        );
                    })}
                </div>
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-900/30 p-3">
                <div className="flex items-center justify-between mb-2">
                    <span className="text-[10px] uppercase tracking-wider text-slate-500">Open findings by age</span>
                    <CountLink href={openHref} className="text-[11px] text-muted-foreground">{r.open} open</CountLink>
                </div>
                <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                        <thead>
                            <tr className="text-slate-500 border-b border-slate-800">
                                <th className="text-left font-medium py-1.5 pr-2">Age</th>
                                {SEVERITY_ORDER.map((sev) => (
                                    <th key={sev} className="text-right font-medium py-1.5 px-2">
                                        <span className="inline-flex items-center gap-1">
                                            <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: SEVERITY_HEX[sev] }} />
                                            {sev.charAt(0) + sev.slice(1).toLowerCase()}
                                        </span>
                                    </th>
                                ))}
                                <th className="text-right font-medium py-1.5 pl-2">Total</th>
                            </tr>
                        </thead>
                        <tbody>
                            {r.ageing.map((b) => (
                                <tr key={b.bucket} className="border-b border-slate-800/50 last:border-0">
                                    <td className="py-1.5 pr-2 text-slate-300">{b.label}</td>
                                    {SEVERITY_ORDER.map((sev) => {
                                        const v = b.by_severity[sev] || 0;
                                        return (
                                            <td key={sev} className={`py-1.5 px-2 text-right font-mono ${v ? 'text-white' : 'text-slate-600'}`}>
                                                {v}
                                            </td>
                                        );
                                    })}
                                    <td className="py-1.5 pl-2 text-right font-mono text-white">{b.total}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    );
}

// ───────────────────────────── Trends: by month ─────────────────────────────

const PRESETS = [
    { months: 6, label: '6M' },
    { months: 12, label: '12M' },
    { months: 24, label: '24M' },
] as const;

function isoDay(d: Date): string {
    const p = (n: number) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** The first day of the month ``months - 1`` months back, to today. */
export function presetRange(months: number): AnalyticsRange {
    const now = new Date();
    return { from: isoDay(new Date(now.getFullYear(), now.getMonth() - (months - 1), 1)), to: isoDay(now) };
}

export function AnalyticsRangeControl({ value, onChange }: { value: AnalyticsRange; onChange: (r: AnalyticsRange) => void }) {
    const [from, setFrom] = useState(value.from ?? '');
    const [to, setTo] = useState(value.to ?? '');
    const active = PRESETS.find((p) => {
        const r = presetRange(p.months);
        return r.from === value.from && r.to === value.to;
    });
    const valid = !!from && !!to && from <= to;
    return (
        <div className="flex flex-wrap items-end gap-2">
            <div className="flex gap-1">
                {PRESETS.map((p) => (
                    <Button
                        key={p.months}
                        size="sm"
                        variant={active?.months === p.months ? 'default' : 'outline'}
                        className={active?.months === p.months ? 'h-7 text-xs' : 'h-7 text-xs border-slate-700 text-slate-400 hover:bg-accent'}
                        onClick={() => {
                            const r = presetRange(p.months);
                            setFrom(r.from ?? '');
                            setTo(r.to ?? '');
                            onChange(r);
                        }}
                    >
                        {p.label}
                    </Button>
                ))}
            </div>
            <div className="space-y-0.5">
                <Label htmlFor="client-analytics-from" className="text-[10px] text-muted-foreground">From</Label>
                <Input id="client-analytics-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)}
                    className="h-7 w-36 text-xs bg-slate-900 border-slate-700" />
            </div>
            <div className="space-y-0.5">
                <Label htmlFor="client-analytics-to" className="text-[10px] text-muted-foreground">To</Label>
                <Input id="client-analytics-to" type="date" value={to} onChange={(e) => setTo(e.target.value)}
                    className="h-7 w-36 text-xs bg-slate-900 border-slate-700" />
            </div>
            <Button size="sm" variant="outline" className="h-7 text-xs border-slate-700 text-slate-300 hover:bg-accent"
                disabled={!valid} onClick={() => onChange({ from, to })}>
                Apply
            </Button>
        </div>
    );
}

export function MonthlyTrend({ data }: { data: ClientAnalytics }) {
    const rows = data.monthly.map((m) => ({ ...m, label: monthLabel(m.month) }));
    const any = rows.some((m) => m.opened || m.closed || m.backlog);
    return (
        <div className="space-y-2">
            <p className="text-[10px] uppercase tracking-wider text-slate-500">
                Findings opened and closed per month, with the open backlog at month end
            </p>
            <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
                {!any ? (
                    <div className="text-center py-10 text-xs text-muted-foreground">No findings opened or open in this range.</div>
                ) : (
                    <ResponsiveContainer width="100%" height={240}>
                        <ComposedChart data={rows}>
                            <CartesianGrid strokeDasharray="3 3" stroke={GRID} />
                            <XAxis dataKey="label" stroke={AXIS} fontSize={11} />
                            <YAxis stroke={AXIS} fontSize={11} allowDecimals={false} />
                            <Tooltip
                                {...TOOLTIP_STYLE}
                                formatter={(v, name, item) => {
                                    if (name === 'Open backlog') {
                                        const share = (item?.payload as { critical_high_share?: number | null } | undefined)?.critical_high_share;
                                        return [share === null || share === undefined ? v : `${v} (${share.toFixed(0)}% critical/high)`, name];
                                    }
                                    return [v, name];
                                }}
                            />
                            <Legend wrapperStyle={{ fontSize: 11 }} />
                            <Bar dataKey="opened" name="Opened" fill={OPENED_COLOR} />
                            <Bar dataKey="closed" name="Closed" fill={CLOSED_COLOR} />
                            <Line type="monotone" dataKey="backlog" name="Open backlog" stroke={BACKLOG_COLOR} strokeWidth={2}
                                dot={{ fill: BACKLOG_COLOR, r: 3 }} />
                        </ComposedChart>
                    </ResponsiveContainer>
                )}
            </div>
            <p className="text-[10px] text-muted-foreground italic">
                Closed counts findings that entered a resolved status that month. A finding reopened since counts as open from when it was raised.
            </p>
        </div>
    );
}

// ───────────────────────────── Trends: detection ─────────────────────────────

export function DetectionCoverage({ data }: { data: ClientAnalytics }) {
    const engs = data.detection.engagements;
    const rows = engs.map((e) => ({
        label: shortLabel(e.name),
        detected: e.detected,
        partial: e.partial,
        missed: e.missed,
        not_assessed: e.not_assessed,
        executed: e.executed,
        rate: e.detection_rate,
    }));
    const overall = data.detection.overall;
    return (
        <div className="space-y-2">
            <div className="flex items-center justify-between gap-2 flex-wrap">
                <p className="text-[10px] uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                    <Target className="h-3 w-3" /> Detection coverage per engagement (chronological)
                </p>
                <span className="text-[11px] text-muted-foreground">
                    {overall.executed} of {overall.total} test cases executed · detection rate {fmtPct(overall.detection_rate)}
                </span>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
                {overall.total === 0 ? (
                    <div className="text-center py-10 text-xs text-muted-foreground">No test cases for this client yet.</div>
                ) : (
                    <ResponsiveContainer width="100%" height={240}>
                        <ComposedChart data={rows}>
                            <CartesianGrid strokeDasharray="3 3" stroke={GRID} />
                            <XAxis dataKey="label" stroke={AXIS} fontSize={11} />
                            <YAxis yAxisId="count" stroke={AXIS} fontSize={11} allowDecimals={false} />
                            <YAxis yAxisId="rate" orientation="right" stroke={AXIS} fontSize={11} domain={[0, 100]} unit="%" />
                            <Tooltip {...TOOLTIP_STYLE} formatter={(v, name) => [name === 'Detection rate' && typeof v === 'number' ? `${v}%` : v, name]} />
                            <Legend wrapperStyle={{ fontSize: 11 }} />
                            {(Object.keys(OUTCOME) as (keyof typeof OUTCOME)[]).map((k) => (
                                <Bar key={k} yAxisId="count" dataKey={k} name={OUTCOME[k].label} stackId="d" fill={OUTCOME[k].color} />
                            ))}
                            <Line yAxisId="rate" type="monotone" dataKey="rate" name="Detection rate" stroke={BACKLOG_COLOR}
                                strokeWidth={2} dot={{ fill: BACKLOG_COLOR, r: 3 }} connectNulls />
                        </ComposedChart>
                    </ResponsiveContainer>
                )}
            </div>
            <p className="text-[10px] text-muted-foreground italic">
                Detection rate = detected ÷ assessed (detected, partial or missed). Outcomes follow the detection results configured by your admin.
            </p>
        </div>
    );
}

// ───────────────────────────── Recurring ─────────────────────────────

export function RecurringTable({ data }: { data: ClientAnalytics }) {
    const groups = data.recurring;
    if (groups.length === 0) {
        return (
            <div className="text-center py-12 text-sm text-muted-foreground">
                <Repeat className="h-8 w-8 mx-auto mb-2 opacity-30" />
                No finding has come up in more than one engagement you can view.
            </div>
        );
    }
    return (
        <div className="space-y-2">
            <p className="text-xs text-muted-foreground">
                Findings raised in two or more engagements: made from the same template, or with the same title once
                case, punctuation and numbering such as &quot;(#24)&quot; are ignored. Only engagements whose findings you can view are included.
            </p>
            <div className="overflow-x-auto rounded-lg border border-slate-800">
                <table className="w-full text-xs">
                    <thead>
                        <tr className="text-slate-500 border-b border-slate-800 bg-slate-900/40">
                            <th className="text-left font-medium py-2 px-3">Finding</th>
                            <th className="text-left font-medium py-2 px-3">Severity</th>
                            <th className="text-left font-medium py-2 px-3">Engagements</th>
                            <th className="text-left font-medium py-2 px-3">Latest</th>
                        </tr>
                    </thead>
                    <tbody>
                        {groups.map((g) => <RecurringRow key={g.key} group={g} />)}
                    </tbody>
                </table>
            </div>
            {data.recurring_total > groups.length && (
                <p className="text-[11px] text-muted-foreground">Showing {groups.length} of {data.recurring_total}.</p>
            )}
        </div>
    );
}

function RecurringRow({ group: g }: { group: RecurringFinding }) {
    return (
        <tr className="border-b border-slate-800/50 last:border-0 align-top hover:bg-slate-800/30">
            <td className="py-2 px-3">
                <div className="text-white font-medium">{g.title}</div>
                <div className="text-[10px] text-muted-foreground mt-0.5">
                    {g.group_by === 'template' ? 'Same template' : 'Same title'} · {g.engagement_count} engagements
                </div>
            </td>
            <td className="py-2 px-3">
                <Badge variant="outline" className={`text-[10px] ${SEVERITY_BADGE[g.severity] ?? ''}`}>{g.severity}</Badge>
            </td>
            <td className="py-2 px-3">
                <div className="flex flex-wrap gap-1">
                    {g.engagements.map((e) => (
                        <Link
                            key={e.engagement_id}
                            href={`/engagements/${e.engagement_id}`}
                            title={`${fmtStart(e.start_date)} · ${e.status_label}`}
                            className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] transition-colors hover:bg-accent ${
                                e.open ? 'border-orange-500/40 text-orange-300' : 'border-slate-700 text-slate-300'}`}
                        >
                            <span className="truncate max-w-[10rem]">{e.name}</span>
                            <span className="text-muted-foreground">· {e.status_label}</span>
                        </Link>
                    ))}
                </div>
            </td>
            <td className="py-2 px-3">
                {g.still_open ? (
                    <Badge variant="outline" className="text-[10px] border-orange-500/40 text-orange-400 bg-orange-500/10">Still open</Badge>
                ) : (
                    <Badge variant="outline" className="text-[10px] border-emerald-500/40 text-emerald-400 bg-emerald-500/10">Resolved</Badge>
                )}
            </td>
        </tr>
    );
}

// ───────────────────────────── Repeat findings ─────────────────────────────

/** Finding history recorded by the client's engagements (docs/finding-history.md):
 *  how many earlier findings came back, were fixed or went untested, per
 *  engagement, and each finding's chain across engagements. */
export function RepeatFindings({ data }: { data: ClientAnalytics }) {
    const r = data.repeat;
    const recorded = r.counts.repeat + r.counts.fixed + r.counts.not_tested;
    if (!recorded && r.chains.length === 0) {
        return (
            <p className="text-xs text-muted-foreground">
                No engagement has recorded what became of an earlier finding yet: use Review previous findings on an
                engagement&apos;s Findings tab, or link findings from their Seen before panel.
            </p>
        );
    }
    const tiles: { label: string; value: number; tone: string }[] = [
        { label: 'Repeat findings', value: r.counts.repeat, tone: 'text-white' },
        { label: 'Still open', value: r.counts.still_open, tone: 'text-red-400' },
        { label: 'Re-found', value: r.counts.refound, tone: 'text-red-400' },
        { label: 'Partially fixed', value: r.counts.partially_fixed, tone: 'text-amber-400' },
        { label: 'Verified fixed', value: r.counts.fixed, tone: 'text-emerald-400' },
        { label: 'Not retested', value: r.counts.not_tested, tone: 'text-slate-400' },
    ];
    return (
        <div className="space-y-4">
            <div className="grid grid-cols-3 lg:grid-cols-6 gap-2">
                {tiles.map((t) => (
                    <div key={t.label} className="rounded-lg border border-slate-800 bg-slate-900/40 px-3 py-2">
                        <div className={`text-lg font-semibold tabular-nums ${t.tone}`}>{t.value}</div>
                        <div className="text-[10px] uppercase tracking-wider text-muted-foreground">{t.label}</div>
                    </div>
                ))}
            </div>
            {r.per_engagement.length > 0 && (
                <div className="overflow-x-auto rounded-lg border border-slate-800">
                    <table className="w-full text-xs">
                        <thead>
                            <tr className="text-slate-500 border-b border-slate-800 bg-slate-900/40">
                                <th className="text-left font-medium py-2 px-3">Engagement</th>
                                <th className="text-right font-medium py-2 px-3">Repeat findings</th>
                                <th className="text-right font-medium py-2 px-3">Verified fixed</th>
                                <th className="text-right font-medium py-2 px-3">Not retested</th>
                            </tr>
                        </thead>
                        <tbody>
                            {r.per_engagement.map((e) => (
                                <tr key={e.engagement_id} className="border-b border-slate-800/50 last:border-0 hover:bg-slate-800/30">
                                    <td className="py-2 px-3">
                                        <Link href={`/engagements/${e.engagement_id}`} className="text-white hover:underline">{e.name}</Link>
                                        <span className="ml-2 text-[10px] text-muted-foreground">{fmtStart(e.start_date)}</span>
                                    </td>
                                    <td className="py-2 px-3 text-right tabular-nums">{e.repeat}</td>
                                    <td className="py-2 px-3 text-right tabular-nums">{e.fixed}</td>
                                    <td className="py-2 px-3 text-right tabular-nums">{e.not_tested}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
            {r.chains.length > 0 && (
                <div className="space-y-2">
                    <h4 className="text-[10px] font-black uppercase tracking-widest text-slate-500">Finding history</h4>
                    <ul className="space-y-1.5">
                        {r.chains.map((c) => <ChainRow key={c.key} chain={c} />)}
                    </ul>
                    {r.chains_total > r.chains.length && (
                        <p className="text-[11px] text-muted-foreground">Showing {r.chains.length} of {r.chains_total}.</p>
                    )}
                </div>
            )}
        </div>
    );
}

function ChainRow({ chain: c }: { chain: RepeatChain }) {
    return (
        <li className="rounded-lg border border-slate-800 px-3 py-2 space-y-1.5">
            <div className="flex items-center gap-2">
                <Badge variant="outline" className={`text-[10px] ${SEVERITY_BADGE[c.severity] ?? ''}`}>{c.severity}</Badge>
                <span className="truncate text-sm text-white font-medium">{c.title}</span>
                {c.regressed && <Badge variant="outline" className={`text-[10px] ${outcomeTone('REFOUND')}`}>Came back</Badge>}
                <span className="ml-auto text-[10px] text-muted-foreground shrink-0">
                    {c.engagement_count} engagements{c.hidden_engagements ? ` (${c.hidden_engagements} you can't open)` : ''}
                </span>
            </div>
            <ol className="flex flex-wrap items-center gap-1 text-[10px]">
                {c.entries.map((e, i) => (
                    <li key={e.finding_id} className="flex items-center gap-1">
                        {i > 0 && (
                            <span className={`rounded border px-1 ${outcomeTone(e.relation)}`}>
                                {e.relation ? RELATION_LABEL[e.relation] : ''}
                            </span>
                        )}
                        <Link href={`/findings/${e.finding_id}`} title={`${e.title} · ${e.status_label}`}
                            className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 transition-colors hover:bg-accent ${
                                e.open ? 'border-orange-500/40 text-orange-300' : 'border-slate-700 text-slate-300'}`}>
                            <span className="truncate max-w-[10rem]">{e.name}</span>
                            {e.report_number && <span className="text-muted-foreground">{e.report_number}</span>}
                        </Link>
                    </li>
                ))}
            </ol>
        </li>
    );
}
