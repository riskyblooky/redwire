'use client';

/**
 * Admin → About → System status: GET /admin/system-status. One row per probe
 * (version, migrations, PostgreSQL, object store, disk, Redis, TLS, last
 * backup) with an ok / warn / fail / unknown state. Thresholds live in
 * backend/utils/system_status.py. Shown to manage_site_settings holders and
 * admin-settings readers (the endpoint's gate).
 */
import { formatDistanceToNow } from 'date-fns';
import { toast } from 'sonner';
import { Activity, RefreshCw } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { apiErrorMessage } from '@/lib/api';
import { cn, parseUTCDate } from '@/lib/utils';
import {
    useRefreshSystemStatus,
    useSystemStatus,
    type SystemState,
    type SystemStatusItem,
} from '@/lib/hooks/use-system-status';

const STATE_BADGE: Record<SystemState, string> = {
    ok: 'bg-green-500/10 text-green-400 border-green-500/20',
    warn: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
    fail: 'bg-red-500/10 text-red-400 border-red-500/20',
    unknown: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
};

const BAR: Record<SystemState, string> = {
    ok: 'bg-green-500/70',
    warn: 'bg-amber-500/80',
    fail: 'bg-red-500/80',
    unknown: 'bg-slate-500/60',
};

const OVERALL_TEXT: Record<'ok' | 'warn' | 'fail', string> = {
    ok: 'All systems normal',
    warn: 'Needs attention',
    fail: 'Problem detected',
};

function StateBadge({ state }: { state: SystemState }) {
    return (
        <Badge variant="outline" className={cn('w-16 justify-center text-[10px] uppercase', STATE_BADGE[state])}>
            {state}
        </Badge>
    );
}

function StatusRow({ item }: { item: SystemStatusItem }) {
    return (
        <li className="flex gap-3 py-3 first:pt-0 last:pb-0" data-testid={`status-${item.key}`}>
            <div className="pt-0.5"><StateBadge state={item.state} /></div>
            <div className="min-w-0 flex-1 space-y-1.5">
                <div>
                    <div className="text-sm font-medium text-foreground">{item.label}</div>
                    <div className="text-sm text-muted-foreground break-words">{item.summary}</div>
                </div>
                {item.usage_pct !== null && (
                    <div className="h-1.5 w-full max-w-xs rounded-full bg-slate-800 overflow-hidden" aria-label={`${item.usage_pct}% used`}>
                        <div className={cn('h-full rounded-full', BAR[item.state])} style={{ width: `${Math.min(100, Math.max(0, item.usage_pct))}%` }} />
                    </div>
                )}
                {item.details.length > 0 && (
                    <dl className="grid grid-cols-1 sm:grid-cols-[minmax(0,14rem)_1fr] gap-x-4 gap-y-0.5 text-xs">
                        {item.details.map((d) => (
                            <div key={d.label} className="contents">
                                <dt className="text-slate-500 truncate" title={d.label}>{d.label}</dt>
                                <dd className="text-slate-300 font-mono break-all">{d.value}</dd>
                            </div>
                        ))}
                    </dl>
                )}
            </div>
        </li>
    );
}

export function SystemStatusPanel() {
    const { data, isLoading, error } = useSystemStatus();
    const refresh = useRefreshSystemStatus();

    return (
        <Card className="border-slate-800 bg-slate-900/50 max-w-3xl">
            <CardHeader>
                <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1.5">
                        <CardTitle className="text-white flex items-center gap-2 text-lg">
                            <Activity className="h-5 w-5 text-slate-400" />
                            System Status
                        </CardTitle>
                        <CardDescription>
                            Database, object store, disk, Redis, certificate and backups, checked from the backend.
                        </CardDescription>
                    </div>
                    <Button
                        size="sm"
                        variant="outline"
                        className="h-7"
                        disabled={refresh.isPending || isLoading}
                        onClick={() => refresh.mutate(undefined, {
                            onError: (e) => toast.error(apiErrorMessage(e, 'Could not re-check the system status')),
                        })}
                    >
                        <RefreshCw className={cn('mr-1.5 h-3.5 w-3.5', refresh.isPending && 'animate-spin')} /> Re-check
                    </Button>
                </div>
            </CardHeader>
            <CardContent className="space-y-4">
                {isLoading ? (
                    <div className="flex justify-center py-8"><Spinner size="lg" className="text-slate-500" /></div>
                ) : error || !data ? (
                    <p className="py-6 text-center text-sm text-red-400">{apiErrorMessage(error, 'Failed to load the system status.')}</p>
                ) : (
                    <>
                        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800/50 bg-slate-950/40 px-3 py-2">
                            <div className="flex items-center gap-2">
                                <StateBadge state={data.overall} />
                                <span className="text-sm font-medium text-foreground">{OVERALL_TEXT[data.overall]}</span>
                            </div>
                            <span className="text-xs text-muted-foreground">
                                Checked {formatDistanceToNow(parseUTCDate(data.generated_at), { addSuffix: true })}
                            </span>
                        </div>
                        <ul className="divide-y divide-border/50">
                            {data.items.map((item) => <StatusRow key={item.key} item={item} />)}
                        </ul>
                        <p className="border-t border-slate-800 pt-4 text-xs text-slate-500">
                            Warns at under 10&nbsp;% disk free, a certificate within 30 days of expiry or self-signed,
                            and a full backup older than 7 days (fails at 5&nbsp;%, 14 days and 30 days). Backups are
                            recorded by <code className="text-slate-400">backup.sh</code>; the object-store count is
                            cached for 10 minutes (Re-check recounts it).
                        </p>
                    </>
                )}
            </CardContent>
        </Card>
    );
}
