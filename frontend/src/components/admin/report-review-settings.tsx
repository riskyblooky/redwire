'use client';

import { useEffect, useState } from 'react';
import { useReportReviewConfig, useUpdateReportReviewConfig } from '@/lib/hooks/use-admin';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { Label } from '@/components/ui/label';
import { FileCheck2, Save } from 'lucide-react';
import { toast } from 'sonner';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { QueryError } from '@/components/ui/query-error';

/** Report review: a final report needs an issued draft with N approvals first
 *  (backend utils/report_review.py). The report's counterpart of PeerReviewSettings. */
export function ReportReviewSettings() {
    const { data, isLoading, isError, error, refetch } = useReportReviewConfig();
    const update = useUpdateReportReviewConfig();
    const canManage = useGlobalPermission('manage_site_settings');

    const [required, setRequired] = useState(false);
    const [minApprovals, setMinApprovals] = useState(1);

    useEffect(() => {
        if (data) {
            setRequired(data.required);
            setMinApprovals(data.min_approvals);
        }
        // Re-seed only when the saved values change, not on every refetch of the same data.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [data?.required, data?.min_approvals]);

    const clamped = Math.max(1, Math.min(20, minApprovals || 1));
    const hasChanges = !!data && (required !== data.required || clamped !== data.min_approvals);

    const handleSave = async () => {
        try {
            await update.mutateAsync({ required, min_approvals: clamped });
            setMinApprovals(clamped);
            toast.success('Report review policy saved');
        } catch {
            toast.error('Failed to update the report review policy');
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <FileCheck2 className="h-4 w-4 text-emerald-400" />
                    Report review
                </CardTitle>
                <CardDescription>
                    Issued reports are a <strong>Draft</strong> or the <strong>Final</strong> document. Require
                    a final to follow a reviewed draft: the engagement&apos;s latest issued version must be a
                    draft with enough approvals and nobody asking for changes. Whoever generated or issued a
                    draft can&apos;t review it, and the gate applies to everyone, including team leads and admins.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {isError ? (
                    // Not the form: its defaults would be saved over the real setting.
                    <QueryError title="Couldn't load the report review policy" error={error} onRetry={() => { void refetch(); }} />
                ) : (<>
                <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 p-3">
                    <div className="space-y-0.5">
                        <Label htmlFor="rr-required" className="text-sm font-medium text-slate-200">
                            Require report review before a final
                        </Label>
                        <p className="text-xs text-slate-500">
                            When off, a final can be issued at any time (drafts can still be reviewed, and the
                            final records the approvals its draft had).
                        </p>
                    </div>
                    <Switch
                        id="rr-required"
                        checked={required}
                        onCheckedChange={setRequired}
                        disabled={isLoading || !canManage}
                    />
                </div>

                <div className="flex items-end gap-3">
                    <div className="space-y-1.5">
                        <Label htmlFor="rr-min" className="text-xs text-slate-400">
                            Minimum approvals
                        </Label>
                        <Input
                            id="rr-min"
                            type="number"
                            min={1}
                            max={20}
                            value={minApprovals}
                            onChange={(e) => setMinApprovals(parseInt(e.target.value, 10) || 0)}
                            disabled={isLoading || !required || !canManage}
                            className="w-24 bg-slate-950/50"
                        />
                    </div>
                    {canManage && <Button
                        onClick={handleSave}
                        disabled={!hasChanges || update.isPending}
                        size="sm"
                        className="gap-1.5"
                    >
                        <Save className="h-3.5 w-3.5" />
                        Save
                    </Button>}
                </div>

                <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-400">
                    {required ? (
                        <p>
                            A final needs a draft with <strong className="text-emerald-400">{clamped}</strong>{' '}
                            {clamped === 1 ? 'approval' : 'approvals'} from someone other than its author. Members
                            who can issue and open the engagement&apos;s reports (report_generate and evidence_view)
                            review it, and are notified when a draft is issued.
                        </p>
                    ) : (
                        <p>Report review is <strong>optional</strong>: a final can be issued without approvals.</p>
                    )}
                    <p className="mt-2">Issuing a final version always needs the <strong>report_finalize</strong>{' '}
                        permission: team leads and admins have it, and you can grant it to any engagement role
                        under Roles.</p>
                </div>
                </>)}
            </CardContent>
        </Card>
    );
}
