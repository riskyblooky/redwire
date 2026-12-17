'use client';

/**
 * Asset detail side sheet (engagement Assets tab): a single column of
 * collapsible sections. Data, handlers and dialogs come from useAssetDetail;
 * the sections' content is shared with the full page
 * (components/assets/asset-detail-sections.tsx). Only the layout and the
 * sheet's navigation (close on navigate) live here.
 */

import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { PinButton } from '@/components/layout/pin-button';
import { SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { DetailSheetShell, LinkedNoteRows } from '@/components/engagements/detail-sheet-parts';
import { VisuallyHidden } from '@radix-ui/react-visually-hidden';
import { Button } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';
import { Pencil, Trash2, FileText, StickyNote, Server, Target, Clock, Shield, Plus, X, ExternalLink, Globe, Link2 } from 'lucide-react';
import { CustomFieldsDisplay } from '@/components/custom-fields/custom-fields-display';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import { useAssetDetail } from '@/components/assets/use-asset-detail';
import {
    AssetNameField, AssetTypeField, AssetIdentifierField, AssetMarkdownField, AssetStatusToggles,
    AssetAddPortForm, AssetPortList, AssetServiceNowItems, AssetLinkButton, AssetLinkedResources,
    AssetMetadata, AssetDiscussion,
} from '@/components/assets/asset-detail-sections';
import { useTypeColor } from '@/lib/hooks/use-configurable-types';

interface AssetDetailSheetProps {
    assetId: string | null;
    engagementId: string;
    open: boolean;
    onOpenChange: (open: boolean) => void;
    /** When true, background stays interactive (no overlay, no scroll lock). */
    nonModal?: boolean;
}

export function AssetDetailSheet({ assetId, engagementId, open, onOpenChange, nonModal }: AssetDetailSheetProps) {
    const router = useRouter();
    const close = () => onOpenChange(false);
    const d = useAssetDetail(assetId || '', { engagementId, active: open, onDeleted: close });
    const { canEdit, saveField } = d;
    const fieldProps = { canEdit, saveField };
    const typeColor = useTypeColor('asset');
    const returnQuery = `?engagementId=${engagementId}&tab=assets`;

    return (
        <>
            <DetailSheetShell
                open={open}
                onOpenChange={onOpenChange}
                nonModal={nonModal}
                record={d.asset}
                isLoading={d.isLoading}
                error={d.error}
                loadingTitle="Loading asset details"
                accentColor={(asset) => typeColor(asset.asset_type)}
            >
                {(asset) => {
                    const portCount = asset.ports?.length ?? 0;
                    return (
                    <>
                            {/* Header */}
                            <SheetHeader className="p-5 pb-0">
                                <div className="flex items-start justify-between gap-3 pr-8">
                                    <div className="min-w-0">
                                        <VisuallyHidden><SheetTitle>{asset.name}</SheetTitle></VisuallyHidden>
                                        <AssetNameField asset={asset} {...fieldProps} className="text-xl font-bold text-white tracking-tight" />
                                        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                                            <AssetTypeField asset={asset} {...fieldProps} />
                                            <AssetIdentifierField asset={asset} {...fieldProps} />
                                            {d.engagement && (
                                                <Link
                                                    href={`/engagements/${d.engagement.id}?tab=assets`}
                                                    className="text-xs text-primary hover:underline flex items-center gap-1"
                                                    onClick={close}
                                                >
                                                    <Target className="h-3 w-3" /> {d.engagement.name}
                                                </Link>
                                            )}
                                        </div>
                                    </div>
                                </div>

                                {/* Action buttons */}
                                <div className="flex items-center gap-2 mt-3 pt-3 border-t border-slate-800/60">
                                    <PinButton kind="asset" id={asset.id} label={asset.name || asset.identifier || 'Asset'} engagementId={asset.engagement_id} engagementName={d.engagement?.name} />
                                    <Button
                                        size="sm" variant="outline"
                                        className="border-slate-700 text-slate-300 text-xs h-8"
                                        onClick={() => { close(); router.push(`/assets/${asset.id}${returnQuery}`); }}
                                    >
                                        <ExternalLink className="h-3.5 w-3.5 mr-1.5" /> Full Page
                                    </Button>
                                    {canEdit && (
                                        <Button
                                            size="sm" variant="outline"
                                            className="border-slate-700 text-slate-300 text-xs h-8"
                                            onClick={() => { close(); router.push(`/assets/${asset.id}/edit${returnQuery}`); }}
                                        >
                                            <Pencil className="h-3.5 w-3.5 mr-1.5" /> Edit
                                        </Button>
                                    )}
                                    <div className="ml-auto flex items-center gap-2">
                                        {d.activeUsers.length > 0 && <PresenceIndicator users={d.activeUsers} />}
                                        <VersionHistoryPanel entityType="asset" entityId={asset.id} currentData={asset} />
                                        {d.canDelete && (
                                            <Button
                                                size="sm" variant="outline"
                                                className="border-red-500/20 text-red-400 hover:bg-red-500/10 text-xs h-8"
                                                onClick={d.handleDelete}
                                            >
                                                <Trash2 className="h-3.5 w-3.5 mr-1.5" /> Delete
                                            </Button>
                                        )}
                                    </div>
                                </div>
                            </SheetHeader>

                            {/* Content */}
                            <div className="flex-1 p-5 space-y-5 overflow-y-auto">

                                <CollapsibleSection title="Status" icon={Shield} iconColor="text-emerald-400">
                                    <AssetStatusToggles asset={asset} canEdit={canEdit} onToggle={d.toggleStatus} compact />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                {(asset.description || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Description" icon={FileText} iconColor="text-primary">
                                            <AssetMarkdownField asset={asset} {...fieldProps} field="description"
                                                previewWrapperClassName="bg-slate-950/30 p-3 rounded-lg border border-slate-800/50" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(asset.notes || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Internal Notes" icon={StickyNote} iconColor="text-teal-400">
                                            <AssetMarkdownField asset={asset} {...fieldProps} field="notes"
                                                previewWrapperClassName="bg-slate-900/40 p-3 rounded-lg border border-slate-800/60" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                <CollapsibleSection
                                    title={`Ports${portCount > 0 ? ` (${portCount})` : ''}`}
                                    icon={Server}
                                    iconColor="text-cyan-400"
                                    right={canEdit && (
                                        <button
                                            onClick={d.toggleAddPort}
                                            className="text-[10px] text-primary hover:text-primary/80 transition-colors flex items-center gap-0.5"
                                        >
                                            {d.addPortOpen ? <X className="h-3 w-3" /> : <Plus className="h-3 w-3" />}
                                            {d.addPortOpen ? 'Cancel' : 'Add'}
                                        </button>
                                    )}
                                >
                                    {d.addPortOpen && <AssetAddPortForm onAdd={d.addPort} isPending={d.isAddingPort} compact />}
                                    <AssetPortList asset={asset} canEdit={canEdit} onRemove={d.removePort} compact />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                {(d.cmdbLoading || d.cmdbItems.length > 0) && (
                                    <>
                                        <CollapsibleSection
                                            title={`ServiceNow CMDB${d.cmdbItems.length > 0 ? ` (${d.cmdbItems.length})` : ''}`}
                                            icon={Globe}
                                            iconColor="text-orange-400"
                                        >
                                            <AssetServiceNowItems items={d.cmdbItems} loading={d.cmdbLoading} />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                <CollapsibleSection
                                    title="Linked Resources"
                                    icon={Link2}
                                    iconColor="text-indigo-400"
                                    contentClassName="space-y-3"
                                    right={canEdit ? <AssetLinkButton onClick={d.openLinkDialog} /> : undefined}
                                >
                                    <AssetLinkedResources
                                        asset={asset}
                                        engagementId={engagementId}
                                        findings={d.assetFindings}
                                        onNavigate={close}
                                    />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                <CustomFieldsDisplay entity="asset" value={asset.custom_fields} />

                                {d.linkedNotes.length > 0 && (
                                    <>
                                        <Separator className="bg-slate-800/60" />
                                        <CollapsibleSection title={`Linked Notes (${d.linkedNotes.length})`} icon={StickyNote} iconColor="text-teal-400">
                                            <LinkedNoteRows notes={d.linkedNotes} engagementId={engagementId} onNavigate={close} />
                                        </CollapsibleSection>
                                    </>
                                )}
                                <Separator className="bg-slate-800/60" />

                                <CollapsibleSection title="Metadata" icon={Clock} iconColor="text-slate-400" contentClassName="space-y-3">
                                    <AssetMetadata asset={asset} users={d.engagement?.assigned_users} />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                <AssetDiscussion asset={asset} users={d.engagement?.assigned_users} />
                            </div>
                    </>
                    );
                }}
            </DetailSheetShell>

            {d.dialogs}
        </>
    );
}
