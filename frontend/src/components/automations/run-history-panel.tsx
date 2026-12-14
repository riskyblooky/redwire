'use client';

/**
 * The Automations page's History tab: every visible rule's runs in one
 * server-paged list, newest first. Org rules show with automation_view;
 * personal rules only to their owner. Filter by status, by org / personal,
 * by text (rule name or the record it fired on), or click a rule name to
 * see just that rule.
 */

import { useState } from 'react';
import { History, Search, X } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { ListPagination } from '@/components/ui/list-pagination';
import { QueryError } from '@/components/ui/query-error';
import { PAGE_SIZES } from '@/lib/list-params';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { pluralize } from '@/lib/utils';
import { AUTOMATION_STATUS_LABEL } from '@/lib/automation-actions';
import { RunsTable } from '@/components/automations/rule-runs-dialog';
import {
    useAllAutomationRuns, type AutomationRunStatus, type TriggerType,
} from '@/lib/hooks/use-automations';

const STATUSES: AutomationRunStatus[] = ['SUCCESS', 'PARTIAL', 'FAILED', 'SKIPPED'];
const ALL = 'all';

export function RunHistoryPanel({ triggers, canViewOrg }: { triggers: TriggerType[]; canViewOrg: boolean }) {
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState<number>(PAGE_SIZES[0]);
    const [status, setStatus] = useState<AutomationRunStatus | null>(null);
    const [scope, setScope] = useState<'org' | 'personal' | null>(null);
    const [rule, setRule] = useState<{ id: string; name: string } | null>(null);
    const [search, setSearch] = useState('');
    const q = useDebounce(search.trim(), 300);

    const { data, isLoading, isError, error, refetch, isFetching } = useAllAutomationRuns({
        page, pageSize, status, scope: canViewOrg ? scope : null, ruleId: rule?.id, q,
    });
    const runs = data?.items || [];
    const total = data?.total ?? 0;
    const triggerLabel = (t: string) => (t === 'manual' ? 'Run now' : triggers.find(x => x.value === t)?.label || t);
    const filtered = !!(status || scope || rule || q);
    const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(1); };

    return (
        <div>
            <div className="flex flex-wrap items-center gap-2 mb-4">
                <div className="relative flex-1 min-w-[220px]">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                    <Input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }}
                        placeholder="Search rule or record…" aria-label="Search runs"
                        className="pl-10 bg-slate-800/50 border-slate-700 text-white" />
                </div>
                <Select value={status || ALL} onValueChange={(v) => reset(setStatus)(v === ALL ? null : v as AutomationRunStatus)}>
                    <SelectTrigger className="w-[150px] bg-slate-800/50 border-slate-700 text-white" aria-label="Status">
                        <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                        <SelectItem value={ALL}>All statuses</SelectItem>
                        {STATUSES.map(s => <SelectItem key={s} value={s}>{AUTOMATION_STATUS_LABEL[s]}</SelectItem>)}
                    </SelectContent>
                </Select>
                {canViewOrg && (
                    <Select value={scope || ALL} onValueChange={(v) => reset(setScope)(v === ALL ? null : v as 'org' | 'personal')}>
                        <SelectTrigger className="w-[150px] bg-slate-800/50 border-slate-700 text-white" aria-label="Rules">
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                            <SelectItem value={ALL}>All rules</SelectItem>
                            <SelectItem value="org">Org rules</SelectItem>
                            <SelectItem value="personal">My rules</SelectItem>
                        </SelectContent>
                    </Select>
                )}
                {rule && (
                    <span className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-800/60 px-2 py-1 text-xs text-slate-200">
                        Rule: {rule.name}
                        <button type="button" aria-label="Show all rules" onClick={() => reset(setRule)(null)}
                            className="text-slate-400 hover:text-white">
                            <X className="h-3.5 w-3.5" />
                        </button>
                    </span>
                )}
            </div>

            <p className="text-xs text-muted-foreground mb-2">
                {data ? <>{total} {pluralize(total, 'run')}{filtered ? ' match' : ''}. </> : null}
                Each rule keeps its newest 200 runs; dry runs aren&apos;t recorded. Click a row for each action&apos;s result.
            </p>

            {isLoading ? (
                <div className="py-16 text-center text-sm text-slate-500">Loading run history…</div>
            ) : isError ? (
                <QueryError error={error} onRetry={() => refetch()} title="Couldn't load the run history" />
            ) : runs.length === 0 ? (
                <div className="py-16 text-center text-sm text-slate-500 flex flex-col items-center gap-2">
                    <History className="h-6 w-6 text-slate-600" />
                    {filtered ? 'No runs match these filters.' : 'No rule has fired yet.'}
                </div>
            ) : (
                <div className="rounded-lg border border-slate-800 bg-card">
                    <RunsTable runs={runs} triggerLabel={triggerLabel} showRule
                        onRuleClick={(run) => reset(setRule)({ id: run.rule_id, name: run.rule_name || '' })} />
                </div>
            )}
            <ListPagination page={page} pageSize={pageSize} total={total} isFetching={isFetching}
                onPageChange={setPage} onPageSizeChange={(n) => { setPageSize(n); setPage(1); }} />
        </div>
    );
}
