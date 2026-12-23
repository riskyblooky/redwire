/**
 * findings/[id]/page.tsx — Finding Detail Page
 *
 * Layout only: main column cards (executive summary, technical analysis,
 * mitigations, references, custom fields, evidence, attack graph), a right
 * sidebar (risk score, status control, peer review, affected targets with
 * remediation checkboxes, classification marking, ATT&CK techniques, attack
 * chain, linked resources, metadata) and full-width discussions.
 *
 * Data, permissions, mutations, handlers and the confirm / link / remediation
 * dialogs come from useFindingDetail; section content is shared with the
 * detail sheet via components/findings/finding-detail-sections.tsx.
 */
'use client';

import { RecordUnavailable } from '@/components/ui/record-unavailable';
import { FindingStatusSelect } from '@/components/findings/finding-status-select';
import { useParams } from '@/lib/hooks/use-params';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useGoBack } from '@/lib/nav-history';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PinButton } from '@/components/layout/pin-button';
import { useRecordVisit } from '@/lib/hooks/use-recents';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { ArrowLeft, Pencil, Trash2, Bug, ShieldAlert, Target, Terminal, FileText, Shield, Layers, Share2, ChevronDown, ChevronRight, History } from 'lucide-react';
import { FindingPeerReview } from '@/components/findings/finding-peer-review';
import { useFindingDetail } from '@/components/findings/use-finding-detail';
import {
    FindingTitleField, FindingSeverityField, FindingCategoryField, FindingTagsField,
    FindingMarkdownField, FindingScorePanel, FindingRemediationCount, FindingAffectedTargets,
    FindingTechniques, FindingClassification, FindingLinkButton, FindingLinkedResources,
    FindingEvidenceList, FindingEvidenceCount, FindingMetadata, FindingDiscussions,
} from '@/components/findings/finding-detail-sections';
import Link from 'next/link';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { cn } from '@/lib/utils';
import { SEVERITY_SOLID } from '@/lib/severity';
import { ReportNumberBadge } from '@/components/findings/report-number-badge';
import { useRightPaneCollapsed, RightPaneCollapseButton, RightPaneExpandTab } from '@/components/ui/right-pane-collapse';
import { AnchoredCommentsProvider } from '@/components/discussions/anchored-comments-context';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import { TemplateDriftBanner } from '@/components/templates/template-drift-banner';
import { TemplateNotesPanel } from '@/components/templates/template-notes-panel';
import { CustomFieldsDisplay } from '@/components/custom-fields/custom-fields-display';
import { ChainLinksSection } from '@/components/engagements/chain-links-section';
import { AttackGraph } from '@/components/engagements/attack-graph';
import { DetailPageSkeleton } from '@/components/ui/skeletons';
import { SeenBeforePanel, SeenBeforeCount } from '@/components/findings/seen-before-panel';

export default function FindingDetailPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = useParams(params);
    const router = useRouter();
    const searchParams = useSearchParams();
    const returnEngagementId = searchParams?.get('engagementId');
    const returnTab = searchParams?.get('tab') || 'findings';
    // Back: the page you came from, else this record's engagement tab
    // (the list root only before the record has loaded).
    const engagementIdRef = useRef<string | null>(null);
    const backFallback = useCallback(() => {
        const eng = returnEngagementId || engagementIdRef.current;
        return eng ? `/engagements/${eng}?tab=${returnTab}` : '/findings';
    }, [returnEngagementId, returnTab]);
    const goBack = useGoBack(`/findings/${id}`, backFallback);

    const d = useFindingDetail(id, { onDeleted: goBack });
    const { finding, isLoading, error, engagement, statuses, canEdit, canDelete, saveField } = d;
    useEffect(() => { engagementIdRef.current = finding?.engagement_id ?? null; }, [finding?.engagement_id]);
    useRecordVisit('finding', finding?.id, finding?.title, { engagementId: finding?.engagement_id, engagementName: engagement?.name });
    const fieldProps = { canEdit, saveField };

    const [isEvidenceCollapsed, setIsEvidenceCollapsed] = useState(true);
    const [isAttackGraphCollapsed, setIsAttackGraphCollapsed] = useState(true);
    const [isHistoryCollapsed, setIsHistoryCollapsed] = useState(false);
    // Per-section collapse (main content sections). Default expanded.
    const [collapsedSec, setCollapsedSec] = useState<Record<string, boolean>>({});
    const toggleSec = (k: string) => setCollapsedSec(s => ({ ...s, [k]: !s[k] }));
    const [rightCollapsed, setRightCollapsed] = useRightPaneCollapsed('redwire_right_pane_finding');

    if (isLoading) {
        return (
            <DashboardLayout>
                <DetailPageSkeleton rightCollapsed={rightCollapsed} label="Loading the finding" />
            </DashboardLayout>
        );
    }

    if (error || !finding) {
        return <RecordUnavailable error={error} noun="Finding" backPath="/findings" />;
    }

    return (
        <DashboardLayout>
            <AnchoredCommentsProvider>
            <div className="p-6 space-y-6">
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
                                <FindingTitleField finding={finding} {...fieldProps} className="text-3xl font-bold text-white tracking-tight" />
                                <PinButton kind="finding" id={finding.id} label={finding.title} engagementId={finding.engagement_id} engagementName={engagement?.name} />
                            </h1>
                            <div className="flex items-center gap-2 mt-1">
                                <ReportNumberBadge finding={finding} />
                                <FindingSeverityField finding={finding} {...fieldProps} />
                                <Badge variant="outline" className="px-2 py-0.5" style={statuses.badgeStyle(finding.status)}>{statuses.label(finding.status)}</Badge>
                                <FindingCategoryField finding={finding} {...fieldProps} />
                                <FindingTagsField finding={finding} {...fieldProps} />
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
                        <VersionHistoryPanel entityType="finding" entityId={id} currentData={finding} />
                        <div className="h-8 w-px bg-slate-800" />
                        <div className="flex gap-2">
                            {canEdit && (
                                <Button
                                    onClick={() => {
                                        const query = returnEngagementId ? `?engagementId=${returnEngagementId}&tab=${returnTab}` : '';
                                        router.push(`/findings/${id}/edit${query}`);
                                    }}
                                    variant="outline"
                                    className="border-slate-700 text-slate-300"
                                >
                                    <Pencil className="h-4 w-4 mr-2" /> Edit
                                </Button>
                            )}
                            {canDelete && (
                                <Button onClick={d.handleDelete} variant="outline" className="border-red-500/20 text-red-400 hover:bg-red-500/10">
                                    <Trash2 className="h-4 w-4 mr-2" /> Delete
                                </Button>
                            )}
                        </div>
                    </div>
                </div>

                <TemplateDriftBanner kind="finding" recordId={id} templateId={finding.source_template_id} />
                <TemplateNotesPanel kind="finding" recordId={id} templateId={finding.source_template_id} />

                <div className={cn("grid gap-6", rightCollapsed ? "lg:grid-cols-[1fr_auto]" : "lg:grid-cols-4")}>
                    <div className={cn("space-y-6", !rightCollapsed && "lg:col-span-3")}>
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs overflow-hidden">
                            <div className={cn("h-1.5 w-full", SEVERITY_SOLID[finding.severity] ?? SEVERITY_SOLID.INFO)} />
                            <CardContent className="p-0">
                                <div className="p-5 space-y-4">
                                    {/* Description Section */}
                                    <section>
                                        <button type="button" onClick={() => toggleSec('summary')} className="flex items-center gap-2 mb-2 text-white w-full text-left">
                                            {collapsedSec['summary'] ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                            <FileText className="h-5 w-5 text-red-400" />
                                            <h3 className="text-xl font-bold tracking-tight">Executive Summary</h3>
                                        </button>
                                        {!collapsedSec['summary'] && (
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="description"
                                                previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950 p-4 rounded-xl border border-slate-800 shadow-inner overflow-hidden"
                                                emptyText="Double-click to add an executive summary…" />
                                        )}
                                    </section>

                                    <Separator className="bg-slate-800/60" />

                                    {/* Tech Details Section */}
                                    <section className="space-y-8">
                                        <button type="button" onClick={() => toggleSec('tech')} className="flex items-center gap-2 mb-2 text-white w-full text-left">
                                            {collapsedSec['tech'] ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                            <Terminal className="h-5 w-5 text-blue-400" />
                                            <h3 className="text-xl font-bold tracking-tight">Technical Analysis</h3>
                                        </button>

                                        {!collapsedSec['tech'] && (
                                        <div className="space-y-6">
                                            {(finding.impact || canEdit) && (
                                                <div className="space-y-2">
                                                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-widest flex items-center gap-2">
                                                        <ShieldAlert className="h-3 w-3" /> Potential Impact
                                                    </h4>
                                                    <FindingMarkdownField finding={finding} {...fieldProps} field="impact"
                                                        previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950/30 p-4 rounded-lg border border-slate-800/50" />
                                                </div>
                                            )}

                                            {(finding.steps_to_reproduce || canEdit) && (
                                                <div className="space-y-2">
                                                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-widest">Steps to Reproduce</h4>
                                                    <FindingMarkdownField finding={finding} {...fieldProps} field="steps_to_reproduce"
                                                        previewWrapperClassName="bg-slate-950 p-2 rounded-xl border border-slate-800 shadow-inner overflow-hidden" />
                                                </div>
                                            )}

                                            {(finding.technical_details || canEdit) && (
                                                <div className="space-y-2">
                                                    <h4 className="text-xs font-bold text-slate-500 uppercase tracking-widest">Technical Details</h4>
                                                    <FindingMarkdownField finding={finding} {...fieldProps} field="technical_details"
                                                        previewWrapperClassName="bg-slate-950 p-2 rounded-xl border border-slate-800 shadow-inner overflow-hidden" />
                                                </div>
                                            )}
                                        </div>
                                        )}
                                    </section>

                                    <Separator className="bg-slate-800/60" />

                                    {/* Remediation Section */}
                                    <section>
                                        <button type="button" onClick={() => toggleSec('remediation')} className="flex items-center gap-2 mb-2 text-white w-full text-left">
                                            {collapsedSec['remediation'] ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                            <Shield className="h-5 w-5 text-green-400" />
                                            <h3 className="text-xl font-bold tracking-tight">Mitigation & Remediation</h3>
                                        </button>
                                        {!collapsedSec['remediation'] && (
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="mitigations"
                                                previewWrapperClassName="bg-green-500/5 border border-green-500/20 p-2 rounded-xl shadow-[0_0_20px_rgba(34,197,94,0.03)] overflow-hidden" />
                                        )}
                                        {!collapsedSec['remediation'] && (finding.fix_verification || canEdit) && (
                                            <div className="mt-4">
                                                <h4 className="text-xs font-bold text-slate-500 uppercase tracking-widest mb-2">How to confirm the fix</h4>
                                                <FindingMarkdownField finding={finding} {...fieldProps} field="fix_verification"
                                                    previewWrapperClassName="bg-slate-950/40 p-2 rounded-lg border border-slate-800/40 overflow-hidden" />
                                            </div>
                                        )}
                                    </section>

                                    {(finding.references || canEdit) && (
                                        <>
                                            <Separator className="bg-slate-800/60" />
                                            <section>
                                                <button type="button" onClick={() => toggleSec('refs')} className="flex items-center gap-2 mb-3 w-full text-left">
                                                    {collapsedSec['refs'] ? <ChevronRight className="h-3.5 w-3.5 text-slate-400" /> : <ChevronDown className="h-3.5 w-3.5 text-slate-400" />}
                                                    <h3 className="text-xs font-bold text-slate-500 uppercase tracking-widest">External References</h3>
                                                </button>
                                                {!collapsedSec['refs'] && (
                                                    <FindingMarkdownField finding={finding} {...fieldProps} field="references"
                                                        previewWrapperClassName="bg-slate-950/40 p-2 rounded-lg border border-slate-800/40 overflow-hidden" />
                                                )}
                                            </section>
                                        </>
                                    )}
                                    <CustomFieldsDisplay
                                        entity="finding"
                                        value={finding.custom_fields}
                                        className="pt-2"
                                        collapsible
                                        defaultCollapsed
                                    />
                                </div>
                            </CardContent>
                        </Card>

                        {/* Seen before: the same finding in the client's earlier engagements */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader
                                className="pb-3 border-b border-slate-800/60 cursor-pointer select-none hover:bg-slate-800/30 transition-colors"
                                onClick={() => setIsHistoryCollapsed(!isHistoryCollapsed)}
                            >
                                <div className="flex items-center justify-between">
                                    <CardTitle className="text-white text-lg flex items-center gap-2">
                                        {isHistoryCollapsed ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                        <History className="h-4 w-4 text-primary" />
                                        Seen before
                                    </CardTitle>
                                    <SeenBeforeCount findingId={finding.id} />
                                </div>
                            </CardHeader>
                            {!isHistoryCollapsed && (
                                <CardContent className="pt-4">
                                    <SeenBeforePanel findingId={finding.id} />
                                </CardContent>
                            )}
                        </Card>

                        {/* Evidence */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader
                                className="pb-3 border-b border-slate-800/60 cursor-pointer select-none hover:bg-slate-800/30 transition-colors"
                                onClick={() => setIsEvidenceCollapsed(!isEvidenceCollapsed)}
                            >
                                <div className="flex items-center justify-between">
                                    <CardTitle className="text-white text-lg flex items-center gap-2">
                                        {isEvidenceCollapsed ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                        <Layers className="h-4 w-4 text-primary" />
                                        Evidence
                                    </CardTitle>
                                    <FindingEvidenceCount finding={finding} />
                                </div>
                            </CardHeader>
                            {!isEvidenceCollapsed && (
                                <CardContent className="pt-4">
                                    <FindingEvidenceList finding={finding} canEdit={canEdit} className="space-y-4" />
                                </CardContent>
                            )}
                        </Card>

                        {/* Attack Graph — this finding's chain (same graph the reports use).
                            Page-only on purpose: too large for the detail sheet. */}
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader
                                className="pb-3 border-b border-slate-800/60 cursor-pointer select-none hover:bg-slate-800/30 transition-colors"
                                onClick={() => setIsAttackGraphCollapsed(!isAttackGraphCollapsed)}
                            >
                                <CardTitle className="text-white text-lg flex items-center gap-2">
                                    {isAttackGraphCollapsed ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                    <Share2 className="h-4 w-4 text-primary" />
                                    Attack Graph
                                </CardTitle>
                            </CardHeader>
                            {!isAttackGraphCollapsed && (
                                <CardContent className="pt-4">
                                    <AttackGraph
                                        engagementId={finding.engagement_id}
                                        focusEntity={{ type: 'finding', id: finding.id }}
                                        canEdit={canEdit}
                                        heightClass="h-[460px]"
                                    />
                                </CardContent>
                            )}
                        </Card>
                    </div>

                    {/* Right Sidebar */}
                    {rightCollapsed ? (
                        <RightPaneExpandTab onClick={() => setRightCollapsed(false)} label="Details" />
                    ) : (
                    <div className="flex flex-col">
                        <Card className="border-slate-800 bg-slate-900/50 overflow-hidden relative flex-1 flex flex-col">
                            <div className="absolute top-0 right-0 p-4 opacity-5">
                                <Bug className="h-24 w-24" />
                            </div>
                            <CardHeader className="pb-4">
                                <div className="flex items-center justify-between gap-2">
                                    <CardTitle className="text-[10px] font-black text-slate-500 uppercase tracking-[0.2em]">Risk Assessment</CardTitle>
                                    <RightPaneCollapseButton onClick={() => setRightCollapsed(true)} className="relative z-10" />
                                </div>
                            </CardHeader>
                            <CardContent className="space-y-8">
                                <FindingScorePanel finding={finding} {...fieldProps} scoreModelLabel={d.scoreModelLabel} />

                                <div className="space-y-6">
                                    <div className="space-y-3">
                                        <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Status Control</h4>
                                        <FindingStatusSelect value={finding.status} onChange={d.handleStatusChange} disabled={!canEdit} />
                                    </div>

                                    <FindingPeerReview findingId={id} />

                                    <div>
                                        <div className="flex items-center justify-between mb-3">
                                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Affected Targets</h4>
                                            <FindingRemediationCount finding={finding} />
                                        </div>
                                        <FindingAffectedTargets finding={finding} canEdit={canEdit} onToggle={d.toggleAssetRemediation} linkQuery={`?engagementId=${finding.engagement_id}&tab=${returnTab}`} />
                                    </div>

                                    {/* Classification (portion marking) */}
                                    {canEdit && (
                                        <FindingClassification
                                            finding={finding}
                                            onChange={d.saveClassification}
                                            className="mb-4"
                                            heading={<h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest mb-3">Classification Marking</h4>}
                                        />
                                    )}

                                    {/* ATT&CK Techniques */}
                                    {(canEdit || (finding.attack_technique_ids?.length ?? 0) > 0) && (
                                        <div className="mb-4">
                                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest mb-3">
                                                ATT&amp;CK Techniques
                                                {(finding.attack_technique_ids?.length ?? 0) > 0 && (
                                                    <span className="text-slate-600 ml-1">({finding.attack_technique_ids?.length})</span>
                                                )}
                                            </h4>
                                            <FindingTechniques finding={finding} canEdit={canEdit} onChange={d.saveTechniques} />
                                        </div>
                                    )}

                                    {/* Attack Chain */}
                                    <div className="mb-4">
                                        <ChainLinksSection
                                            engagementId={finding.engagement_id}
                                            entityType="finding"
                                            entityId={finding.id}
                                            entityName={finding.title}
                                            canEdit={canEdit}
                                        />
                                    </div>
                                    <Separator className="bg-slate-800/60 mb-4" />

                                    {/* Linked Resources header with + Link button */}
                                    <div>
                                        <div className="flex items-center justify-between mb-3">
                                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Linked Resources</h4>
                                            {canEdit && <FindingLinkButton onClick={d.openLinkDialog} />}
                                        </div>
                                        <FindingLinkedResources
                                            finding={finding}
                                            engagementId={finding.engagement_id}
                                            intelItems={d.intelItems}
                                            infraItems={d.infraItems}
                                            notes={d.linkedNotes}
                                            linkQuery={`?engagementId=${finding.engagement_id}&tab=${returnTab}`}
                                        />
                                    </div>
                                </div>
                            </CardContent>
                            <div className="mt-auto border-t border-slate-800/40 px-6 py-4 space-y-3">
                                <FindingMetadata finding={finding} users={engagement?.assigned_users} />
                            </div>
                        </Card>
                    </div>
                    )}
                </div>

                {/* Peer-review comments + remediation threads - Full Width */}
                <FindingDiscussions finding={finding} users={engagement?.assigned_users} />
            </div>
            {d.dialogs}
            </AnchoredCommentsProvider>
        </DashboardLayout>
    );
}
