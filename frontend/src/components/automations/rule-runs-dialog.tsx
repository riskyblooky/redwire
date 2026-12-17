'use client';

/**
 * Run history of one automation rule: a table of firings (newest first)
 * with a status badge each; a row expands to the per-action results (the
 * webhook's HTTP status or error, how many people were notified, ...).
 * Webhook URLs, headers and bodies are never stored, so never shown.
 */

import { Fragment, useState } from 'react';
import { ChevronDown, ChevronRight, History } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { formatDateTime } from '@/lib/dates';
import { parseUTCDate, pluralize } from '@/lib/utils';
import { actionLabel, AUTOMATION_STATUS_LABEL, AUTOMATION_STATUS_STYLE } from '@/lib/automation-actions';
import { useAutomationRuns, type AutomationRule, type AutomationRun, type TriggerType } from '@/lib/hooks/use-automations';

export function AutomationStatusBadge({ status, className = '' }: { status: string; className?: string }) {
    return (
        <span className={`inline-flex items-center px-2 py-0.5 rounded-md border text-[11px] font-medium ${AUTOMATION_STATUS_STYLE[status] || AUTOMATION_STATUS_STYLE.SKIPPED} ${className}`}>
            {AUTOMATION_STATUS_LABEL[status] || status}
        </span>
    );
}

function duration(run: AutomationRun): string {
    if (!run.finished_at) return '';
    const ms = parseUTCDate(run.finished_at).getTime() - parseUTCDate(run.started_at).getTime();
    if (!Number.isFinite(ms) || ms < 0) return '';
    return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function summary(run: AutomationRun): string {
    const n = (s: string) => run.action_results.filter(r => r.status === s).length;
    const parts = [
        n('SUCCESS') && `${n('SUCCESS')} ok`,
        n('FAILED') && `${n('FAILED')} failed`,
        n('SKIPPED') && `${n('SKIPPED')} skipped`,
    ].filter(Boolean);
    return parts.length ? parts.join(', ') : 'no actions';
}

type LogRun = AutomationRun & { rule_name?: string; rule_is_personal?: boolean };

/** The run table shared by one rule's dialog and the all-rules History tab;
 *  ``showRule`` adds the Rule column (click a name to filter to that rule). */
export function RunsTable({
    runs,
    triggerLabel,
    showRule = false,
    onRuleClick,
}: {
    runs: LogRun[];
    triggerLabel: (trigger: string) => string;
    showRule?: boolean;
    onRuleClick?: (run: LogRun) => void;
}) {
    const [expanded, setExpanded] = useState<Set<string>>(new Set());
    const toggle = (id: string) => setExpanded(prev => {
        const next = new Set(prev);
        if (next.has(id)) next.delete(id); else next.add(id);
        return next;
    });
    return (
        <Table>
            <TableHeader>
                <TableRow className="border-slate-800 hover:bg-transparent">
                    <TableHead className="w-6" />
                    <TableHead className="text-slate-400">Started</TableHead>
                    {showRule && <TableHead className="text-slate-400">Rule</TableHead>}
                    <TableHead className="text-slate-400">Status</TableHead>
                    <TableHead className="text-slate-400">Trigger</TableHead>
                    <TableHead className="text-slate-400">On</TableHead>
                    <TableHead className="text-slate-400">Actions</TableHead>
                </TableRow>
            </TableHeader>
            <TableBody>
                {runs.map((run: LogRun) => {
                    const open = expanded.has(run.id);
                    return (
                        <Fragment key={run.id}>
                            <TableRow
                                className="border-slate-800 cursor-pointer hover:bg-accent/40"
                                onClick={() => toggle(run.id)}
                            >
                                <TableCell className="text-slate-500">
                                    <button type="button" aria-expanded={open}
                                        aria-label={open ? 'Hide action results' : 'Show action results'}
                                        onClick={(e) => { e.stopPropagation(); toggle(run.id); }}
                                        className="rounded p-0.5 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                                        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                                    </button>
                                </TableCell>
                                <TableCell className="text-xs text-slate-300 whitespace-nowrap">
                                    {formatDateTime(run.started_at)}
                                    {duration(run) && <span className="text-slate-500"> · {duration(run)}</span>}
                                </TableCell>
                                {showRule && (
                                    <TableCell className="text-xs max-w-[200px]">
                                        {onRuleClick ? (
                                            <button type="button" onClick={(e) => { e.stopPropagation(); onRuleClick(run); }}
                                                className="text-slate-200 hover:text-white hover:underline truncate max-w-full text-left"
                                                title={`Show only "${run.rule_name}"`}>
                                                {run.rule_name}
                                            </button>
                                        ) : <span className="text-slate-200 truncate">{run.rule_name}</span>}
                                        {run.rule_is_personal && <span className="ml-1.5 text-[10px] text-slate-500">personal</span>}
                                    </TableCell>
                                )}
                                <TableCell><AutomationStatusBadge status={run.status} /></TableCell>
                                <TableCell className="text-xs text-slate-300">{triggerLabel(run.trigger_type)}</TableCell>
                                <TableCell className="text-xs text-slate-300 max-w-[220px] truncate" title={run.resource_name || ''}>
                                    {run.resource_name || run.resource_type || '—'}
                                </TableCell>
                                <TableCell className="text-xs text-slate-400">{summary(run)}</TableCell>
                            </TableRow>
                            {open && (
                                <TableRow className="border-slate-800 hover:bg-transparent">
                                    <TableCell />
                                    <TableCell colSpan={showRule ? 6 : 5} className="pb-3">
                                        {run.action_results.length === 0 ? (
                                            <p className="text-xs text-slate-500">The rule has no actions.</p>
                                        ) : (
                                            <ul className="space-y-1.5">
                                                {run.action_results.map(r => (
                                                    <li key={r.index} className="flex items-start gap-2 text-xs">
                                                        <AutomationStatusBadge status={r.status} className="shrink-0" />
                                                        <span className="text-slate-200 font-medium shrink-0">
                                                            {r.index + 1}. {actionLabel(r.type)}
                                                        </span>
                                                        {r.detail && <span className="text-slate-400 break-all">{r.detail}</span>}
                                                    </li>
                                                ))}
                                            </ul>
                                        )}
                                    </TableCell>
                                </TableRow>
                            )}
                        </Fragment>
                    );
                })}
            </TableBody>
        </Table>
    );
}

export function RuleRunsDialog({
    rule,
    triggers,
    onClose,
}: {
    rule: AutomationRule;
    triggers: TriggerType[];
    onClose: () => void;
}) {
    // Every kept run (backend models/automation.py RUN_HISTORY_PER_RULE): the
    // dialog says up to 200 are kept, so it lists them all, not the first 50.
    const { data, isLoading, isError } = useAutomationRuns(rule.id, 200);
    const runs = data?.items || [];
    const triggerLabel = (t: string) => (t === 'manual' ? 'Run now' : triggers.find(x => x.value === t)?.label || t);

    return (
        <Dialog open onOpenChange={(v) => !v && onClose()}>
            <DialogContent className="max-w-3xl max-h-[85vh] overflow-y-auto bg-slate-900 border-slate-700">
                <DialogHeader>
                    <DialogTitle className="text-white flex items-center gap-2">
                        <History className="h-5 w-5 text-primary" />
                        Runs: {rule.name}
                    </DialogTitle>
                </DialogHeader>
                <p className="text-xs text-muted-foreground -mt-2">
                    {data ? <>{data.total} {pluralize(data.total, 'run')} recorded (the newest 200 are kept){runs.length < data.total ? <>; showing the newest {runs.length}</> : null}. </> : null}
                    Dry runs aren&apos;t recorded.
                </p>

                {isLoading ? (
                    <div className="py-10 text-center text-sm text-slate-500">Loading runs…</div>
                ) : isError ? (
                    <div className="py-10 text-center text-sm text-red-400">Couldn&apos;t load the run history.</div>
                ) : runs.length === 0 ? (
                    <div className="py-10 text-center text-sm text-slate-500">This rule hasn&apos;t fired yet.</div>
                ) : (
                    <RunsTable runs={runs} triggerLabel={triggerLabel} />
                )}
            </DialogContent>
        </Dialog>
    );
}
