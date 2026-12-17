'use client';

import { useEffect, useState } from 'react';
import { usePeerReviewConfig, useUpdatePeerReviewConfig } from '@/lib/hooks/use-admin';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { Label } from '@/components/ui/label';
import { ShieldCheck, Save } from 'lucide-react';
import { toast } from 'sonner';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';
import { QueryError } from '@/components/ui/query-error';

export function PeerReviewSettings() {
    const { data, isLoading, isError, error, refetch } = usePeerReviewConfig();
    const update = useUpdatePeerReviewConfig();
    const canManage = useGlobalPermission('manage_site_settings');
    const findingStatuses = useFindingStatuses();
    const peerReviewed = findingStatuses.withRole('needs_peer_review').map(k => findingStatuses.label(k)).join(', ');

    const [required, setRequired] = useState(false);
    const [minApprovals, setMinApprovals] = useState(2);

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
            toast.success('Peer review policy saved');
        } catch {
            toast.error('Failed to update peer review policy');
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-emerald-400" />
                    Finding peer review
                </CardTitle>
                <CardDescription>
                    Require a minimum number of independent operator approvals before any
                    finding can enter a status with the <strong>Needs peer review</strong> role
                    ({peerReviewed || 'none'}). The finding&apos;s own
                    author never counts toward its approvals, and the gate applies to
                    everyone — including team leads and admins performing the verify.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {isError ? (
                    // Not the form: its defaults would be saved over the real setting.
                    <QueryError title="Couldn't load the peer review policy" error={error} onRetry={() => { void refetch(); }} />
                ) : (<>
                <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 p-3">
                    <div className="space-y-0.5">
                        <Label htmlFor="pr-required" className="text-sm font-medium text-slate-200">
                            Require peer review to verify
                        </Label>
                        <p className="text-xs text-slate-500">
                            When off, findings can be verified without any approvals (reviews
                            are still recorded for audit).
                        </p>
                    </div>
                    <Switch
                        id="pr-required"
                        checked={required}
                        onCheckedChange={setRequired}
                        disabled={isLoading || !canManage}
                    />
                </div>

                <div className="flex items-end gap-3">
                    <div className="space-y-1.5">
                        <Label htmlFor="pr-min" className="text-xs text-slate-400">
                            Minimum approvals
                        </Label>
                        <Input
                            id="pr-min"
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
                            A finding needs <strong className="text-emerald-400">{clamped}</strong>{' '}
                            distinct non-author {clamped === 1 ? 'approval' : 'approvals'} before it
                            can move to Verified. Any operator who can view the finding can review it.
                        </p>
                    ) : (
                        <p>Peer review is <strong>optional</strong>. Anyone with permission to edit
                            a finding&apos;s status can verify it directly.</p>
                    )}
                </div>
                </>)}
            </CardContent>
        </Card>
    );
}
