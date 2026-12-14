'use client';

/**
 * bulk-add-domains-dialog.tsx — add many domains from a pasted list (one per
 * line, or separated by spaces / commas; `#` starts a comment), with shared
 * registrar, expiry, status and cost (POST /infra/domains/bulk-add,
 * infra_create, up to 200). Names already registered are skipped and
 * invalid ones listed in the result.
 */

import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { ListPlus } from 'lucide-react';
import { apiErrorMessage } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';
import { Spinner } from '@/components/ui/spinner';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
    useBulkAddInfraDomains, useInfraSettings, type InfraDomainBulkAddResult, type InfraDomainStatus,
} from '@/lib/hooks/use-infra-domains';
import type { CostPeriod } from '@/lib/hooks/use-infra';
import { cn, pluralize } from '@/lib/utils';
import { CostFields, costAmountValue } from './infra-usage';

const MAX = 200;
const STATUSES: { value: InfraDomainStatus; label: string }[] = [
    { value: 'AVAILABLE', label: 'Available' },
    { value: 'IN_USE', label: 'In use' },
    { value: 'BURNED', label: 'Burned' },
    { value: 'RETIRED', label: 'Retired' },
];

/** Same split as the API: lines, spaces, commas, semicolons; `#` comments. */
function countNames(text: string): number {
    const names = new Set<string>();
    for (const line of text.split(/\r?\n/)) {
        for (const t of line.split('#')[0].split(/[\s,;]+/)) {
            if (t) names.add(t.toLowerCase().replace(/\.$/, ''));
        }
    }
    return names.size;
}

export function BulkAddDomainsDialog({ onClose }: { onClose: () => void }) {
    const bulkAdd = useBulkAddInfraDomains();
    const { data: settings } = useInfraSettings();
    const [text, setText] = useState('');
    const [registrar, setRegistrar] = useState('');
    const [expires, setExpires] = useState('');
    const [autoRenew, setAutoRenew] = useState(false);
    const [status, setStatus] = useState<InfraDomainStatus>('AVAILABLE');
    const [amount, setAmount] = useState('');
    const [period, setPeriod] = useState<CostPeriod>('YEARLY');
    const [result, setResult] = useState<InfraDomainBulkAddResult | null>(null);
    const count = useMemo(() => countNames(text), [text]);
    const field = 'bg-slate-800/50 border-slate-700 text-white';

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        const cost = costAmountValue(amount);
        try {
            const r = await bulkAdd.mutateAsync({
                text, registrar: registrar.trim() || null, expires_on: expires || null, auto_renew: autoRenew, status,
                cost_amount: cost, cost_period: cost == null ? null : period,
            });
            setResult(r);
            if (r.created.length) toast.success(`${r.created.length} ${pluralize(r.created.length, 'domain')} added`);
            else toast.warning('No new domains added');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to add domains'));
        }
    };

    return (
        <Dialog open onOpenChange={o => { if (!o) onClose(); }}>
            <DialogContent className="bg-slate-900 border-slate-700 text-white sm:max-w-lg max-h-[85vh] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2"><ListPlus className="h-5 w-5 text-primary" /> Add domains in bulk</DialogTitle>
                    <DialogDescription>
                        Paste up to {MAX} domains, one per line. Ones already registered are skipped.
                    </DialogDescription>
                </DialogHeader>
                {result ? (
                    <div className="space-y-3 text-sm">
                        <p className="text-emerald-400">{result.created.length} {pluralize(result.created.length, 'domain')} added.</p>
                        {result.existing.length > 0 && (
                            <div>
                                <p className="text-slate-300">Already registered (skipped):</p>
                                <p className="font-mono text-xs text-slate-500 break-all">{result.existing.join(', ')}</p>
                            </div>
                        )}
                        {result.duplicates.length > 0 && (
                            <p className="text-xs text-slate-500">Listed more than once (added once): <span className="font-mono">{result.duplicates.join(', ')}</span></p>
                        )}
                        {result.invalid.length > 0 && (
                            <div>
                                <p className="text-amber-400">Not valid domain names:</p>
                                <ul className="text-xs text-slate-400 space-y-0.5">
                                    {result.invalid.map((x, i) => <li key={i}><span className="font-mono">{x.value}</span>: {x.error}</li>)}
                                </ul>
                            </div>
                        )}
                        <div className="flex justify-end gap-2 pt-2">
                            <Button variant="outline" className="border-slate-700 text-slate-300" onClick={() => setResult(null)}>Add more</Button>
                            <Button className="bg-primary hover:bg-primary/90 text-white" onClick={onClose}>Done</Button>
                        </div>
                    </div>
                ) : (
                    <form onSubmit={submit} className="space-y-4">
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Domains *</Label>
                            <Textarea value={text} onChange={e => setText(e.target.value)} required
                                className={cn(field, 'min-h-[140px] font-mono text-xs')}
                                placeholder={'login-portal.example.com\nupdates-cdn.example.net'} />
                            <p className={cn('text-xs', count > MAX ? 'text-amber-400' : 'text-slate-500')}>
                                {count} {pluralize(count, 'name')}{count > MAX ? ` (at most ${MAX})` : ''}
                            </p>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Registrar</Label>
                                <Input value={registrar} onChange={e => setRegistrar(e.target.value)} className={field} />
                            </div>
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Status</Label>
                                <Select value={status} onValueChange={v => setStatus(v as InfraDomainStatus)}>
                                    <SelectTrigger className={field}><SelectValue /></SelectTrigger>
                                    <SelectContent>
                                        {STATUSES.map(s => <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>)}
                                    </SelectContent>
                                </Select>
                            </div>
                        </div>
                        <div className="grid grid-cols-2 gap-3 items-end">
                            <div className="space-y-2">
                                <Label className="text-slate-300 text-sm">Expires</Label>
                                <Input type="date" value={expires} onChange={e => setExpires(e.target.value)} className={field} />
                            </div>
                            <label className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 px-3 h-9 text-sm text-slate-300">
                                Auto-renew <Switch checked={autoRenew} onCheckedChange={setAutoRenew} />
                            </label>
                        </div>
                        <CostFields amount={amount} period={period} onAmount={setAmount} onPeriod={setPeriod}
                            currency={settings?.currency} fieldClass={field} />
                        <div className="flex justify-end gap-2 pt-2">
                            <Button type="button" variant="outline" onClick={onClose} className="border-slate-700 text-slate-300">Cancel</Button>
                            <Button type="submit" disabled={bulkAdd.isPending || count === 0 || count > MAX} className="bg-primary hover:bg-primary/90 text-white">
                                {bulkAdd.isPending ? <><Spinner className="mr-2" /> Adding…</> : `Add ${count || ''} ${pluralize(count, 'domain')}`}
                            </Button>
                        </div>
                    </form>
                )}
            </DialogContent>
        </Dialog>
    );
}
