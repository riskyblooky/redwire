'use client';

/**
 * useFindingDetail — the one implementation behind both finding detail views:
 * the full page (`app/findings/[id]/page.tsx`, cards + sidebar) and the side
 * sheet (`components/engagements/finding-detail-sheet.tsx`, collapsible
 * sections).
 *
 * Pattern (assets / test cases should follow it):
 *  - This hook owns data, permissions, live refresh, every mutation and every
 *    handler (field save, status change, remediation, link/unlink, delete),
 *    plus the modal state those handlers drive. It returns `dialogs` — the
 *    confirm dialog, the link dialog and the two remediation prompts — which
 *    the view renders exactly once.
 *  - Shared presentational pieces live next to it in `finding-detail-*.tsx`;
 *    they take the record + handlers and render content only.
 *  - The view files keep the layout and the wrappers (Card vs
 *    CollapsibleSection), the headings, and navigation (what happens after a
 *    delete, where links point, closing the sheet).
 */

import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
    Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Spinner } from '@/components/ui/spinner';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { LinkEntityDialog, type LinkedIdMap, type LinkResourceType } from '@/components/ui/link-entity-dialog';
import {
    useFinding, useUpdateFinding, useDeleteFinding, setAssetRemediation,
    type Finding, type FindingUpdate,
} from '@/lib/hooks/use-findings';
import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';
import { useScoreModelLabel } from '@/lib/hooks/use-scoring';
import { useFindingReviews } from '@/lib/hooks/use-finding-reviews';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { useEngagementNoteLinks } from '@/lib/hooks/use-notes';
import { useIntelByEntity } from '@/lib/hooks/use-intel';
import { useInfraByEntity } from '@/lib/hooks/use-infra';
import { useCanEdit, useCanDelete } from '@/lib/hooks/use-permissions';
import { useCollaboration, useRecordUpdatedRefresh, useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import {
    useLinkFindingToTestCase, useUnlinkFindingFromTestCase,
    useLinkFindingToVaultItem, useUnlinkFindingFromVaultItem,
    useLinkFindingToCleanup, useUnlinkFindingFromCleanup,
    useLinkAssetToFinding, useUnlinkAssetFromFinding,
} from '@/lib/hooks/use-entity-links';
import type { Asset } from '@/lib/types';

/** A finding's affected asset as the finding endpoint returns it. */
export type FindingAsset = Asset & { remediated?: boolean; port_ids?: string[] };

/** Single-field patch through the update hook (PUT is a partial patch). */
export type SaveFindingField = (patch: Omit<FindingUpdate, 'id'>) => Promise<void>;

/** The finding's assets by name. The API's order isn't stable (it shifts
 *  after an update), which moved the remediation checkboxes under the cursor. */
export function findingAssets(finding: Pick<Finding, 'assets'> | undefined): FindingAsset[] {
    return [...((finding?.assets ?? []) as FindingAsset[])].sort((a, b) =>
        (a.name || '').localeCompare(b.name || '', undefined, { numeric: true }));
}

interface Options {
    /** Engagement the view was opened from (the sheet's tab). Falls back to
     *  the finding's own engagement (the page). Drives permissions, the note
     *  links and the link dialog. */
    engagementId?: string;
    /** After a confirmed, successful delete (navigate away / close). */
    onDeleted: () => void;
}

export function useFindingDetail(id: string, { engagementId, onDeleted }: Options) {
    const queryClient = useQueryClient();
    const statuses = useFindingStatuses();
    // Where "every affected asset is remediated" suggests moving the finding (none: no prompt).
    const remediationTarget = statuses.one('remediation_target');
    const remediationLabel = statuses.label(remediationTarget);

    const { data: finding, isLoading, error } = useFinding(id);
    const engId = engagementId ?? finding?.engagement_id;
    const scoreModelLabel = useScoreModelLabel(finding?.score_model);
    const { data: engagement } = useEngagement(finding?.engagement_id || '');
    const { data: reviewSummary } = useFindingReviews(id);
    // Titles only — the lightweight links map, not every note body.
    const { data: noteLinks } = useEngagementNoteLinks(engId || '');
    const { data: intelItems = [] } = useIntelByEntity('finding', id);
    const { data: infraItems = [] } = useInfraByEntity('finding', id);
    const linkedNotes = noteLinks?.finding[id] ?? [];

    const updateFinding = useUpdateFinding();
    const deleteFinding = useDeleteFinding();
    const canEdit = useCanEdit(engId, 'finding', finding?.created_by);
    const canDelete = useCanDelete(engId, 'finding', finding?.created_by);
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // Live presence + content refresh when a teammate edits this finding.
    const onRecordUpdated = useRecordUpdatedRefresh(['findings', id]);
    const { activeUsers } = useCollaboration({ resourceType: 'finding', resourceId: id, enabled: !!finding, onMessage: onRecordUpdated });
    useLiveInvalidate({ types: ['finding'], id, keys: [['findings', id]] });

    const [linkDialogOpen, setLinkDialogOpen] = useState(false);
    // Remediation prompt — from the last-asset checkbox.
    const [showRemediatePrompt, setShowRemediatePrompt] = useState(false);
    // Remediation prompt — from the status dropdown.
    const [showStatusRemediatePrompt, setShowStatusRemediatePrompt] = useState(false);

    const saveField: SaveFindingField = async (patch) => {
        await updateFinding.mutateAsync({ id, ...patch });
    };

    const saveTechniques = async (ids: string[]) => {
        try {
            await updateFinding.mutateAsync({ id, attack_technique_ids: ids });
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to update techniques'));
        }
    };

    const saveClassification = async (level: string | null, suffix: string | null) => {
        try {
            await updateFinding.mutateAsync({ id, classification_level: level, classification_suffix: suffix });
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to update classification'));
        }
    };

    // Toggle asset remediation with optimistic updates.
    const toggleRemediation = useMutation({
        mutationFn: ({ assetId, remediated }: { assetId: string; remediated: boolean }) =>
            setAssetRemediation({ findingId: id, assetId, remediated }),
        onMutate: async ({ assetId }) => {
            // Cancel outgoing refetches so they don't overwrite the optimistic update.
            await queryClient.cancelQueries({ queryKey: ['findings', id] });
            const previousFinding = queryClient.getQueryData<Finding>(['findings', id]);
            queryClient.setQueryData<Finding>(['findings', id], (old) => {
                if (!old) return old;
                const assets = findingAssets(old).map((a) => a.id === assetId ? { ...a, remediated: !a.remediated } : a);
                return { ...old, assets };
            });
            return { previousFinding };
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['findings', id] });
            toast.success(data.remediated ? 'Asset marked as remediated' : 'Asset remediation reverted');
            // Every asset now remediated → offer to move the finding.
            const cached = queryClient.getQueryData<Finding>(['findings', id]);
            if (cached && data.remediated) {
                const assets = findingAssets(cached);
                const allRemediated = assets.every((a) => a.remediated);
                if (remediationTarget && allRemediated && assets.length > 0 && cached.status !== remediationTarget) {
                    setShowRemediatePrompt(true);
                }
            }
        },
        onError: (_err, _vars, context) => {
            if (context?.previousFinding) {
                queryClient.setQueryData(['findings', id], context.previousFinding);
            }
            toast.error('Failed to update remediation status');
        },
    });
    const toggleAssetRemediation = (assetId: string, remediated: boolean) =>
        toggleRemediation.mutate({ assetId, remediated });

    // Move the finding to the remediation status (status only).
    const markRemediated = useMutation({
        mutationFn: async () => { await updateFinding.mutateAsync({ id, status: remediationTarget! }); },
        onSuccess: () => { toast.success(`Finding marked as ${remediationLabel}`); setShowRemediatePrompt(false); },
        onError: () => { toast.error('Failed to update finding status'); },
    });

    // Mark every asset remediated, then move the finding to the remediation status.
    const markAllAssetsAndRemediate = useMutation({
        mutationFn: async () => {
            const unremediated = findingAssets(finding).filter((a) => !a.remediated);
            for (const asset of unremediated) {
                await setAssetRemediation({ findingId: id, assetId: asset.id, remediated: true });
            }
            await updateFinding.mutateAsync({ id, status: remediationTarget! });
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['findings', id] });
            toast.success(`All assets remediated and finding marked as ${remediationLabel}`);
            setShowStatusRemediatePrompt(false);
        },
        onError: () => { toast.error('Failed to update remediation status'); },
    });

    const handleStatusChange = async (newStatus: string) => {
        if (!finding || newStatus === finding.status) return;
        // Selecting the remediation status with unremediated assets → prompt to bulk-remediate.
        if (remediationTarget && newStatus === remediationTarget) {
            if (findingAssets(finding).some((a) => !a.remediated)) {
                setShowStatusRemediatePrompt(true);
                return;
            }
        }
        // Peer-review gate: block the verify early (backend also enforces this).
        if (statuses.has(newStatus, 'needs_peer_review') && reviewSummary && reviewSummary.required && !reviewSummary.satisfied) {
            const remaining = reviewSummary.min_approvals - reviewSummary.approvals;
            toast.error(
                `Peer review required: this finding needs ${remaining} more approval${remaining === 1 ? '' : 's'} ` +
                `(${reviewSummary.approvals}/${reviewSummary.min_approvals}) before it can be set to ${statuses.label(newStatus)}.`
            );
            return;
        }
        // Warn before verifying with unresolved discussion threads.
        if (statuses.has(newStatus, 'needs_peer_review') && (finding.unresolved_thread_count || 0) > 0) {
            const count = finding.unresolved_thread_count!;
            const ok = await confirm({
                title: `Set to ${statuses.label(newStatus)} with unresolved comments?`,
                description: `This finding has ${count} unresolved discussion ${count === 1 ? 'thread' : 'threads'}. Setting it to ${statuses.label(newStatus)} now will leave ${count === 1 ? 'that thread' : 'those threads'} open. Continue anyway?`,
                confirmLabel: 'Continue anyway',
                variant: 'warning',
            });
            if (!ok) return;
        }
        try {
            await updateFinding.mutateAsync({ id, status: newStatus });
            toast.success(`Status updated to ${newStatus.replace('_', ' ')}`);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to update finding status'));
        }
    };

    const handleDelete = async () => {
        if (!finding) return;
        const confirmed = await confirm({
            title: 'Delete Finding',
            description: 'Are you sure you want to delete this finding? This action cannot be undone.',
        });
        if (!confirmed) return;
        try {
            await deleteFinding.mutateAsync(id);
            toast.success('Finding deleted');
            onDeleted();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete finding'));
        }
    };

    // Link/unlink (asset↔finding runs in the reversed direction).
    const linkTC = useLinkFindingToTestCase();
    const unlinkTC = useUnlinkFindingFromTestCase();
    const linkVault = useLinkFindingToVaultItem();
    const unlinkVault = useUnlinkFindingFromVaultItem();
    const linkCleanup = useLinkFindingToCleanup();
    const unlinkCleanup = useUnlinkFindingFromCleanup();
    const linkAsset = useLinkAssetToFinding();
    const unlinkAsset = useUnlinkAssetFromFinding();

    const handleEntityLink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'testcases') await linkTC.mutateAsync({ entityId: id, resourceId });
        if (type === 'vault') await linkVault.mutateAsync({ entityId: id, resourceId });
        if (type === 'cleanup') await linkCleanup.mutateAsync({ entityId: id, resourceId });
        if (type === 'assets') await linkAsset.mutateAsync({ entityId: resourceId, resourceId: id });
    };
    const handleEntityUnlink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'testcases') await unlinkTC.mutateAsync({ entityId: id, resourceId });
        if (type === 'vault') await unlinkVault.mutateAsync({ entityId: id, resourceId });
        if (type === 'cleanup') await unlinkCleanup.mutateAsync({ entityId: id, resourceId });
        if (type === 'assets') await unlinkAsset.mutateAsync({ entityId: resourceId, resourceId: id });
    };

    const linkedIds: LinkedIdMap = {
        findings: new Set(),
        testcases: new Set((finding?.testcases ?? []).map((t) => t.id)),
        assets: new Set(findingAssets(finding).map((a) => a.id)),
        vault: new Set((finding?.vault_items ?? []).map((v) => v.id)),
        cleanup: new Set((finding?.cleanup_artifacts ?? []).map((c) => c.id)),
        intel: new Set(intelItems.map((i) => i.id)),
        infra: new Set(infraItems.map((i) => i.id)),
    };

    const unremediatedCount = findingAssets(finding).filter((a) => !a.remediated).length;

    const dialogs = (
        <>
            <ConfirmDialog />

            {finding && engId && (
                <LinkEntityDialog
                    open={linkDialogOpen}
                    onOpenChange={setLinkDialogOpen}
                    engagementId={engId}
                    entityType="finding"
                    entityId={id}
                    entityName={finding.title}
                    linkedIds={linkedIds}
                    onLink={handleEntityLink}
                    onUnlink={handleEntityUnlink}
                />
            )}

            {/* Remediation Prompt Dialog — from last-asset checkbox */}
            <Dialog open={showRemediatePrompt} onOpenChange={setShowRemediatePrompt}>
                <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-md">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <CheckCircle2 className="h-5 w-5 text-green-400" />
                            All Assets Remediated
                        </DialogTitle>
                        <DialogDescription className="text-slate-400">
                            All assets for <span className="text-white font-semibold">{finding?.title}</span> have been marked as remediated. Would you like to update the finding status to <span className="text-green-400 font-semibold">{remediationLabel}</span>?
                        </DialogDescription>
                    </DialogHeader>
                    <DialogFooter className="gap-2 sm:gap-0">
                        <Button variant="ghost" className="text-slate-400 hover:text-white" onClick={() => setShowRemediatePrompt(false)}>
                            Not Now
                        </Button>
                        <Button type="submit" className="bg-green-600 hover:bg-green-500 text-white" onClick={() => markRemediated.mutate()} disabled={markRemediated.isPending}>
                            {markRemediated.isPending ? (<><Spinner className="mr-2" /> Updating...</>) : `Mark as ${remediationLabel}`}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* Remediation Prompt Dialog — from status dropdown */}
            <Dialog open={showStatusRemediatePrompt} onOpenChange={setShowStatusRemediatePrompt}>
                <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-md">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <AlertTriangle className="h-5 w-5 text-amber-400" />
                            Unremediated Assets
                        </DialogTitle>
                        <DialogDescription className="text-slate-400">
                            There {unremediatedCount === 1 ? 'is' : 'are'} <span className="text-white font-semibold">{unremediatedCount}</span> unremediated asset{unremediatedCount === 1 ? '' : 's'} on this finding. Marking the finding as <span className="text-green-400 font-semibold">{remediationLabel}</span> will also mark all assets as remediated.
                        </DialogDescription>
                    </DialogHeader>
                    <DialogFooter className="gap-2 sm:gap-0">
                        <Button variant="ghost" className="text-slate-400 hover:text-white" onClick={() => setShowStatusRemediatePrompt(false)}>
                            Cancel
                        </Button>
                        <Button type="submit" className="bg-green-600 hover:bg-green-500 text-white" onClick={() => markAllAssetsAndRemediate.mutate()} disabled={markAllAssetsAndRemediate.isPending}>
                            {markAllAssetsAndRemediate.isPending ? (<><Spinner className="mr-2" /> Remediating...</>) : 'Mark All & Remediate'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </>
    );

    return {
        finding, isLoading, error, engagement, statuses, scoreModelLabel,
        canEdit, canDelete, activeUsers,
        linkedNotes, intelItems, infraItems,
        saveField, saveTechniques, saveClassification,
        handleStatusChange, handleDelete, toggleAssetRemediation,
        openLinkDialog: () => setLinkDialogOpen(true),
        /** Confirm + link + remediation dialogs; render once. */
        dialogs,
    };
}
