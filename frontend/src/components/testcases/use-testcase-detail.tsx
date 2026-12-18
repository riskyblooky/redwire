'use client';

/**
 * useTestCaseDetail — the one implementation behind both test case detail
 * views: the full page (`app/testcases/[id]/page.tsx`, cards + sidebar) and
 * the side sheet (`components/engagements/testcase-detail-sheet.tsx`,
 * collapsible sections).
 *
 * Same pattern as `components/findings/use-finding-detail.tsx`:
 *  - This hook owns data, permissions, live refresh, every mutation and every
 *    handler (field save, execution result, link/unlink, delete), plus the
 *    modal state those handlers drive. It returns `dialogs` — the confirm
 *    dialog and the link dialog — which the view renders exactly once.
 *  - Shared presentational pieces live next to it in `testcase-detail-*.tsx`;
 *    they take the record + handlers and render content only.
 *  - The view files keep the layout and the wrappers (Card vs
 *    CollapsibleSection), the headings, and navigation (what happens after a
 *    delete, where links point, closing the sheet).
 */

import { useState } from 'react';
import { toast } from 'sonner';
import { apiErrorMessage } from '@/lib/api';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { LinkEntityDialog, type LinkedIdMap, type LinkResourceType } from '@/components/ui/link-entity-dialog';
import {
    useTestCase, useUpdateTestCase, useDeleteTestCase, useUnlinkFinding, useUnlinkAsset,
    type TestCase, type TestCaseUpdate,
} from '@/lib/hooks/use-testcases';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { useEngagementNoteLinks } from '@/lib/hooks/use-notes';
import { useIntelByEntity } from '@/lib/hooks/use-intel';
import { useInfraByEntity } from '@/lib/hooks/use-infra';
import { useCanEdit, useCanDelete, usePermission } from '@/lib/hooks/use-permissions';
import { useAuthStore } from '@/stores/auth-store';
import { useCollaboration, useRecordUpdatedRefresh, useLiveInvalidate, otherEditorsOf, type PresenceUser } from '@/lib/hooks/use-collaboration';
import {
    useLinkTestCaseToFinding, useUnlinkTestCaseFromFinding,
    useLinkTestCaseToAsset, useUnlinkTestCaseFromAsset,
    useLinkTestCaseToVaultItem, useUnlinkTestCaseFromVaultItem,
    useLinkTestCaseToCleanup, useUnlinkTestCaseFromCleanup,
} from '@/lib/hooks/use-entity-links';

/** A port of a linked asset that this test case covers. */
export interface TestCaseLinkedPort {
    id: string;
    port_number: number;
    protocol: string;
    state?: string;
}

/** A test case's linked asset as the test case endpoint returns it. */
export type TestCaseAsset = NonNullable<TestCase['assets']>[number] & { linked_ports?: TestCaseLinkedPort[] };

/** Single-field patch through the update hook (PUT is a partial patch). */
export type SaveTestCaseField = (patch: Omit<TestCaseUpdate, 'id'>) => Promise<void>;

const byName = <T,>(key: (x: T) => string | undefined) => (a: T, b: T) =>
    (key(a) || '').localeCompare(key(b) || '', undefined, { numeric: true });

/** The test case's linked records by name. The API's order isn't stable (it
 *  can shift after an update), which moved the unlink buttons under the cursor. */
export function testcaseLinks(testcase: TestCase | undefined) {
    return {
        findings: [...(testcase?.findings ?? [])].sort(byName((f) => f.title)),
        assets: [...((testcase?.assets ?? []) as TestCaseAsset[])].sort(byName((a) => a.name)),
        vaultItems: [...(testcase?.vault_items ?? [])].sort(byName((v) => v.name)),
        cleanups: [...(testcase?.cleanup_artifacts ?? [])].sort(byName((c) => c.title)),
    };
}

/** Execution-result recording state + handlers (the Execution Result section). */
export interface TestCaseExecution {
    /** Draft actual result while recording. */
    actualResult: string;
    setActualResult: (v: string) => void;
    isRecording: boolean;
    /** Other users editing this test case (recording a result or on its edit
     *  page) — the banner shown while recording. */
    otherEditors: PresenceUser[];
    /** First recording ("Record Execution Result"): keeps the draft as is. */
    beginRecording: () => void;
    /** "Update Result": seeds the draft with the saved actual result. */
    beginUpdate: () => void;
    cancel: () => void;
    /** Mark executed with a verdict (null = no verdict). */
    record: (success: boolean | null) => Promise<void>;
    /** Save the actual result only (execution status untouched). */
    saveResult: () => Promise<void>;
}

interface Options {
    /** Engagement the view was opened from (the sheet's tab). Falls back to
     *  the test case's own engagement (the page). Drives permissions, the note
     *  links and the link dialog. */
    engagementId?: string;
    /** The sheet's open state: presence and live refresh run only while it
     *  is open. Omitted on the page. */
    open?: boolean;
    /** After a confirmed, successful delete (navigate away / close). */
    onDeleted: () => void;
}

export function useTestCaseDetail(id: string, { engagementId, open, onDeleted }: Options) {
    const { data: testcase, isLoading, error, refetch } = useTestCase(id);
    const engId = engagementId ?? testcase?.engagement_id;
    const { data: engagement } = useEngagement(testcase?.engagement_id || '');
    // Titles only — the lightweight links map, not every note body.
    const { data: noteLinks } = useEngagementNoteLinks(engId || '');
    const { data: intelItems = [] } = useIntelByEntity('testcase', id);
    const { data: infraItems = [] } = useInfraByEntity('testcase', id);
    const linkedNotes = noteLinks?.testcase[id] ?? [];

    const updateTestCase = useUpdateTestCase();
    const deleteTestCase = useDeleteTestCase();
    const unlinkFindingMutation = useUnlinkFinding();
    const unlinkAssetMutation = useUnlinkAsset();
    const canEdit = useCanEdit(engId, 'testcase', testcase?.created_by);
    const canDelete = useCanDelete(engId, 'testcase', testcase?.created_by);
    const canCreateFinding = usePermission(engId, 'finding_create');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // Live presence + content refresh when a teammate edits this test case
    // (the sheet only while it's open).
    // While a result is being recorded the channel is tagged 'edit', so the
    // recorder and anyone on the edit page see each other's banner.
    const [isRecording, setIsRecording] = useState(false);
    const onRecordUpdated = useRecordUpdatedRefresh(['testcases', id]);
    const { activeUsers } = useCollaboration({
        resourceType: 'testcase',
        resourceId: id,
        onMessage: onRecordUpdated,
        enabled: !!testcase && (open ?? true),
        mode: isRecording ? 'edit' : 'view',
    });
    const currentUserId = useAuthStore(s => s.user?.id);
    const otherEditors = otherEditorsOf(activeUsers, currentUserId);
    useLiveInvalidate({
        types: ['testcase'],
        id,
        keys: [['testcases', id]],
        enabled: open === undefined ? true : !!testcase && open,
    });

    const [linkDialogOpen, setLinkDialogOpen] = useState(false);
    const [actualResult, setActualResult] = useState('');

    const saveField: SaveTestCaseField = async (patch) => {
        if (!testcase) return;
        await updateTestCase.mutateAsync({ id, ...patch });
    };

    const saveDetection = (value: string) => {
        saveField({ detection_result: value }).catch(() => toast.error('Failed to update detection'));
    };

    const saveTechniques = async (ids: string[]) => {
        try {
            await updateTestCase.mutateAsync({ id, attack_technique_ids: ids });
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to update techniques'));
        }
    };

    const saveClassification = async (level: string | null, suffix: string | null) => {
        try {
            await updateTestCase.mutateAsync({ id, classification_level: level, classification_suffix: suffix });
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to update classification'));
        }
    };

    const execution: TestCaseExecution = {
        actualResult,
        setActualResult,
        isRecording,
        otherEditors,
        beginRecording: () => setIsRecording(true),
        beginUpdate: () => {
            setActualResult(testcase?.actual_result || '');
            setIsRecording(true);
        },
        cancel: () => setIsRecording(false),
        record: async (success) => {
            if (!testcase) return;
            try {
                await updateTestCase.mutateAsync({
                    id,
                    actual_result: actualResult || (testcase.actual_result || ''),
                    is_executed: true,
                    is_successful: success,
                });
                setIsRecording(false);
                toast.success(success === true ? 'Marked as passed' : success === false ? 'Marked as failed' : 'Result recorded (no verdict)');
                refetch();
            } catch {
                toast.error('Failed to update test case result');
            }
        },
        // Leaves is_executed / is_successful untouched, for logging
        // incremental work before deciding an outcome.
        saveResult: async () => {
            if (!testcase) return;
            try {
                await updateTestCase.mutateAsync({ id, actual_result: actualResult });
                setIsRecording(false);
                toast.success('Result saved');
                refetch();
            } catch {
                toast.error('Failed to save result');
            }
        },
    };

    // The rows' own unlink buttons (the link dialog uses the entity-link hooks below).
    const unlinkFinding = (findingId: string) =>
        unlinkFindingMutation.mutate({ testcaseId: id, findingId }, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not unlink the finding')) });
    const unlinkAsset = (assetId: string) =>
        unlinkAssetMutation.mutate({ testcaseId: id, assetId }, { onError: (e) => toast.error(apiErrorMessage(e, 'Could not unlink the asset')) });

    const handleDelete = async () => {
        if (!testcase) return;
        const confirmed = await confirm({
            title: 'Delete Test Case',
            description: 'Are you sure you want to delete this test case? This action cannot be undone.',
        });
        if (!confirmed) return;
        try {
            await deleteTestCase.mutateAsync({ id });
            toast.success('Test case deleted');
            onDeleted();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete test case'));
        }
    };

    // Link dialog.
    const linkFinding = useLinkTestCaseToFinding();
    const unlinkFindingLink = useUnlinkTestCaseFromFinding();
    const linkAsset = useLinkTestCaseToAsset();
    const unlinkAssetLink = useUnlinkTestCaseFromAsset();
    const linkVault = useLinkTestCaseToVaultItem();
    const unlinkVault = useUnlinkTestCaseFromVaultItem();
    const linkCleanup = useLinkTestCaseToCleanup();
    const unlinkCleanup = useUnlinkTestCaseFromCleanup();

    const handleEntityLink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'findings') await linkFinding.mutateAsync({ entityId: id, resourceId });
        if (type === 'assets') await linkAsset.mutateAsync({ entityId: id, resourceId });
        if (type === 'vault_items') await linkVault.mutateAsync({ entityId: id, resourceId });
        if (type === 'cleanup_artifacts') await linkCleanup.mutateAsync({ entityId: id, resourceId });
    };
    const handleEntityUnlink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'findings') await unlinkFindingLink.mutateAsync({ entityId: id, resourceId });
        if (type === 'assets') await unlinkAssetLink.mutateAsync({ entityId: id, resourceId });
        if (type === 'vault_items') await unlinkVault.mutateAsync({ entityId: id, resourceId });
        if (type === 'cleanup_artifacts') await unlinkCleanup.mutateAsync({ entityId: id, resourceId });
    };

    const links = testcaseLinks(testcase);
    const linkedIds: LinkedIdMap = {
        findings: new Set(links.findings.map((f) => f.id)),
        testcases: new Set(),
        assets: new Set(links.assets.map((a) => a.id)),
        vault_items: new Set(links.vaultItems.map((v) => v.id)),
        cleanup_artifacts: new Set(links.cleanups.map((c) => c.id)),
        intel: new Set(intelItems.map((i) => i.id)),
        infra: new Set(infraItems.map((i) => i.id)),
    };

    const dialogs = (
        <>
            <ConfirmDialog />

            {testcase && engId && (
                <LinkEntityDialog
                    open={linkDialogOpen}
                    onOpenChange={setLinkDialogOpen}
                    engagementId={engId}
                    entityType="testcase"
                    entityId={id}
                    entityName={testcase.title}
                    linkedIds={linkedIds}
                    onLink={handleEntityLink}
                    onUnlink={handleEntityUnlink}
                />
            )}
        </>
    );

    return {
        testcase, isLoading, error, engagement,
        canEdit, canDelete, canCreateFinding, activeUsers,
        linkedNotes, intelItems, infraItems,
        saveField, saveDetection, saveTechniques, saveClassification,
        execution, unlinkFinding, unlinkAsset, handleDelete,
        openLinkDialog: () => setLinkDialogOpen(true),
        /** Confirm + link dialogs; render once. */
        dialogs,
    };
}
