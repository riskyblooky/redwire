'use client';

/**
 * subscribe-dialog.tsx — the calendar's iCal subscribe feed.
 *
 * A per-user secret URL Outlook / Google / Apple Calendar can poll. Only
 * the token's hash is stored, so the URL is shown once, right after it is
 * created or regenerated; after that the dialog can only say a link exists,
 * regenerate it (the old one stops working) or revoke it.
 *
 * The URL carries `?tz=<browser zone>`: calendar times are wall-clock
 * values without a zone, and with it the feed sends timed events in UTC so
 * they land at the right hour (without it they're floating local times).
 */

import { useState } from 'react';
import { Copy, Check, Rss, RefreshCw, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import {
    Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { QueryError } from '@/components/ui/query-error';
import { API_URL, apiErrorMessage } from '@/lib/api';
import { copyText } from '@/lib/clipboard';
import { formatDateTime } from '@/lib/dates';
import {
    useCalendarFeedToken, useCreateCalendarFeedToken, useRevokeCalendarFeedToken, useUpdateCalendarFeedToken,
} from '@/lib/hooks/use-calendar';

/** The absolute feed URL for a `/calendar/feed/<token>.ics` path. */
export function feedUrl(path: string, origin: string, apiBase: string = API_URL, zone?: string): string {
    const url = new URL(`${apiBase.replace(/\/$/, '')}${path}`, origin);
    if (zone) url.searchParams.set('tz', zone);
    return url.toString();
}

function browserZone(): string | undefined {
    try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined;
    } catch {
        return undefined;
    }
}

function CopyRow({ label, value }: { label: string; value: string }) {
    const [copied, setCopied] = useState(false);
    return (
        <div className="space-y-1.5">
            <Label className="text-xs text-muted-foreground">{label}</Label>
            <div className="flex gap-2">
                <Input readOnly value={value} onFocus={e => e.currentTarget.select()}
                    className="bg-slate-950 border-slate-700 font-mono text-xs" />
                <Button
                    type="button" variant="outline" size="icon" aria-label={`Copy ${label}`}
                    className="shrink-0 border-slate-700"
                    onClick={async () => {
                        if (await copyText(value)) {
                            setCopied(true);
                            setTimeout(() => setCopied(false), 1500);
                        }
                    }}
                >
                    {copied ? <Check className="h-4 w-4 text-emerald-400" /> : <Copy className="h-4 w-4" />}
                </Button>
            </div>
        </div>
    );
}

export function SubscribeDialog() {
    const [open, setOpen] = useState(false);
    // The raw URL, only for the session that created it.
    const [freshUrl, setFreshUrl] = useState<string | null>(null);
    const { data: status, isLoading, isError, error, refetch, isFetching } = useCalendarFeedToken(open);
    // Whether a link exists is only known once the status has loaded; until
    // then (loading, or a failed load) nothing may create or replace one,
    // since creating a link replaces any existing one.
    const known = !!status && !isError;
    const createToken = useCreateCalendarFeedToken();
    const updateToken = useUpdateCalendarFeedToken();
    const revokeToken = useRevokeCalendarFeedToken();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const issue = async (regenerate: boolean) => {
        if (!regenerate) {
            // "Create" was offered because no link was active when the status
            // loaded; check again so a link made since (another tab) isn't
            // replaced without the regenerate warning.
            const fresh = await refetch();
            if (fresh.isError || !fresh.data) {
                toast.error("Couldn't check for an existing subscribe link", { description: 'Nothing was changed. Try again.' });
                return;
            }
            if (fresh.data.active) regenerate = true;
        }
        if (regenerate) {
            const ok = await confirm({
                title: 'Regenerate Subscribe Link',
                description: 'The current link stops working at once. Calendars subscribed with it need the new one.',
                confirmLabel: 'Regenerate', variant: 'warning',
            });
            if (!ok) return;
        }
        try {
            const created = await createToken.mutateAsync();
            setFreshUrl(feedUrl(created.path, window.location.origin, API_URL, browserZone()));
        } catch (e) {
            toast.error(apiErrorMessage(e, "Couldn't create the subscribe link"));
        }
    };

    const revoke = async () => {
        const ok = await confirm({
            title: 'Revoke Subscribe Link',
            description: 'Subscribed calendars stop updating. You can create a new link later.',
            confirmLabel: 'Revoke',
        });
        if (!ok) return;
        try {
            await revokeToken.mutateAsync();
            setFreshUrl(null);
            toast.success('Subscribe link revoked');
        } catch (e) {
            toast.error(apiErrorMessage(e, "Couldn't revoke the link"));
        }
    };

    const active = known && !!status?.active;

    return (
        <>
            <Dialog open={open} onOpenChange={o => { setOpen(o); if (!o) setFreshUrl(null); }}>
                <DialogTrigger asChild>
                    <Button variant="outline" size="sm" className="border-slate-800 bg-slate-900 text-slate-300 hover:text-white gap-1.5">
                        <Rss className="h-3.5 w-3.5" />
                        Subscribe
                    </Button>
                </DialogTrigger>
                <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-[540px]">
                    <DialogHeader>
                        <DialogTitle>Subscribe in Outlook or Google Calendar</DialogTitle>
                        <DialogDescription className="text-slate-500">
                            A private link to your engagements, team events and out-of-office blocks. Anyone
                            with the link can read it, so treat it like a password.
                        </DialogDescription>
                    </DialogHeader>

                    <div className="space-y-5 py-2">
                        {isLoading ? (
                            <p className="text-sm text-muted-foreground">Loading…</p>
                        ) : freshUrl ? (
                            <div className="space-y-3">
                                <p className="text-xs text-amber-400">
                                    Copy it now: the link is shown only once. Regenerate to get a new one.
                                </p>
                                <CopyRow label="Calendar URL" value={freshUrl} />
                                <CopyRow label="webcal:// link (Apple Calendar, Outlook desktop)" value={freshUrl.replace(/^https?:/, 'webcal:')} />
                            </div>
                        ) : !known ? (
                            <QueryError compact title="Couldn't load your subscribe link" error={error}
                                onRetry={() => { void refetch(); }} />
                        ) : active ? (
                            <div className="rounded-md border border-slate-800 bg-slate-950 p-3 text-xs text-slate-400 space-y-1">
                                <p className="text-slate-300 font-medium">You have a subscribe link.</p>
                                {status?.issued_at && <p>Created {formatDateTime(status.issued_at)}</p>}
                                <p>{status?.last_used_at ? `Last fetched ${formatDateTime(status.last_used_at)}` : 'Not fetched yet'}</p>
                                <p>It can&apos;t be shown again. Regenerate it for a new link to copy.</p>
                            </div>
                        ) : (
                            <p className="text-sm text-slate-400">You don&apos;t have a subscribe link yet.</p>
                        )}

                        {active && (
                            <div className="flex items-center justify-between gap-4">
                                <div>
                                    <Label htmlFor="cal-feed-hide-clients">Hide client names</Label>
                                    <p className="text-[11px] text-muted-foreground">Engagements show as their name only.</p>
                                </div>
                                <Switch
                                    id="cal-feed-hide-clients"
                                    checked={!!status?.hide_client_names}
                                    disabled={updateToken.isPending}
                                    onCheckedChange={async checked => {
                                        try {
                                            await updateToken.mutateAsync({ hide_client_names: checked });
                                        } catch (e) {
                                            toast.error(apiErrorMessage(e, "Couldn't save the setting"));
                                        }
                                    }}
                                />
                            </div>
                        )}

                        {known && (
                        <div className="flex flex-wrap gap-2">
                            {!active ? (
                                <Button onClick={() => issue(false)} disabled={createToken.isPending || isFetching}
                                    className="bg-primary hover:bg-primary/90">
                                    <Rss className="h-4 w-4 mr-2" /> Create subscribe link
                                </Button>
                            ) : (
                                <>
                                    <Button variant="outline" onClick={() => issue(true)} disabled={createToken.isPending}
                                        className="border-slate-700">
                                        <RefreshCw className="h-4 w-4 mr-2" /> Regenerate
                                    </Button>
                                    <Button variant="outline" onClick={revoke} disabled={revokeToken.isPending}
                                        className="border-red-500/20 text-red-500 hover:bg-red-500/10">
                                        <Trash2 className="h-4 w-4 mr-2" /> Revoke
                                    </Button>
                                </>
                            )}
                        </div>
                        )}

                        <div className="grid gap-3 sm:grid-cols-2 text-xs text-slate-400">
                            <div className="rounded-md border border-slate-800 p-3 space-y-1">
                                <p className="font-semibold text-slate-300">Outlook</p>
                                <p>Calendar → Add calendar → Subscribe from web. Paste the URL, name it, Import.</p>
                                <p>Outlook refreshes subscriptions every few hours.</p>
                            </div>
                            <div className="rounded-md border border-slate-800 p-3 space-y-1">
                                <p className="font-semibold text-slate-300">Google Calendar</p>
                                <p>Other calendars → + → From URL. Paste the URL, Add calendar.</p>
                                <p>Google refreshes it on its own schedule (up to a day).</p>
                            </div>
                        </div>
                        <p className="text-[11px] text-muted-foreground">
                            The feed is rebuilt on every fetch from what you can see now. It stops working if your
                            account is disabled or you lose calendar access.
                        </p>
                    </div>
                </DialogContent>
            </Dialog>
            <ConfirmDialog />
        </>
    );
}
