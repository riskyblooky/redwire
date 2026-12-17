'use client';

import { useEffect, useMemo, useState } from 'react';
import { BarChart3, EyeOff, HelpCircle, RefreshCw, Save, Trash2, Users } from 'lucide-react';
import { toast } from 'sonner';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import {
    usePurgeUsageData, useUpdateUsageSettings, useUsageSettings, useUsageSummary, type UsageFeature,
} from '@/lib/hooks/use-usage-analytics';
import { ACTIONS, PAGES, featureInfo } from '@/lib/usage-features';
import { QueryError } from '@/components/ui/query-error';

const RANGES = [7, 30, 90, 365];

function Sparkline({ values }: { values: number[] }) {
    const max = Math.max(1, ...values);
    return (
        <svg viewBox="0 0 60 16" className="h-4 w-[60px]" aria-hidden>
            {values.map((v, i) => {
                const h = v ? Math.max(1.5, (v / max) * 16) : 0.75;
                return <rect key={i} x={i * 5} y={16 - h} width={3.5} height={h} rx={0.75}
                    className={v ? 'fill-primary' : 'fill-slate-700'} />;
            })}
        </svg>
    );
}

/** "3 of 18" with the share, or a dash when the count is unknown. */
function People({ n, of }: { n: number | null; of: number | null }) {
    if (n == null) return <span className="text-muted-foreground">–</span>;
    const pct = of ? Math.round((n / of) * 100) : null;
    return (
        <span className="tabular-nums">
            {n}{of ? <span className="text-muted-foreground"> of {of}</span> : null}
            {pct != null && <span className="ml-1.5 text-xs text-muted-foreground">({pct}%)</span>}
        </span>
    );
}

function Stat({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
    return (
        <div className="rounded-lg border border-slate-800 bg-slate-900/40 px-4 py-3">
            <div className="text-xs text-muted-foreground">{label}</div>
            <div className="mt-1 text-xl font-semibold tabular-nums text-slate-100">{value}</div>
            {hint && <div className="mt-0.5 text-xs text-muted-foreground">{hint}</div>}
        </div>
    );
}

function UsageSettingsCard() {
    const { data } = useUsageSettings();
    const update = useUpdateUsageSettings();
    const purge = usePurgeUsageData();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [retention, setRetention] = useState('730');
    // Re-seed only when the saved retention changes, not on every refetch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    useEffect(() => { if (data) setRetention(String(data.retention_days)); }, [data?.retention_days]);

    const save = async (body: { enabled?: boolean; retention_days?: number }) => {
        try {
            await update.mutateAsync(body);
            toast.success('Usage analytics settings saved');
        } catch {
            toast.error('Could not save usage analytics settings');
        }
    };
    const days = Math.max(0, Math.min(3650, parseInt(retention, 10) || 0));

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base">Settings</CardTitle>
                <CardDescription>
                    Open browsers pick up a change within five minutes; this one straight away. Nothing leaves this server.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
                <div className="flex items-center justify-between gap-4">
                    <div>
                        <Label htmlFor="usage-enabled">Collect anonymous usage counts</Label>
                        <p className="text-xs text-muted-foreground">Page views and tagged clicks, by feature name. Never who, what record or what text.</p>
                    </div>
                    <Switch id="usage-enabled" checked={!!data?.enabled} disabled={!data || update.isPending}
                        onCheckedChange={v => save({ enabled: v })} />
                </div>
                <div className="flex flex-wrap items-end gap-3">
                    <div className="space-y-1.5">
                        <Label htmlFor="usage-retention">Keep counts for (days)</Label>
                        <Input id="usage-retention" type="number" min={0} max={3650} value={retention}
                            onChange={e => setRetention(e.target.value)} className="w-32" />
                        <p className="text-xs text-muted-foreground">0 keeps everything.</p>
                    </div>
                    <Button size="sm" variant="outline" className="mb-6" disabled={!data || days === data.retention_days || update.isPending}
                        onClick={() => save({ retention_days: days })}>
                        <Save className="mr-1.5 h-3.5 w-3.5" /> Save
                    </Button>
                </div>
                <div className="flex items-center justify-between gap-4 border-t border-slate-800 pt-4">
                    <p className="text-xs text-muted-foreground">Delete every collected count and people count. Collection continues if it&apos;s on.</p>
                    <Button size="sm" variant="outline" className="text-red-400 hover:text-red-300" disabled={purge.isPending}
                        onClick={async () => {
                            const ok = await confirm({
                                title: 'Delete all usage data?',
                                description: 'Every count collected so far is deleted. This cannot be undone.',
                                confirmLabel: 'Delete data',
                            });
                            if (ok !== true) return;
                            try {
                                const r = await purge.mutateAsync();
                                toast.success(`Deleted ${r.deleted_rows} rows of usage data`);
                            } catch {
                                toast.error('Could not delete usage data');
                            }
                        }}>
                        <Trash2 className="mr-1.5 h-3.5 w-3.5" /> Delete all data
                    </Button>
                </div>
            </CardContent>
            <ConfirmDialog />
        </Card>
    );
}

export function UsageAnalytics() {
    const [days, setDays] = useState(30);
    const [area, setArea] = useState('all');
    const { data, isLoading, isFetching, isError, error, refetch, dataUpdatedAt } = useUsageSummary(days);
    const canManage = useGlobalPermission('manage_site_settings');
    const update = useUpdateUsageSettings();

    const known = useMemo(() => ({ ...PAGES, ...ACTIONS }) as Record<string, { label: string; area: string }>, []);
    const rows = useMemo(() => (data?.features || []).map(f => ({ ...f, info: featureInfo(f.key) })), [data]);
    const areas = useMemo(() => Array.from(new Set(Object.values(known).map(i => i.area))).sort(), [known]);
    const used = useMemo(() => new Set(rows.filter(r => r.events > 0).map(r => r.key)), [rows]);
    const neverUsed = useMemo(() => {
        const by: Record<string, { key: string; label: string }[]> = {};
        for (const [key, info] of Object.entries(known)) {
            if (used.has(key) || (area !== 'all' && info.area !== area)) continue;
            (by[info.area] ||= []).push({ key, label: info.label });
        }
        return Object.entries(by).sort(([a], [b]) => a.localeCompare(b));
    }, [known, used, area]);
    const unknown = rows.filter(r => !r.info);
    const shown = rows.filter(r => r.info && (area === 'all' || r.info.area === area));
    const short = days <= 7;
    const activeNow = short ? data?.active.users_7d ?? null : data?.active.users_30d ?? null;
    const peopleOf = (f: UsageFeature) => (short ? f.users_7d : f.users_30d);

    return (
        <div className="space-y-6">
            <Card className="border-slate-800 bg-slate-900/50">
                <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                            <CardTitle className="flex items-center gap-2 text-base">
                                <BarChart3 className="h-4 w-4 text-primary" /> Feature usage
                            </CardTitle>
                            <CardDescription className="mt-1 max-w-2xl">
                                Which features teams use, and which nobody touches. Counts are anonymous: each page view
                                or tagged click is recorded as a feature name and a daily total. People are counted, never named.
                                New activity shows up within about two minutes.
                            </CardDescription>
                        </div>
                        <div className="flex items-center gap-2">
                            <Button size="sm" variant="outline" className="h-8" onClick={() => refetch()} disabled={isFetching}
                                title={dataUpdatedAt ? `Updated ${new Date(dataUpdatedAt).toLocaleTimeString()}` : undefined}>
                                <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} /> Refresh
                            </Button>
                            <Select value={area} onValueChange={setArea}>
                                <SelectTrigger className="h-8 w-40"><SelectValue /></SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="all">All areas</SelectItem>
                                    {areas.map(a => <SelectItem key={a} value={a}>{a}</SelectItem>)}
                                </SelectContent>
                            </Select>
                            <Select value={String(days)} onValueChange={v => setDays(Number(v))}>
                                <SelectTrigger className="h-8 w-32"><SelectValue /></SelectTrigger>
                                <SelectContent>
                                    {RANGES.map(r => <SelectItem key={r} value={String(r)}>Last {r} days</SelectItem>)}
                                </SelectContent>
                            </Select>
                        </div>
                    </div>
                </CardHeader>
                <CardContent className="space-y-5">
                    {data && !data.enabled && (
                        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm">
                            <span className="text-amber-200">Analytics is off, so nothing new is being counted.</span>
                            {canManage && (
                                <Button size="sm" disabled={update.isPending}
                                    onClick={() => update.mutate({ enabled: true }, {
                                        onSuccess: () => toast.success('Usage analytics on. Other open browsers start counting within five minutes.'),
                                        onError: () => toast.error('Could not switch usage analytics on'),
                                    })}>
                                    Switch on
                                </Button>
                            )}
                        </div>
                    )}
                    {data && !data.people_available && (
                        <div className="rounded-lg border border-slate-700 bg-slate-800/40 px-4 py-2 text-xs text-muted-foreground">
                            People counts are unavailable right now (Redis is unreachable). Event counts are unaffected.
                        </div>
                    )}

                    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                        <Stat label="Active people, 7 days" value={data?.active.users_7d ?? '–'} />
                        <Stat label="Active people, 30 days" value={data?.active.users_30d ?? '–'}
                            hint={data?.active.peak_users_30d != null && days > 30 ? `Peak in range: ${data.active.peak_users_30d}` : undefined} />
                        <Stat label="Features used" value={`${used.size} / ${Object.keys(known).length}`} hint={`in the last ${days} days`} />
                        <Stat label="Never used" value={neverUsed.reduce((n, [, l]) => n + l.length, 0)} hint={area === 'all' ? 'all areas' : area} />
                    </div>

                    <div className="overflow-x-auto rounded-lg border border-slate-800">
                        <table className="w-full text-sm">
                            <thead className="bg-slate-900/60 text-xs text-muted-foreground">
                                <tr>
                                    <th className="px-3 py-2 text-left font-medium">Feature</th>
                                    <th className="px-3 py-2 text-left font-medium">Area</th>
                                    <th className="px-3 py-2 text-right font-medium">Uses</th>
                                    <th className="px-3 py-2 text-left font-medium">
                                        <span className="inline-flex items-center gap-1" title={`Different people in the last ${short ? 7 : 30} days, out of everyone active then`}>
                                            <Users className="h-3.5 w-3.5" /> People ({short ? 7 : 30} d) <HelpCircle className="h-3 w-3" />
                                        </span>
                                    </th>
                                    <th className="px-3 py-2 text-left font-medium">12 weeks</th>
                                    <th className="px-3 py-2 text-left font-medium">Last used</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-800">
                                {isError && <tr><td colSpan={6}><QueryError title="Couldn't load the usage summary" error={error} onRetry={() => { void refetch(); }} /></td></tr>}
                                {isLoading && <tr><td colSpan={6} className="px-3 py-6 text-center text-muted-foreground">Loading…</td></tr>}
                                {!isLoading && !isError && shown.length === 0 && (
                                    <tr><td colSpan={6} className="px-3 py-6 text-center text-muted-foreground">No usage counted in this range yet.</td></tr>
                                )}
                                {shown.map(f => (
                                    <tr key={`${f.kind}|${f.key}`} className="hover:bg-accent/30">
                                        <td className="px-3 py-2">
                                            <div className="text-slate-100">{f.info!.label}</div>
                                            <div className="font-mono text-[11px] text-muted-foreground">{f.key}</div>
                                        </td>
                                        <td className="px-3 py-2 text-muted-foreground">{f.info!.area}</td>
                                        <td className="px-3 py-2 text-right tabular-nums">
                                            {f.events.toLocaleString()}
                                            <Badge variant="outline" className="ml-2 border-slate-700 px-1.5 py-0 text-[10px] text-muted-foreground">
                                                {f.kind === 'VIEW' ? 'views' : 'clicks'}
                                            </Badge>
                                        </td>
                                        <td className="px-3 py-2"><People n={peopleOf(f)} of={activeNow} /></td>
                                        <td className="px-3 py-2"><Sparkline values={f.weekly} /></td>
                                        <td className="px-3 py-2 tabular-nums text-muted-foreground">{f.last_day ?? '–'}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </CardContent>
            </Card>

            <Card className="border-slate-800 bg-slate-900/50">
                <CardHeader className="pb-3">
                    <CardTitle className="flex items-center gap-2 text-base">
                        <EyeOff className="h-4 w-4 text-muted-foreground" /> Never used in the last {days} days
                    </CardTitle>
                    <CardDescription>
                        Pages and tagged actions with no uses in the range. Counting only starts when analytics is switched on,
                        and a feature people can&apos;t reach (no one holds its permission) also shows here.
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    {neverUsed.length === 0 ? (
                        <p className="text-sm text-muted-foreground">Everything listed has been used.</p>
                    ) : (
                        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                            {neverUsed.map(([a, list]) => (
                                <div key={a}>
                                    <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{a}</div>
                                    <ul className="space-y-1">
                                        {list.sort((x, y) => x.label.localeCompare(y.label)).map(i => (
                                            <li key={i.key} className="text-sm text-slate-300" title={i.key}>{i.label}</li>
                                        ))}
                                    </ul>
                                </div>
                            ))}
                        </div>
                    )}
                </CardContent>
            </Card>

            {unknown.length > 0 && (
                <Card className="border-slate-800 bg-slate-900/50">
                    <CardHeader className="pb-3">
                        <CardTitle className="text-base">Unknown names</CardTitle>
                        <CardDescription>Counted names this version doesn&apos;t list: renamed or removed features, or plugin pages no longer installed.</CardDescription>
                    </CardHeader>
                    <CardContent className="flex flex-wrap gap-2">
                        {unknown.map(f => (
                            <Badge key={`${f.kind}|${f.key}`} variant="outline" className="border-slate-700 font-mono text-xs text-muted-foreground">
                                {f.key} · {f.events.toLocaleString()}
                            </Badge>
                        ))}
                    </CardContent>
                </Card>
            )}

            {canManage && <UsageSettingsCard />}
        </div>
    );
}
