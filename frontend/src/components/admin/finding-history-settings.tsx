'use client';

import { useEffect, useState } from 'react';
import { History, Save } from 'lucide-react';
import { toast } from 'sonner';
import { useFindingHistoryConfig, useUpdateFindingHistoryConfig, type FindingHistoryConfig } from '@/lib/hooks/use-admin';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { QueryError } from '@/components/ui/query-error';

const SCOPES: { value: FindingHistoryConfig['scope']; label: string; hint: string }[] = [
    { value: 'tree', label: 'The whole client family',
        hint: "A parent client and its sub-clients share one history: a finding in a sub-client's engagement can be linked to the parent's earlier one." },
    { value: 'exact', label: 'The same client only',
        hint: 'Each client, sub-clients included, has its own history.' },
];

/** Finding history (docs/finding-history.md): which engagements count as
 *  the same client's for linking a finding to an earlier one. */
export function FindingHistorySettings() {
    const { data, isError, error, refetch, isLoading } = useFindingHistoryConfig();
    const update = useUpdateFindingHistoryConfig();
    const canManage = useGlobalPermission('manage_site_settings');
    const [scope, setScope] = useState<FindingHistoryConfig['scope']>('tree');

    useEffect(() => { if (data) setScope(data.scope); }, [data?.scope]); // eslint-disable-line react-hooks/exhaustive-deps

    const save = async () => {
        try {
            await update.mutateAsync({ scope });
            toast.success('Finding history setting saved');
        } catch {
            toast.error('Failed to update the finding history setting');
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <History className="h-4 w-4 text-primary" />
                    Finding history
                </CardTitle>
                <CardDescription>
                    A finding can be linked to the same finding in an earlier engagement for the same client, so reports
                    say it was reported before. Choose what counts as the same client. Existing links are kept either way.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {isError ? (
                    <QueryError title="Couldn't load the finding history setting" error={error} onRetry={() => { void refetch(); }} />
                ) : (<>
                    <div role="radiogroup" aria-label="Same client means" className="grid gap-2 sm:grid-cols-2">
                        {SCOPES.map((s) => (
                            <button key={s.value} type="button" role="radio" aria-checked={scope === s.value}
                                disabled={isLoading || !canManage} onClick={() => setScope(s.value)}
                                className={cn('rounded-lg border p-3 text-left transition-colors disabled:cursor-not-allowed',
                                    scope === s.value ? 'border-primary bg-primary/10' : 'border-slate-800 bg-slate-950/50 hover:bg-accent/40')}>
                                <div className="text-sm font-medium text-slate-200">{s.label}</div>
                                <div className="mt-0.5 text-xs text-slate-500">{s.hint}</div>
                            </button>
                        ))}
                    </div>
                    {canManage && (
                        <div className="flex justify-end">
                            <Button onClick={save} size="sm" className="gap-1.5" disabled={!data || scope === data.scope || update.isPending}>
                                <Save className="h-3.5 w-3.5" />Save
                            </Button>
                        </div>
                    )}
                </>)}
            </CardContent>
        </Card>
    );
}
