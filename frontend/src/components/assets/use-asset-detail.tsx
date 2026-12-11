'use client';

/**
 * useAssetDetail — the one implementation behind both asset detail views:
 * the full page (`app/assets/[id]/page.tsx`, cards + sidebar) and the side
 * sheet (`components/engagements/asset-detail-sheet.tsx`, collapsible
 * sections). Same pattern as `components/findings/use-finding-detail.tsx`:
 *  - This hook owns data, permissions, live refresh, every mutation and every
 *    handler (field save, status toggle, port add/remove, link/unlink,
 *    delete), plus the modal state those handlers drive. It returns
 *    `dialogs` — the confirm dialog and the link dialog — which the view
 *    renders exactly once.
 *  - Shared presentational pieces live next to it in `asset-detail-*.tsx`;
 *    they take the record + handlers and render content only.
 *  - The view files keep the layout and the wrappers (Card vs
 *    CollapsibleSection), the headings, and navigation (what happens after a
 *    delete, where links point, closing the sheet).
 */

import { actionLabel } from '@/lib/activity-style';
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { LinkEntityDialog, type LinkedIdMap, type LinkResourceType } from '@/components/ui/link-entity-dialog';
import api, { apiErrorMessage } from '@/lib/api';
import {
    useAsset, useUpdateAsset, useDeleteAsset, useAddAssetPort, useDeleteAssetPort,
    type AssetUpdate,
} from '@/lib/hooks/use-assets';
import { useFindings } from '@/lib/hooks/use-findings';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { useEngagementNoteLinks } from '@/lib/hooks/use-notes';
import { useCanEdit, useCanDelete } from '@/lib/hooks/use-permissions';
import { useCollaboration, useRecordUpdatedRefresh, useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import {
    useLinkAssetToFinding, useUnlinkAssetFromFinding,
    useLinkAssetToTestCase, useUnlinkAssetFromTestCase,
    useLinkAssetToVaultItem, useUnlinkAssetFromVaultItem,
    useLinkAssetToCleanup, useUnlinkAssetFromCleanup,
} from '@/lib/hooks/use-entity-links';
import type { CleanupArtifact } from '@/lib/hooks/use-cleanup-artifacts';
import type { Asset, AssetPort } from '@/lib/types';

/** Single-field patch through the update hook (PUT is a partial patch). */
export type SaveAssetField = (patch: Omit<AssetUpdate, 'id'>) => Promise<void>;

export type AssetStatusField = 'is_scanned' | 'is_pwned' | 'in_scope';

/** A linked vault item as the asset endpoint returns it. */
export interface AssetVaultRef { id: string; name: string; item_type?: string }
/** A linked cleanup artifact as the asset endpoint returns it. */
export type AssetCleanupRef = Partial<CleanupArtifact> & { id: string; title: string; status?: string };

export interface NewAssetPort { port_number: number; protocol: 'TCP' | 'UDP'; service_name?: string }

/** One ServiceNow CMDB configuration item from the servicenow-cmdb plugin. */
export interface ServiceNowCi {
    sys_id?: string;
    name?: string;
    link?: string;
    class?: string;
    ip_address?: string;
    fqdn?: string;
    status?: string;
    os?: string;
    os_version?: string;
    location?: string;
    company?: string;
}

const byName = (a?: string, b?: string) => (a || '').localeCompare(b || '', undefined, { numeric: true });

/** Ports by number, then protocol — a copy (sorting in place mutated the query cache). */
export function assetPorts(asset: Pick<Asset, 'ports'> | undefined): AssetPort[] {
    return [...(asset?.ports ?? [])].sort((a, b) => a.port_number - b.port_number || a.protocol.localeCompare(b.protocol));
}

/** The asset's linked test cases / vault items / cleanup artifacts by name:
 *  the API's order isn't stable across updates. */
export function assetTestcases(asset: Pick<Asset, 'testcases'> | undefined) {
    return [...(asset?.testcases ?? [])].sort((a, b) => byName(a.title, b.title));
}
export function assetVaultItems(asset: Pick<Asset, 'vault_items'> | undefined): AssetVaultRef[] {
    return [...((asset?.vault_items ?? []) as AssetVaultRef[])].sort((a, b) => byName(a.name, b.name));
}
export function assetCleanups(asset: Pick<Asset, 'cleanup_artifacts'> | undefined): AssetCleanupRef[] {
    return [...((asset?.cleanup_artifacts ?? []) as AssetCleanupRef[])].sort((a, b) => byName(a.title, b.title));
}

interface Options {
    /** Engagement the view was opened from (the sheet's tab). Falls back to
     *  the asset's own engagement (the page). Drives permissions, the
     *  findings / note lookups and the link dialog. */
    engagementId?: string;
    /** Whether the view is showing (the sheet stays mounted while closed):
     *  gates presence, live refresh and the CMDB lookup. Default true. */
    active?: boolean;
    /** After a confirmed, successful delete (navigate away / close). */
    onDeleted: () => void;
}

export function useAssetDetail(id: string, { engagementId, active = true, onDeleted }: Options) {
    const { data: asset, isLoading, error } = useAsset(id);
    const engId = engagementId ?? asset?.engagement_id;
    const { data: engagement } = useEngagement(engId || '');
    const { data: findings = [] } = useFindings({ engagement_id: engId });
    // Titles only — the lightweight links map, not every note body.
    const { data: noteLinks } = useEngagementNoteLinks(engId || '');
    const linkedNotes = noteLinks?.asset[id] ?? [];
    const assetFindings = findings.filter((f) => f.asset_ids?.includes(id) || f.assets?.some((a) => a.id === id));

    const updateAsset = useUpdateAsset();
    const deleteAsset = useDeleteAsset();
    const addPortMutation = useAddAssetPort();
    const deletePort = useDeleteAssetPort();
    const canEdit = useCanEdit(engId, 'asset', asset?.created_by);
    const canDelete = useCanDelete(engId, 'asset', asset?.created_by);
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // Live presence + content refresh when a teammate edits this asset.
    const onRecordUpdated = useRecordUpdatedRefresh(['assets', id]);
    const { activeUsers } = useCollaboration({ resourceType: 'asset', resourceId: id, enabled: !!asset && active, onMessage: onRecordUpdated });
    useLiveInvalidate({ types: ['asset'], id, keys: [['assets', id]], enabled: active });

    const [linkDialogOpen, setLinkDialogOpen] = useState(false);
    const [addPortOpen, setAddPortOpen] = useState(false);

    // ServiceNow CMDB enrichment (servicenow-cmdb plugin; absent plugin → nothing shown).
    const [cmdbItems, setCmdbItems] = useState<ServiceNowCi[]>([]);
    const [cmdbLoading, setCmdbLoading] = useState(false);
    useEffect(() => {
        if (!id || !active) { setCmdbItems([]); return; }
        let cancelled = false;
        setCmdbLoading(true);
        // Through the shared axios instance — a bare fetch() carried no
        // Authorization header, so this always 401'd and never showed data.
        api.get<{ enrichment?: { results?: ServiceNowCi[] } | null }>(`/plugins/servicenow-cmdb/enrichment/${id}`)
            .then((r) => { if (!cancelled) setCmdbItems(r.data?.enrichment?.results ?? []); })
            .catch(() => { if (!cancelled) setCmdbItems([]); })
            .finally(() => { if (!cancelled) setCmdbLoading(false); });
        return () => { cancelled = true; };
    }, [id, active]);

    const saveField: SaveAssetField = async (patch) => {
        await updateAsset.mutateAsync({ id, ...patch });
    };

    const toggleStatus = async (field: AssetStatusField) => {
        if (!asset) return;
        try {
            await updateAsset.mutateAsync({ id, [field]: !asset[field] });
        } catch (e) {
            toast.error(getErrorMessage(e, `Failed to update ${actionLabel(field)}`));
        }
    };

    /** Resolves true when the port was added (the form then resets). */
    const addPort = async (port: NewAssetPort): Promise<boolean> => {
        try {
            await addPortMutation.mutateAsync({ assetId: id, ...port });
            setAddPortOpen(false);
            toast.success('Port added');
            return true;
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Failed to add port'));
            return false;
        }
    };

    const removePort = async (port: AssetPort) => {
        const confirmed = await confirm({
            title: 'Remove Port',
            description: `Remove port ${port.port_number}/${port.protocol.toLowerCase()} from this asset?`,
        });
        if (!confirmed) return;
        try {
            await deletePort.mutateAsync({ assetId: id, portId: port.id });
            toast.success('Port removed');
        } catch {
            toast.error('Failed to remove port');
        }
    };

    const handleDelete = async () => {
        if (!asset) return;
        const confirmed = await confirm({
            title: 'Delete Asset',
            description: 'Are you sure you want to delete this asset?',
        });
        if (!confirmed) return;
        try {
            await deleteAsset.mutateAsync(id);
            toast.success('Asset deleted');
            onDeleted();
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to delete asset'));
        }
    };

    const linkFinding = useLinkAssetToFinding();
    const unlinkFinding = useUnlinkAssetFromFinding();
    const linkTC = useLinkAssetToTestCase();
    const unlinkTC = useUnlinkAssetFromTestCase();
    const linkVault = useLinkAssetToVaultItem();
    const unlinkVault = useUnlinkAssetFromVaultItem();
    const linkCleanup = useLinkAssetToCleanup();
    const unlinkCleanup = useUnlinkAssetFromCleanup();

    const handleEntityLink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'findings') await linkFinding.mutateAsync({ entityId: id, resourceId });
        if (type === 'testcases') await linkTC.mutateAsync({ entityId: id, resourceId });
        if (type === 'vault_items') await linkVault.mutateAsync({ entityId: id, resourceId });
        if (type === 'cleanup_artifacts') await linkCleanup.mutateAsync({ entityId: id, resourceId });
    };
    const handleEntityUnlink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'findings') await unlinkFinding.mutateAsync({ entityId: id, resourceId });
        if (type === 'testcases') await unlinkTC.mutateAsync({ entityId: id, resourceId });
        if (type === 'vault_items') await unlinkVault.mutateAsync({ entityId: id, resourceId });
        if (type === 'cleanup_artifacts') await unlinkCleanup.mutateAsync({ entityId: id, resourceId });
    };

    const linkedIds: LinkedIdMap = {
        findings: new Set(assetFindings.map((f) => f.id)),
        testcases: new Set(assetTestcases(asset).map((t) => t.id)),
        assets: new Set(),
        vault_items: new Set(assetVaultItems(asset).map((v) => v.id)),
        cleanup_artifacts: new Set(assetCleanups(asset).map((c) => c.id)),
        intel: new Set(),
        infra: new Set(),
    };

    const dialogs = (
        <>
            <ConfirmDialog />

            {asset && engId && (
                <LinkEntityDialog
                    open={linkDialogOpen}
                    onOpenChange={setLinkDialogOpen}
                    engagementId={engId}
                    entityType="asset"
                    entityId={id}
                    entityName={asset.name}
                    linkedIds={linkedIds}
                    onLink={handleEntityLink}
                    onUnlink={handleEntityUnlink}
                />
            )}
        </>
    );

    return {
        asset, isLoading, error, engagement, engId,
        canEdit, canDelete, activeUsers,
        assetFindings, linkedNotes,
        cmdbItems, cmdbLoading,
        saveField, toggleStatus, handleDelete, isDeleting: deleteAsset.isPending,
        addPort, removePort, isAddingPort: addPortMutation.isPending,
        addPortOpen, toggleAddPort: () => setAddPortOpen((o) => !o),
        openLinkDialog: () => setLinkDialogOpen(true),
        /** Confirm + link dialogs; render once. */
        dialogs,
    };
}
