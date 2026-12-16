/**
 * assets/[id]/page.tsx — Asset Detail Page
 *
 * Layout only: main column cards (description, internal notes, custom
 * fields; ports with inline add/remove; other engagements the host was seen
 * in; ServiceNow CMDB enrichment), a right
 * sidebar (status toggles, linked resources, metadata) and the full-width
 * discussion.
 *
 * Data, permissions, mutations, handlers and the confirm / link dialogs come
 * from useAssetDetail; section content is shared with the detail sheet via
 * components/assets/asset-detail-sections.tsx.
 */
'use client';

import { RecordUnavailable } from '@/components/ui/record-unavailable';
import { useParams } from '@/lib/hooks/use-params';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useRef } from 'react';
import { useGoBack } from '@/lib/nav-history';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { ArrowLeft, Pencil, Trash2, FileText, StickyNote, Server, Target, Network, Plus, X, Globe, History } from 'lucide-react';
import Link from 'next/link';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import { CustomFieldsDisplay } from '@/components/custom-fields/custom-fields-display';
import { useAssetDetail } from '@/components/assets/use-asset-detail';
import {
    AssetNameField, AssetTypeField, AssetIdentifierField, AssetMarkdownField, AssetStatusToggles,
    AssetAddPortForm, AssetPortList, AssetServiceNowItems, AssetLinkButton, AssetLinkedResources,
    AssetMetadata, AssetDiscussion, AssetSeenBefore,
} from '@/components/assets/asset-detail-sections';
import { useTypeColor } from '@/lib/hooks/use-configurable-types';
import { Spinner } from '@/components/ui/spinner';
import { TYPE_FALLBACK_HEX } from '@/lib/type-style';
import { PinButton } from '@/components/layout/pin-button';
import { useRecordVisit } from '@/lib/hooks/use-recents';

export default function AssetDetailPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = useParams(params);
    const router = useRouter();
    const searchParams = useSearchParams();
    const returnEngagementId = searchParams?.get('engagementId');
    const returnTab = searchParams?.get('tab') || 'assets';
    // Back: the page you came from, else this record's engagement tab
    // (the list root only before the record has loaded).
    const engagementIdRef = useRef<string | null>(null);
    const backFallback = useCallback(() => {
        const eng = returnEngagementId || engagementIdRef.current;
        return eng ? `/engagements/${eng}?tab=${returnTab}` : '/assets';
    }, [returnEngagementId, returnTab]);
    const goBack = useGoBack(`/assets/${id}`, backFallback);

    const d = useAssetDetail(id, { onDeleted: goBack });
    const { asset, isLoading, error, engagement, canEdit, canDelete, saveField } = d;
    useEffect(() => { engagementIdRef.current = asset?.engagement_id ?? null; }, [asset?.engagement_id]);
    useRecordVisit('asset', asset?.id, asset?.name || asset?.identifier, { engagementId: asset?.engagement_id, engagementName: engagement?.name });
    const fieldProps = { canEdit, saveField };
    const typeColor = useTypeColor('asset');

    if (isLoading) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }

    if (error || !asset) {
        return <RecordUnavailable error={error} noun="Asset" backPath="/assets" />;
    }

    const portCount = asset.ports?.length ?? 0;

    return (
        <DashboardLayout>
            <div className="p-6 space-y-6">
                {/* Header */}
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-4">
                        <Button aria-label="Back"
                            variant="ghost"
                            size="icon"
                            onClick={goBack}
                            className="text-slate-400 hover:text-white"
                        >
                            <ArrowLeft className="h-5 w-5" />
                        </Button>
                        <div>
                            <h1 className="flex items-center gap-3">
                                <AssetNameField asset={asset} {...fieldProps} className="text-3xl font-bold text-white tracking-tight" />
                                <PinButton kind="asset" id={asset.id} label={asset.name || asset.identifier || 'Asset'} engagementId={asset.engagement_id} engagementName={engagement?.name} />
                            </h1>
                            <div className="flex items-center gap-2 mt-1">
                                <AssetTypeField asset={asset} {...fieldProps} />
                                <AssetIdentifierField asset={asset} {...fieldProps} />
                                {engagement && (
                                    <Link href={`/engagements/${engagement.id}?tab=${returnTab}`} className="text-sm text-primary hover:underline flex items-center gap-1 ml-2">
                                        <Target className="h-3 w-3" /> {engagement.name}
                                    </Link>
                                )}
                            </div>
                        </div>
                    </div>
                    <div className="flex items-center gap-4 relative z-30">
                        {d.activeUsers.length > 0 && <PresenceIndicator users={d.activeUsers} />}
                        <VersionHistoryPanel entityType="asset" entityId={id} currentData={asset} />
                        <div className="h-8 w-px bg-slate-800" />
                        <div className="flex gap-2">
                            {canEdit && (
                                <Button
                                    onClick={() => {
                                        const query = returnEngagementId ? `?engagementId=${returnEngagementId}&tab=${returnTab}` : '';
                                        router.push(`/assets/${id}/edit${query}`);
                                    }}
                                    variant="outline"
                                    className="border-slate-700 text-slate-300"
                                >
                                    <Pencil className="h-4 w-4 mr-2" /> Edit
                                </Button>
                            )}
                            {canDelete && (
                                <Button
                                    onClick={d.handleDelete}
                                    variant="outline"
                                    disabled={d.isDeleting}
                                    className="border-red-500/20 text-red-400 hover:bg-red-500/10"
                                >
                                    {d.isDeleting ? <Spinner className="mr-2" /> : <Trash2 className="h-4 w-4 mr-2" />}
                                    Delete
                                </Button>
                            )}
                        </div>
                    </div>
                </div>

                {/* Main Grid: 4-col like findings */}
                <div className="grid gap-6 lg:grid-cols-4">
                    {/* Main Content - 3 cols */}
                    <div className="lg:col-span-3 space-y-6">
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs overflow-hidden">
                            <div className="h-1.5 w-full" style={{ backgroundColor: typeColor(asset.asset_type) || TYPE_FALLBACK_HEX }} />
                            <CardContent className="p-0">
                                <div className="p-8 space-y-10">
                                    <section>
                                        <div className="flex items-center gap-2 mb-4 text-white">
                                            <FileText className="h-5 w-5 text-primary" />
                                            <h3 className="text-xl font-bold tracking-tight">Description</h3>
                                        </div>
                                        <AssetMarkdownField asset={asset} {...fieldProps} field="description" />
                                    </section>

                                    {(asset.notes || canEdit) && (
                                        <>
                                            <Separator className="bg-slate-800/60" />
                                            <section>
                                                <div className="flex items-center gap-2 mb-4 text-white">
                                                    <StickyNote className="h-5 w-5 text-teal-400" />
                                                    <h3 className="text-xl font-bold tracking-tight">Internal Notes</h3>
                                                </div>
                                                <AssetMarkdownField asset={asset} {...fieldProps} field="notes"
                                                    previewWrapperClassName="bg-slate-950/30 p-4 rounded-lg border border-slate-800/50" />
                                            </section>
                                        </>
                                    )}
                                    <CustomFieldsDisplay entity="asset" value={asset.custom_fields} className="pt-2" />
                                </div>
                            </CardContent>
                        </Card>

                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="flex flex-row items-center justify-between pb-3">
                                <div className="flex items-center gap-2">
                                    <Network className="h-5 w-5 text-cyan-400" />
                                    <CardTitle className="text-white text-lg tracking-tight">Ports</CardTitle>
                                    {portCount > 0 && (
                                        <Badge variant="secondary" className="bg-cyan-500/10 text-cyan-400 border-cyan-500/20 text-[10px] px-1.5">
                                            {portCount}
                                        </Badge>
                                    )}
                                </div>
                                {canEdit && (
                                    <Button
                                        size="sm"
                                        variant="outline"
                                        className="border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800 text-xs h-8"
                                        onClick={d.toggleAddPort}
                                    >
                                        {d.addPortOpen ? <X className="h-3.5 w-3.5 mr-1.5" /> : <Plus className="h-3.5 w-3.5 mr-1.5" />}
                                        {d.addPortOpen ? 'Cancel' : 'Add Port'}
                                    </Button>
                                )}
                            </CardHeader>
                            <CardContent className="pt-0">
                                {d.addPortOpen && <AssetAddPortForm onAdd={d.addPort} isPending={d.isAddingPort} />}
                                <AssetPortList asset={asset} canEdit={canEdit} onRemove={d.removePort} />
                            </CardContent>
                        </Card>

                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader className="pb-3">
                                <div className="flex items-center gap-2">
                                    <History className="h-5 w-5 text-primary" />
                                    <CardTitle className="text-white text-lg tracking-tight">Seen Before</CardTitle>
                                </div>
                                <p className="text-xs text-muted-foreground">Other engagements with this host or domain</p>
                            </CardHeader>
                            <CardContent className="pt-0">
                                <AssetSeenBefore asset={asset} />
                            </CardContent>
                        </Card>

                        {(d.cmdbLoading || d.cmdbItems.length > 0) && (
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader className="pb-3">
                                    <div className="flex items-center gap-2">
                                        <Globe className="h-5 w-5 text-orange-400" />
                                        <CardTitle className="text-white text-lg tracking-tight">ServiceNow CMDB</CardTitle>
                                        {d.cmdbItems.length > 0 && (
                                            <Badge variant="secondary" className="bg-orange-500/10 text-orange-400 border-orange-500/20 text-[10px] px-1.5">
                                                {d.cmdbItems.length}
                                            </Badge>
                                        )}
                                    </div>
                                </CardHeader>
                                <CardContent className="pt-0">
                                    <AssetServiceNowItems items={d.cmdbItems} loading={d.cmdbLoading} />
                                </CardContent>
                            </Card>
                        )}
                    </div>

                    {/* Sidebar - 1 col */}
                    <div className="space-y-6">
                        <Card className="border-slate-800 bg-slate-900/50 overflow-hidden relative h-full flex flex-col">
                            <div className="absolute top-0 right-0 p-4 opacity-5">
                                <Server className="h-24 w-24" />
                            </div>
                            <CardHeader className="pb-4">
                                <CardTitle className="text-[10px] font-black text-slate-500 uppercase tracking-[0.2em]">Asset Status</CardTitle>
                            </CardHeader>
                            <CardContent className="space-y-3 flex-1 flex flex-col">
                                <AssetStatusToggles asset={asset} canEdit={canEdit} onToggle={d.toggleStatus} />

                                <div className="flex items-center justify-between mb-3">
                                    <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Linked Resources</h4>
                                    {canEdit && <AssetLinkButton onClick={d.openLinkDialog} />}
                                </div>
                                <AssetLinkedResources
                                    asset={asset}
                                    engagementId={asset.engagement_id}
                                    findings={d.assetFindings}
                                    notes={d.linkedNotes}
                                    returnTab={returnTab}
                                />

                                {/* Metadata — pinned to bottom */}
                                <div className="mt-auto pt-4 space-y-4 border-t border-slate-800/40">
                                    <AssetMetadata asset={asset} users={engagement?.assigned_users} />
                                </div>
                            </CardContent>
                        </Card>
                    </div>
                </div>

                {/* Discussions - Full Width */}
                <AssetDiscussion asset={asset} users={engagement?.assigned_users} />
            </div>
            {d.dialogs}
        </DashboardLayout>
    );
}
