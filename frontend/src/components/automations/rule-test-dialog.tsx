'use client';

/**
 * Dry run of one automation rule (POST /automations/{id}/test): pick a
 * recent matching event, then see which conditions match and what each
 * action would do with its resolved parameters. Nothing is sent and
 * nothing is recorded. Needs automation_edit.
 */

import { useState } from 'react';
import { Check, FlaskConical, X } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { getErrorMessage } from '@/components/ui/confirm-dialog';
import { toast } from 'sonner';
import { timeAgo } from '@/lib/utils';
import { actionLabel } from '@/lib/automation-actions';
import { AutomationStatusBadge } from '@/components/automations/rule-runs-dialog';
import {
    useAutomationTestEvents,
    useTestAutomation,
    type AutomationDryRun,
    type AutomationRule,
    type AutomationTestEvent,
    type DryRunParamValue,
} from '@/lib/hooks/use-automations';

const NEWEST = '__newest__';

const PARAM_LABELS: Record<string, string> = {
    recipients: 'Recipients',
    skipped_recipients: 'Skipped recipients',
    filtered_recipients: 'Filtered by the domain allowlist',
    role: 'Role',
    title: 'Title',
    message: 'Message',
    link: 'Link',
    method: 'Method',
    url: 'URL',
    header_names: 'Headers',
    content_type: 'Content type',
    body: 'Body',
    target_allowed: 'Target allowed',
    subject: 'Subject',
    resource_type: 'Resource type',
    resource_id: 'Resource',
    tags_to_add: 'Tags to add',
    tags_already_present: 'Already tagged',
};

function eventLabel(e: AutomationTestEvent): string {
    if (e.source === 'schedule') return e.details || e.resource_name || e.id;
    const name = e.resource_name || e.resource_type || 'event';
    return e.created_at ? `${name} · ${timeAgo(e.created_at)}` : name;
}

function isRecord(v: DryRunParamValue): v is { [key: string]: DryRunParamValue } {
    return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function personName(v: DryRunParamValue): string {
    if (isRecord(v)) {
        const full = typeof v.full_name === 'string' ? v.full_name : '';
        const user = typeof v.username === 'string' ? v.username : '';
        return full ? `${full}${user ? ` (@${user})` : ''}` : user || String(v.id ?? '');
    }
    return String(v);
}

function ParamValue({ name, value }: { name: string; value: DryRunParamValue }) {
    if (value === null || value === undefined || value === '') return <span className="text-slate-500">—</span>;
    if (typeof value === 'boolean') return <span>{value ? 'Yes' : 'No'}</span>;
    if (Array.isArray(value)) {
        if (value.length === 0) return <span className="text-slate-500">none</span>;
        return <span>{value.map(personName).join(', ')}</span>;
    }
    if (isRecord(value)) return <span>{personName(value)}</span>;
    if (name === 'body' || name === 'message') {
        return (
            <pre className="whitespace-pre-wrap break-all rounded bg-slate-950/60 border border-slate-800 p-2 text-[11px] text-slate-300 max-h-48 overflow-auto">
                {String(value)}
            </pre>
        );
    }
    return <span className="break-all">{String(value)}</span>;
}

function Result({ result }: { result: AutomationDryRun }) {
    return (
        <div className="space-y-4">
            <div className="flex items-center gap-2 flex-wrap">
                <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-xs font-medium ${result.would_fire
                    ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                    : 'bg-slate-500/10 text-slate-400 border-slate-500/20'}`}>
                    {result.would_fire ? 'Conditions match: the rule would fire' : 'Conditions don’t match: the rule would not fire'}
                </span>
                <span className="text-[11px] text-muted-foreground">Nothing was sent or recorded.</span>
            </div>
            {result.event ? (
                <p className="text-xs text-slate-400">
                    Event: <span className="text-slate-200">{result.event.details || result.event.resource_name || result.event.action}</span>
                </p>
            ) : (
                <p className="text-xs text-slate-400">No matching event: tested on a bare context with the rule&apos;s trigger.</p>
            )}

            {result.conditions.length > 0 && (
                <div>
                    <Label className="text-slate-300 text-xs">Conditions</Label>
                    <ul className="mt-1.5 space-y-1">
                        {result.conditions.map((c, i) => (
                            <li key={i} className="flex items-center gap-2 text-xs">
                                {c.matched
                                    ? <Check className="h-3.5 w-3.5 text-emerald-400 shrink-0" aria-label="matched" />
                                    : <X className="h-3.5 w-3.5 text-red-400 shrink-0" aria-label="not matched" />}
                                <span className="text-slate-200">{c.field} {c.operator} {String(c.value ?? '')}</span>
                                <span className="text-slate-500">(actual: {c.actual === null || c.actual === undefined ? 'not set' : Array.isArray(c.actual) ? c.actual.join(', ') : String(c.actual)})</span>
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            <div>
                <Label className="text-slate-300 text-xs">
                    Actions{result.would_fire ? '' : ' (if the conditions matched)'}
                </Label>
                {result.actions.length === 0 && <p className="text-xs text-slate-500 mt-1">The rule has no actions.</p>}
                <div className="mt-1.5 space-y-2">
                    {result.actions.map(a => (
                        <div key={a.index} className="rounded-lg border border-slate-700/40 bg-slate-800/40 p-3">
                            <div className="flex items-center gap-2 mb-2">
                                <span className="text-sm font-medium text-slate-200">{a.index + 1}. {actionLabel(a.type)}</span>
                                <AutomationStatusBadge status={a.status} />
                                {a.detail && <span className="text-[11px] text-slate-400">{a.detail}</span>}
                            </div>
                            <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-xs">
                                {Object.entries(a.params).map(([k, v]) => (
                                    <div key={k} className="contents">
                                        <dt className="text-slate-500">{PARAM_LABELS[k] || k}</dt>
                                        <dd className="text-slate-300 min-w-0"><ParamValue name={k} value={v} /></dd>
                                    </div>
                                ))}
                            </dl>
                        </div>
                    ))}
                </div>
            </div>
        </div>
    );
}

export function RuleTestDialog({ rule, onClose }: { rule: AutomationRule; onClose: () => void }) {
    const isManual = rule.trigger_type === 'manual';
    const { data: events, isLoading, isError } = useAutomationTestEvents(isManual ? null : rule.id);
    const test = useTestAutomation();
    const [eventId, setEventId] = useState<string>(NEWEST);
    const [result, setResult] = useState<AutomationDryRun | null>(null);

    const run = async () => {
        try {
            setResult(await test.mutateAsync({ id: rule.id, event_id: eventId === NEWEST ? null : eventId }));
        } catch (error) {
            toast.error(getErrorMessage(error, 'Dry run failed'));
        }
    };

    return (
        <Dialog open onOpenChange={(v) => !v && onClose()}>
            <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto bg-slate-900 border-slate-700">
                <DialogHeader>
                    <DialogTitle className="text-white flex items-center gap-2">
                        <FlaskConical className="h-5 w-5 text-primary" />
                        Test: {rule.name}
                    </DialogTitle>
                </DialogHeader>
                <p className="text-xs text-muted-foreground -mt-2">
                    A dry run: evaluates the conditions and resolves each action. Nothing is sent, no tags change,
                    and it isn&apos;t added to the run history.
                </p>

                <div className="flex items-end gap-2">
                    {!isManual && (
                        <div className="flex-1 min-w-0">
                            <Label className="text-slate-300 text-xs">Event</Label>
                            <Select value={eventId} onValueChange={(v) => { setEventId(v); setResult(null); }}>
                                <SelectTrigger className="mt-1 bg-slate-800 border-slate-700 text-white text-xs h-8">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value={NEWEST}>
                                        {isLoading ? 'Loading events…' : isError ? "Couldn't load events (bare context)" : (events || []).length ? 'Newest matching event' : 'No matching event (bare context)'}
                                    </SelectItem>
                                    {(events || []).map(e => (
                                        <SelectItem key={e.id} value={e.id}>{eventLabel(e)}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </div>
                    )}
                    <Button onClick={run} disabled={test.isPending} className="bg-primary hover:bg-primary/90 text-white gap-1.5 h-8">
                        <FlaskConical className="h-3.5 w-3.5" />
                        {test.isPending ? 'Testing…' : 'Run test'}
                    </Button>
                </div>

                {result && <Result result={result} />}
            </DialogContent>
        </Dialog>
    );
}
