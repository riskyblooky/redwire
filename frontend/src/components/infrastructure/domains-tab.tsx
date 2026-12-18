'use client';

/**
 * domains-tab.tsx — the Infrastructure page's Domains tab.
 *
 *  - List (cards or a dense table) with status badges, an expiry countdown
 *    (red under 14 days, amber under 30), who is using it or how long it has
 *    been idle, and its cost; filtered by statuses, usage and "expiring
 *    soon" (30 days), with sort controls.
 *  - Selection with bulk status / burn / end-assignment, and bulk add from a
 *    pasted list.
 *  - Create / edit dialog: registrar, dates, auto-renew, status (burned date
 *    and reason when BURNED), categorisation and health notes (typed by
 *    hand), DNS provider, the servers it points at.
 *  - Detail dialog: the fields, linked servers, usage history (assign / end),
 *    and the on-demand DNS check when an admin turned it on and the user
 *    holds infra_edit.
 */

import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import {
    Globe, Plus, Search, Trash2, Pencil, Server, Flame, RefreshCw, CheckCircle2, XCircle, Clock, ListPlus,
} from 'lucide-react';
import { apiErrorMessage } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Switch } from '@/components/ui/switch';
import { Checkbox } from '@/components/ui/checkbox';
import { Card, CardContent } from '@/components/ui/card';
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { InfraListSkeleton } from '@/components/infrastructure/infra-list-skeleton';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { SplitView, DetailShell, DetailHeader, DetailTitle } from '@/components/ui/split-detail';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import { MiniPager, usePagedRows } from '@/components/ui/mini-pager';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { ListPagination } from '@/components/ui/list-pagination';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useAllInfraItems, type CostPeriod } from '@/lib/hooks/use-infra';
import {
    useCreateInfraDomain, useDeleteInfraDomain, useDnsCheckDomain, useInfraDomain, useInfraDomains,
    useInfraSettings, useUpdateInfraDomain,
    type InfraDomain, type InfraDomainStatus, type InfraDomainWrite,
} from '@/lib/hooks/use-infra-domains';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { activate } from '@/lib/a11y';
import { cn, parseDateOnly, pluralize, timeAgo } from '@/lib/utils';
import { InfraUsageHistory, formatDay } from './infra-usage-history';
import {
    CostBadge, CostFields, SelectAllCheckbox, SortSelect, UsageBadge, UsageSelect, ViewToggle, costAmountValue,
    costLabel, sortParams,
} from './infra-usage';
import { InfraBulkBar } from './infra-bulk-bar';
import { BulkAddDomainsDialog } from './bulk-add-domains-dialog';

export const DOMAIN_STATUS_OPTIONS: { value: InfraDomainStatus; label: string; color: string; dot: string }[] = [
    { value: 'AVAILABLE', label: 'Available', color: 'bg-emerald-500/10 text-emerald-400', dot: 'bg-emerald-400' },
    { value: 'IN_USE', label: 'In use', color: 'bg-blue-500/10 text-blue-400', dot: 'bg-blue-400' },
    { value: 'BURNED', label: 'Burned', color: 'bg-red-500/10 text-red-400', dot: 'bg-red-400' },
    { value: 'EXPIRED', label: 'Expired', color: 'bg-slate-500/10 text-slate-400', dot: 'bg-slate-500' },
    { value: 'RETIRED', label: 'Retired', color: 'bg-slate-500/10 text-slate-500', dot: 'bg-slate-600' },
];

export function domainStatusConfig(s: string) {
    return DOMAIN_STATUS_OPTIONS.find(x => x.value === s) ?? DOMAIN_STATUS_OPTIONS[0];
}

export function DomainStatusBadge({ status }: { status: string }) {
    const conf = domainStatusConfig(status);
    return (
        <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none flex items-center gap-1', conf.color)}>
            <span className={cn('h-1.5 w-1.5 rounded-full', conf.dot)} />
            {conf.label}
        </Badge>
    );
}

/** Whole days from today (local) to a YYYY-MM-DD date. */
export function daysUntil(dateStr: string): number {
    const target = parseDateOnly(dateStr);
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.round((target.getTime() - today.getTime()) / 86_400_000);
}

/** "Expires in 12d" — red under 14 days (or past), amber under 30. Used for
 *  servers too (hidden once retired / decommissioned). */
export function ExpiryCountdown({ domain }: { domain: { expires_on?: string | null; status: string; auto_renew?: boolean } }) {
    if (!domain.expires_on || domain.status === 'RETIRED' || domain.status === 'DECOMMISSIONED') return null;
    const days = daysUntil(domain.expires_on);
    const tone = days < 14 ? 'bg-red-500/10 text-red-400' : days < 30 ? 'bg-amber-500/10 text-amber-400' : 'bg-slate-500/10 text-slate-400';
    const text = days < 0 ? `Expired ${-days}d ago` : days === 0 ? 'Expires today' : `Expires in ${days}d`;
    return (
        <Badge className={cn('text-[10px] px-1.5 py-0.5 leading-none border-none flex items-center gap-1', tone)}
            title={`Expires ${formatDay(domain.expires_on)}${domain.auto_renew ? ' (auto-renew)' : ''}`}>
            <Clock className="h-2.5 w-2.5" />
            {text}{domain.auto_renew ? ' · auto' : ''}
        </Badge>
    );
}

// ── Card ────────────────────────────────────────────────────────

function DomainCard({ d, onView, onEdit, onDelete, canEdit, canDelete, selected, onSelect, currency, active }: {
    d: InfraDomain; onView: () => void; onEdit: () => void; onDelete: () => void; canEdit: boolean; canDelete: boolean;
    /** Bulk selection (shown for infra_edit holders). */
    selected?: boolean; onSelect?: (on: boolean) => void; currency?: string; active?: boolean;
}) {
    return (
        <Card className={cn('border-slate-800 bg-slate-900/50 hover:bg-slate-900/80 hover:border-slate-700 transition-all cursor-pointer group',
                active && 'border-primary/60 bg-primary/5 hover:border-primary/60')}
            aria-current={active || undefined} {...activate(onView)}>
            <CardContent className="p-4">
                <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-3 min-w-0 flex-1">
                        {onSelect && (
                            <div className="pt-2" onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
                                <Checkbox aria-label={`Select ${d.name}`} checked={!!selected} onCheckedChange={c => onSelect(!!c)} />
                            </div>
                        )}
                        <div className="p-2 rounded-lg bg-primary/10 border border-primary/20 shrink-0">
                            {d.status === 'BURNED' ? <Flame className="h-4 w-4 text-red-400" /> : <Globe className="h-4 w-4 text-primary" />}
                        </div>
                        <div className="min-w-0 flex-1">
                            <h3 className="text-sm font-bold text-white truncate font-mono" title={d.name}>{d.name}</h3>
                            <div className="flex items-center gap-2 mt-1 flex-wrap">
                                <DomainStatusBadge status={d.status} />
                                <ExpiryCountdown domain={d} />
                                <span className="text-xs"><UsageBadge usage={d.usage} /></span>
                            </div>
                            <div className="flex items-center gap-3 mt-2 text-xs text-slate-500 flex-wrap">
                                <CostBadge item={d} currency={currency} />
                                {d.registrar && <span>{d.registrar}</span>}
                                {d.servers.length > 0 && (
                                    <span className="flex items-center gap-1">
                                        <Server className="h-3 w-3" />
                                        {d.servers.map(s => s.name).join(', ')}
                                    </span>
                                )}
                                {d.categorisation && <span className="truncate max-w-[16rem]" title={d.categorisation}>{d.categorisation}</span>}
                            </div>
                        </div>
                    </div>
                    <div className="flex items-center gap-0.5 shrink-0">
                        {canEdit && (
                            <Button aria-label="Edit" title="Edit" variant="ghost" size="icon"
                                className="h-7 w-7 text-slate-700 hover:text-white opacity-0 group-hover:opacity-100 transition-opacity"
                                onClick={e => { e.stopPropagation(); onEdit(); }}>
                                <Pencil className="h-3.5 w-3.5" />
                            </Button>
                        )}
                        {canDelete && (
                            <Button aria-label="Delete" title="Delete" variant="ghost" size="icon"
                                className="h-7 w-7 text-slate-700 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-opacity"
                                onClick={e => { e.stopPropagation(); onDelete(); }}>
                                <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                        )}
                    </div>
                </div>
            </CardContent>
        </Card>
    );
}

// ── Create / edit dialog ────────────────────────────────────────

const emptyForm = {
    name: '', registrar: '', purchased_on: '', expires_on: '', auto_renew: false,
    status: 'AVAILABLE' as InfraDomainStatus, burned_on: '', burned_reason: '',
    categorisation: '', health_notes: '', dns_provider: '', notes: '', server_ids: [] as string[],
    cost_amount: '', cost_period: 'YEARLY' as CostPeriod,
};
type DomainForm = typeof emptyForm;

function formFrom(d: InfraDomain): DomainForm {
    return {
        name: d.name, registrar: d.registrar || '', purchased_on: d.purchased_on || '', expires_on: d.expires_on || '',
        auto_renew: d.auto_renew, status: d.status, burned_on: d.burned_on || '', burned_reason: d.burned_reason || '',
        categorisation: d.categorisation || '', health_notes: d.health_notes || '', dns_provider: d.dns_provider || '',
        notes: d.notes || '', server_ids: d.servers.map(s => s.id),
        cost_amount: d.cost_amount != null ? String(d.cost_amount) : '', cost_period: d.cost_period ?? 'YEARLY',
    };
}

/** An emptied optional field is null, which clears it on edit. */
function payloadFrom(f: DomainForm): InfraDomainWrite & { name: string } {
    return {
        name: f.name.trim(), registrar: f.registrar.trim() || null, purchased_on: f.purchased_on || null,
        expires_on: f.expires_on || null, auto_renew: f.auto_renew, status: f.status,
        burned_on: f.burned_on || null, burned_reason: f.burned_reason.trim() || null,
        categorisation: f.categorisation.trim() || null, health_notes: f.health_notes.trim() || null,
        dns_provider: f.dns_provider.trim() || null, notes: f.notes.trim() || null, server_ids: f.server_ids,
        cost_amount: costAmountValue(f.cost_amount),
        cost_period: costAmountValue(f.cost_amount) == null ? null : f.cost_period,
    };
}

function DomainFormDialog({ editing, onClose }: { editing: InfraDomain | null; onClose: () => void }) {
    const [form, setForm] = useState<DomainForm>(editing ? formFrom(editing) : emptyForm);
    const create = useCreateInfraDomain();
    const update = useUpdateInfraDomain();
    const { data: settings } = useInfraSettings();
    const { data: servers = [] } = useAllInfraItems();
    const set = <K extends keyof DomainForm>(k: K, v: DomainForm[K]) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            if (editing) {
                await update.mutateAsync({ id: editing.id, ...payloadFrom(form) });
                toast.success('Domain updated');
            } else {
                await create.mutateAsync(payloadFrom(form));
                toast.success('Domain added');
            }
            onClose();
        } catch (err) {
            toast.error(apiErrorMessage(err, editing ? 'Failed to update domain' : 'Failed to add domain'));
        }
    };
    const pending = create.isPending || update.isPending;
    const field = 'bg-slate-800/50 border-slate-700 text-white';

    return (
        <Dialog open onOpenChange={o => { if (!o) onClose(); }}>
            <DialogContent className="bg-slate-900 border-slate-700 text-white sm:max-w-lg max-h-[85vh] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2">
                        <Globe className="h-5 w-5 text-primary" />
                        {editing ? 'Edit domain' : 'Add domain'}
                    </DialogTitle>
                    <DialogDescription>Registration, expiry, reputation and the servers it points at.</DialogDescription>
                </DialogHeader>
                <form onSubmit={submit} className="space-y-4">
                    <div className="grid grid-cols-3 gap-3">
                        <div className="space-y-2 col-span-2">
                            <Label className="text-slate-300 text-sm">Domain *</Label>
                            <Input value={form.name} onChange={e => set('name', e.target.value)} required
                                className={cn(field, 'font-mono')} placeholder="login-portal.example.com" />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Status</Label>
                            <Select value={form.status} onValueChange={v => set('status', v as InfraDomainStatus)}>
                                <SelectTrigger className={field}><SelectValue /></SelectTrigger>
                                <SelectContent>
                                    {DOMAIN_STATUS_OPTIONS.map(s => <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>)}
                                </SelectContent>
                            </Select>
                        </div>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Registrar</Label>
                            <Input value={form.registrar} onChange={e => set('registrar', e.target.value)} className={field} placeholder="Namecheap, Porkbun…" />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">DNS provider</Label>
                            <Input value={form.dns_provider} onChange={e => set('dns_provider', e.target.value)} className={field} placeholder="Cloudflare, Route 53…" />
                        </div>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Purchased</Label>
                            <Input type="date" value={form.purchased_on} onChange={e => set('purchased_on', e.target.value)} className={field} />
                        </div>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Expires</Label>
                            <Input type="date" value={form.expires_on} onChange={e => set('expires_on', e.target.value)} className={field} />
                        </div>
                    </div>
                    <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 p-3">
                        <Label htmlFor="domain-auto-renew" className="text-sm text-slate-300">Auto-renew</Label>
                        <Switch id="domain-auto-renew" checked={form.auto_renew} onCheckedChange={v => set('auto_renew', v)} />
                    </div>
                    <CostFields amount={form.cost_amount} period={form.cost_period} currency={settings?.currency}
                        onAmount={v => set('cost_amount', v)} onPeriod={v => set('cost_period', v)} fieldClass={field} />
                    {form.status === 'BURNED' && (
                        <div className="grid grid-cols-3 gap-3 rounded-lg border border-red-500/20 bg-red-500/5 p-3">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Burned on</Label>
                                <Input type="date" value={form.burned_on} onChange={e => set('burned_on', e.target.value)} className={field} />
                            </div>
                            <div className="space-y-2 col-span-2">
                                <Label className="text-slate-300 text-sm">Reason</Label>
                                <Input value={form.burned_reason} onChange={e => set('burned_reason', e.target.value)} className={field}
                                    placeholder="Blocklisted, flagged by the blue team…" />
                            </div>
                        </div>
                    )}
                    <div className="space-y-2">
                        <Label className="text-slate-300 text-sm">Categorisation</Label>
                        <Textarea value={form.categorisation} onChange={e => set('categorisation', e.target.value)}
                            className={cn(field, 'min-h-[50px]')} placeholder="Vendor categories as checked by hand (e.g. Bluecoat: Business)" />
                    </div>
                    <div className="space-y-2">
                        <Label className="text-slate-300 text-sm">Health notes</Label>
                        <Textarea value={form.health_notes} onChange={e => set('health_notes', e.target.value)}
                            className={cn(field, 'min-h-[50px]')} placeholder="Reputation, mail deliverability, blocklists…" />
                    </div>
                    <div className="space-y-2">
                        <Label className="text-slate-300 text-sm">Points at servers</Label>
                        {servers.length === 0 ? (
                            <p className="text-xs text-slate-500 italic">No servers yet.</p>
                        ) : (
                            <div className="max-h-36 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/50 p-2 space-y-1">
                                {servers.map(s => (
                                    <label key={s.id} className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                                        <Checkbox
                                            checked={form.server_ids.includes(s.id)}
                                            onCheckedChange={c => set('server_ids', c
                                                ? [...form.server_ids, s.id]
                                                : form.server_ids.filter(x => x !== s.id))}
                                        />
                                        <span className="truncate">{s.name}</span>
                                        {s.ip_address && <span className="font-mono text-slate-500">{s.ip_address}</span>}
                                    </label>
                                ))}
                            </div>
                        )}
                    </div>
                    <div className="space-y-2">
                        <Label className="text-slate-300 text-sm">Notes</Label>
                        <Textarea value={form.notes} onChange={e => set('notes', e.target.value)} className={cn(field, 'min-h-[60px]')} />
                    </div>
                    <div className="flex justify-end gap-2 pt-2">
                        <Button type="button" variant="outline" onClick={onClose} className="border-slate-700 text-slate-300 hover:bg-slate-800">Cancel</Button>
                        <Button type="submit" disabled={pending} className="bg-primary hover:bg-primary/90 text-white">
                            {pending ? <><Spinner className="mr-2" /> Saving…</> : (editing ? 'Save changes' : 'Add domain')}
                        </Button>
                    </div>
                </form>
            </DialogContent>
        </Dialog>
    );
}

// ── Detail dialog ───────────────────────────────────────────────

/** The servers a domain points at: collapsed, 10 a page. */
function DomainServersSection({ servers }: { servers: InfraDomain['servers'] }) {
    const { rows, pager } = usePagedRows(servers, 10);
    return (
        <CollapsibleSection icon={Server} iconColor="text-teal-400" title="Linked servers" count={servers.length} defaultOpen={false}>
            {servers.length === 0 ? (
                <p className="text-xs text-slate-500 italic">Not pointed at any tracked server.</p>
            ) : (
                <div className="space-y-1">
                    {rows.map(s => (
                        <div key={s.id} className="flex items-center gap-3 text-xs bg-slate-950/50 rounded border border-slate-800 px-2.5 py-1.5">
                            <span className="font-medium text-slate-200">{s.name}</span>
                            <span className="text-slate-500">{s.infra_type}</span>
                            {s.ip_address && <span className="font-mono text-slate-400 ml-auto">{s.ip_address}</span>}
                        </div>
                    ))}
                    <MiniPager {...pager} />
                </div>
            )}
        </CollapsibleSection>
    );
}

function DomainDetailDialog({ domainId, onClose }: { domainId: string; onClose: () => void }) {
    const domainQuery = useInfraDomain(domainId);
    const { data: d, isLoading } = domainQuery;
    const { data: settings } = useInfraSettings();
    const canEdit = useGlobalPermission('infra_edit');
    const dnsCheck = useDnsCheckDomain();

    const runCheck = async () => {
        try {
            const r = await dnsCheck.mutateAsync(domainId);
            if (r.matches_linked_servers) toast.success('DNS points at the linked servers');
            else toast.warning('DNS does not match the linked servers');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'DNS check failed'));
        }
    };

    if (!d) {
        return (
            <DetailShell onClose={onClose} label="Domain details">
                    <DetailHeader><DetailTitle className="sr-only">Loading</DetailTitle></DetailHeader>
                    <div className="flex items-center justify-center py-12">
                        {isLoading ? <Spinner size="xl" className="text-primary" />
                            : domainQuery.isError && (domainQuery.error as { response?: { status?: number } }).response?.status !== 404
                                ? <QueryError title="Couldn't load this domain" error={domainQuery.error} onRetry={() => { void domainQuery.refetch(); }} />
                                : <p className="text-sm text-slate-500">Domain not found.</p>}
                    </div>
            </DetailShell>
        );
    }

    const fields = [
        { label: 'Registrar', value: d.registrar },
        { label: 'DNS provider', value: d.dns_provider },
        { label: 'Purchased', value: formatDay(d.purchased_on) },
        { label: 'Expires', value: d.expires_on ? `${formatDay(d.expires_on)}${d.auto_renew ? ' (auto-renew)' : ''}` : '' },
        { label: 'Burned', value: d.burned_on ? `${formatDay(d.burned_on)}${d.burned_reason ? ` — ${d.burned_reason}` : ''}` : '' },
        { label: 'Cost', value: costLabel(d, settings?.currency) ?? '' },
    ].filter(f => f.value);
    const texts = [
        { label: 'Categorisation', value: d.categorisation },
        { label: 'Health notes', value: d.health_notes },
        { label: 'Notes', value: d.notes },
    ].filter(f => f.value);
    const last = d.last_dns_check_result;

    return (
        <DetailShell onClose={onClose} label={`Domain ${d.name}`} dialogClassName="sm:max-w-2xl max-h-[85vh] flex flex-col">
                <DetailHeader>
                    <DetailTitle className="flex items-center gap-2">
                        <Globe className="h-5 w-5 text-primary" />
                        <span className="truncate font-mono" title={d.name}>{d.name}</span>
                    </DetailTitle>
                    <div className="flex items-center gap-2 flex-wrap">
                        <DomainStatusBadge status={d.status} />
                        <ExpiryCountdown domain={d} />
                        <span className="text-xs"><UsageBadge usage={d.usage} /></span>
                    </div>
                </DetailHeader>
                <div className="flex-1 overflow-y-auto space-y-4 min-h-0">
                    {fields.length > 0 && (
                        <div className="grid grid-cols-2 gap-3">
                            {fields.map(f => (
                                <div key={f.label} className="bg-slate-950/50 rounded-lg border border-slate-800 p-3">
                                    <div className="text-[10px] text-slate-500 uppercase tracking-wider mb-1">{f.label}</div>
                                    <div className="text-sm text-white">{f.value}</div>
                                </div>
                            ))}
                        </div>
                    )}
                    {texts.map(t => (
                        <div key={t.label} className="space-y-1">
                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">{t.label}</h4>
                            <div className="text-sm text-slate-300 whitespace-pre-wrap bg-slate-950/50 rounded-lg border border-slate-800 p-3">{t.value}</div>
                        </div>
                    ))}

                    <DomainServersSection servers={d.servers} />

                    {(settings?.dns_check_enabled || last) && (
                        <div className="space-y-2">
                            <div className="flex items-center justify-between">
                                <h4 className="text-sm font-semibold text-white flex items-center gap-2">
                                    <RefreshCw className="h-4 w-4 text-primary" /> DNS check
                                </h4>
                                {settings?.dns_check_enabled && canEdit && (
                                    <Button size="sm" variant="outline" className="h-7 text-xs gap-1" onClick={runCheck} disabled={dnsCheck.isPending}>
                                        {dnsCheck.isPending ? <Spinner size="xs" /> : <RefreshCw className="h-3 w-3" />} Check now
                                    </Button>
                                )}
                            </div>
                            {last ? (
                                <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-xs space-y-1.5">
                                    <div className={cn('flex items-center gap-1.5 font-medium', last.matches_linked_servers ? 'text-emerald-400' : 'text-amber-400')}>
                                        {last.matches_linked_servers ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}
                                        {last.matches_linked_servers ? 'Resolves to the linked servers' : 'Does not match the linked servers'}
                                        <span className="text-slate-500 font-normal ml-auto">{timeAgo(last.checked_at)}</span>
                                    </div>
                                    {(['A', 'AAAA', 'CNAME'] as const).map(t => (
                                        <div key={t} className="flex gap-2">
                                            <span className="w-12 shrink-0 text-slate-500">{t}</span>
                                            <span className="font-mono text-slate-300 break-all">
                                                {last.records[t]?.length ? last.records[t].join(', ') : <span className="text-slate-600">{last.errors?.[t] || '—'}</span>}
                                            </span>
                                        </div>
                                    ))}
                                    {last.unmatched_addresses.length > 0 && (
                                        <p className="text-amber-400">Not a linked server: <span className="font-mono">{last.unmatched_addresses.join(', ')}</span></p>
                                    )}
                                </div>
                            ) : (
                                <p className="text-xs text-slate-500 italic">Not checked yet.</p>
                            )}
                        </div>
                    )}

                    <Separator className="bg-slate-800/60" />
                    <InfraUsageHistory target={{ kind: 'domain', id: d.id }} targetName={d.name} />

                    <div className="flex items-center gap-4 text-xs text-slate-500 border-t border-slate-800 pt-3">
                        <span>Created {timeAgo(d.created_at)}</span>
                        <span>Updated {timeAgo(d.updated_at)}</span>
                    </div>
                </div>
        </DetailShell>
    );
}

// ── Tab ─────────────────────────────────────────────────────────

const BULK_STATUSES = DOMAIN_STATUS_OPTIONS.map(({ value, label }) => ({ value, label }));

export function DomainsTab({
    q, search, onSearch, status, onStatus, expiring, onExpiring, usage, onUsage, sort, onSort, view, onView,
    page, size, onPage, onSize,
}: {
    q: string;
    search: string;
    onSearch: (v: string) => void;
    status: string[];
    onStatus: (v: string[]) => void;
    expiring: boolean;
    onExpiring: (v: boolean) => void;
    usage: string;
    onUsage: (v: string) => void;
    sort: string;
    onSort: (v: string) => void;
    view: string;
    onView: (v: 'cards' | 'table') => void;
    page: number;
    size: number;
    onPage: (n: number) => void;
    onSize: (n: number) => void;
}) {
    const sorting = sortParams(sort);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.infraDomains.max, page, size, setPage: onPage, setSize: onSize, resetKey: [q, status, expiring, usage, sort] });
    const domainsQuery = useInfraDomains({
        q: q || undefined,
        status: status.length ? status : undefined,
        expiring_within: expiring ? 30 : undefined,
        usage: (usage || undefined) as 'in_use' | 'idle' | undefined,
        ...(sorting.sort_by ? sorting : expiring ? { sort_by: 'expires_on' } : {}),
        ...paging.request,
    });
    const { data, isLoading, isFetching } = domainsQuery;
    const domains = data?.items ?? [];
    const total = data?.total ?? 0;
    // Skeleton rows: what this list (in this view) showed last time.
    const tableBodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows(`infra_domains_${view}`, {
        cap: paging.request.limit, fallback: 6,
        rendered: isLoading || domainsQuery.isError ? undefined : domains.length, total: data?.total,
        bodyRef: view === 'table' ? tableBodyRef : undefined,
    });
    const { data: settings } = useInfraSettings();
    const currency = settings?.currency;
    const canCreate = useGlobalPermission('infra_create');
    const canEdit = useGlobalPermission('infra_edit');
    const canDelete = useGlobalPermission('infra_delete');
    const deleteDomain = useDeleteInfraDomain();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const [formOpen, setFormOpen] = useState(false);
    const [bulkAddOpen, setBulkAddOpen] = useState(false);
    const [editing, setEditing] = useState<InfraDomain | null>(null);
    const [detailId, setDetailId] = useState<string | null>(null);
    const [selected, setSelected] = useState<Set<string>>(new Set());
    // A new filter or page starts a new selection.
    const filterKey = JSON.stringify([q, status, expiring, usage, sort, page, size]);
    useEffect(() => { setSelected(new Set()); }, [filterKey]);
    const toggle = (id: string, on: boolean) => setSelected(prev => {
        const next = new Set(prev);
        if (on) next.add(id); else next.delete(id);
        return next;
    });

    const remove = async (d: InfraDomain) => {
        const ok = await confirm({
            title: 'Delete Domain',
            description: `Delete "${d.name}"? Its server links and usage history go with it.`,
            confirmLabel: 'Delete', variant: 'destructive',
        });
        if (!ok) return;
        try {
            await deleteDomain.mutateAsync(d.id);
            // The detail pane mustn't keep showing what's gone.
            setDetailId(cur => (cur === d.id ? null : cur));
            toast.success('Domain deleted');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to delete domain'));
        }
    };
    const filtered = !!(q || status.length || expiring || usage);

    return (
        <div className="space-y-4">
            <div className="flex items-center gap-3 flex-wrap">
                <div className="relative flex-1 min-w-[12rem] max-w-sm">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                    <Input value={search} onChange={e => onSearch(e.target.value)} placeholder="Search domain, registrar…"
                        className="pl-9 bg-slate-900/50 border-slate-800 text-white" />
                </div>
                <MultiSelectFilter
                    label="All statuses" countNoun="status" countNounPlural="statuses" searchable={false}
                    options={DOMAIN_STATUS_OPTIONS.map(s => ({ value: s.value, label: s.label, badgeClass: s.color }))}
                    selected={status} onChange={onStatus}
                />
                <UsageSelect value={usage} onChange={onUsage} />
                <label className="flex items-center gap-2 text-xs text-slate-400 cursor-pointer">
                    <Switch checked={expiring} onCheckedChange={onExpiring} aria-label="Expiring soon" />
                    Expiring within 30 days
                </label>
                <SortSelect value={sort} onChange={onSort} />
                <ViewToggle value={view} onChange={onView} />
                <div className="text-xs text-slate-500 ml-auto">{total} {pluralize(total, 'domain')}</div>
                {canCreate && (
                    <>
                        <Button variant="outline" onClick={() => setBulkAddOpen(true)} className="border-slate-700 text-slate-300 gap-2">
                            <ListPlus className="h-4 w-4" /> Bulk add
                        </Button>
                        <Button onClick={() => { setEditing(null); setFormOpen(true); }} className="bg-primary hover:bg-primary/90 text-white gap-2">
                            <Plus className="h-4 w-4" /> Add Domain
                        </Button>
                    </>
                )}
            </div>

            {canEdit && (
                <InfraBulkBar kind="domain" selected={[...selected]} statuses={BULK_STATUSES}
                    onClear={() => setSelected(new Set())} />
            )}

            <SplitView detail={detailId && <DomainDetailDialog key={detailId} domainId={detailId} onClose={() => setDetailId(null)} />}>
            <LoadSwap loading={isLoading}>
            {isLoading ? (
                <InfraListSkeleton view={view} rows={expected.rows} rowHeight={expected.rowHeight} label="Loading domains" />
            ) : domainsQuery.isError ? (
                <QueryError title="Couldn't load domains" error={domainsQuery.error} onRetry={() => { void domainsQuery.refetch(); }} />
            ) : domains.length === 0 ? (
                <Card className="border-slate-800 bg-slate-900/30">
                    <CardContent className="flex flex-col items-center justify-center py-16 text-center">
                        <Globe className="h-12 w-12 text-slate-700 mb-3" />
                        <p className="text-slate-400 font-medium">{filtered ? 'No domains match' : 'No domains yet'}</p>
                        <p className="text-sm text-slate-600 mt-1">Track registrations, expiry and burned status, and which engagement used each domain.</p>
                    </CardContent>
                </Card>
            ) : view === 'table' ? (
                <div className="rounded-lg border border-slate-800 bg-slate-900/50 overflow-x-auto">
                    <Table>
                        <TableHeader>
                            <TableRow className="border-slate-800 hover:bg-transparent">
                                {canEdit && (
                                    <TableHead className="w-8">
                                        <SelectAllCheckbox ids={domains.map(d => d.id)} selected={selected} onChange={setSelected} />
                                    </TableHead>
                                )}
                                <TableHead>Domain</TableHead>
                                <TableHead>Status</TableHead>
                                <TableHead>Used by</TableHead>
                                <TableHead>Expires</TableHead>
                                <TableHead>Registrar</TableHead>
                                <TableHead className="text-right">Cost</TableHead>
                                <TableHead className="w-16" />
                            </TableRow>
                        </TableHeader>
                        <TableBody ref={tableBodyRef}>
                            {domains.map(d => (
                                <TableRow key={d.id} className={cn('border-slate-800 cursor-pointer text-xs', detailId === d.id && 'bg-primary/10 hover:bg-primary/10')}
                                    aria-current={detailId === d.id || undefined} {...activate(() => setDetailId(d.id))}>
                                    {canEdit && (
                                        <TableCell onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
                                            <Checkbox aria-label={`Select ${d.name}`} checked={selected.has(d.id)} onCheckedChange={c => toggle(d.id, !!c)} />
                                        </TableCell>
                                    )}
                                    <TableCell className="font-mono text-white max-w-[16rem] truncate" title={d.name}>{d.name}</TableCell>
                                    <TableCell><DomainStatusBadge status={d.status} /></TableCell>
                                    <TableCell className="max-w-[18rem]"><UsageBadge usage={d.usage} compact /></TableCell>
                                    <TableCell>
                                        <div className="flex items-center gap-2">
                                            <span className="text-slate-400 whitespace-nowrap">{formatDay(d.expires_on) || '—'}</span>
                                            <ExpiryCountdown domain={d} />
                                        </div>
                                    </TableCell>
                                    <TableCell className="text-slate-400">{d.registrar || '—'}</TableCell>
                                    <TableCell className="text-right whitespace-nowrap"><CostBadge item={d} currency={currency} /></TableCell>
                                    <TableCell>
                                        <div className="flex items-center justify-end gap-0.5">
                                            {canEdit && (
                                                <Button aria-label="Edit" title="Edit" variant="ghost" size="icon" className="h-6 w-6 text-slate-500 hover:text-white"
                                                    onClick={e => { e.stopPropagation(); setEditing(d); setFormOpen(true); }}>
                                                    <Pencil className="h-3 w-3" />
                                                </Button>
                                            )}
                                            {canDelete && (
                                                <Button aria-label="Delete" title="Delete" variant="ghost" size="icon" className="h-6 w-6 text-slate-500 hover:text-red-400"
                                                    onClick={e => { e.stopPropagation(); remove(d); }}>
                                                    <Trash2 className="h-3 w-3" />
                                                </Button>
                                            )}
                                        </div>
                                    </TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            ) : (
                <div className="grid gap-3">
                    {domains.map(d => (
                        <DomainCard key={d.id} d={d} canEdit={canEdit} canDelete={canDelete} currency={currency}
                            selected={selected.has(d.id)} onSelect={canEdit ? on => toggle(d.id, on) : undefined}
                            onView={() => setDetailId(d.id)} active={detailId === d.id}
                            onEdit={() => { setEditing(d); setFormOpen(true); }}
                            onDelete={() => remove(d)} />
                    ))}
                </div>
            )}

            {isLoading
                ? <ListPagination {...paging.pager} total={expected.total ?? 0} placeholder />
                : <ListPagination {...paging.pager} total={total} isFetching={isFetching} />}
            </LoadSwap>
            </SplitView>

            {formOpen && <DomainFormDialog editing={editing} onClose={() => { setFormOpen(false); setEditing(null); }} />}
            {bulkAddOpen && <BulkAddDomainsDialog onClose={() => setBulkAddOpen(false)} />}
            <ConfirmDialog />
        </div>
    );
}
