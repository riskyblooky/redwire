'use client';

/**
 * Finding detail side sheet (engagement Findings tab): a single column of
 * collapsible sections. Data, handlers and dialogs come from
 * useFindingDetail; the sections' content is shared with the full page
 * (components/findings/finding-detail-sections.tsx). Only the layout and the
 * sheet's navigation (close on navigate) live here.
 */

import { useRouter } from 'next/navigation';
import { PinButton } from '@/components/layout/pin-button';
import { SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { ReportNumberBadge } from '@/components/findings/report-number-badge';
import { DetailSheetShell, LinkedNoteRows } from '@/components/engagements/detail-sheet-parts';
import { VisuallyHidden } from '@radix-ui/react-visually-hidden';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { Pencil, Trash2, FileText, Bug, User, Layers, ExternalLink, AlertTriangle, ShieldAlert, ShieldCheck, Target, Link2, Shield } from 'lucide-react';
import { FindingStatusSelect } from '@/components/findings/finding-status-select';
import { FindingPeerReview } from '@/components/findings/finding-peer-review';
import { ScoreModelPolicyBadge } from '@/components/findings/score-model-policy-badge';
import { useFindingDetail } from '@/components/findings/use-finding-detail';
import {
    FindingTitleField, FindingSeverityField, FindingCategoryField, FindingTagsField,
    FindingMarkdownField, FindingScorePanel, FindingRemediationCount, FindingAffectedTargets,
    FindingTechniques, FindingClassification, FindingLinkButton, FindingLinkedResources,
    FindingEvidenceList, FindingEvidenceCount, FindingMetadata, FindingDiscussions,
} from '@/components/findings/finding-detail-sections';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { CustomFieldsDisplay } from '@/components/custom-fields/custom-fields-display';
import { ChainLinksSection } from '@/components/engagements/chain-links-section';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import Link from 'next/link';
import { SEVERITY_SOLID as severityAccent } from '@/lib/severity';

interface FindingDetailSheetProps {
    findingId: string | null;
    engagementId: string;
    open: boolean;
    onOpenChange: (open: boolean) => void;
    nonModal?: boolean;
}

export function FindingDetailSheet({ findingId, engagementId, open, onOpenChange, nonModal }: FindingDetailSheetProps) {
    const router = useRouter();
    const close = () => onOpenChange(false);
    const d = useFindingDetail(findingId || '', { engagementId, onDeleted: close });
    const { canEdit, saveField } = d;
    const fieldProps = { canEdit, saveField };
    const returnQuery = `?engagementId=${engagementId}&tab=findings`;

    return (
        <>
            <DetailSheetShell
                open={open}
                onOpenChange={onOpenChange}
                nonModal={nonModal}
                record={d.finding}
                isLoading={d.isLoading}
                error={d.error}
                loadingTitle="Loading finding details"
                accent={(finding) => severityAccent[finding.severity]}
            >
                {(finding) => (
                    <>
                            {/* Header */}
                            <SheetHeader className="p-5 pb-0">
                                <div className="flex items-start gap-3 pr-8">
                                    <div className="min-w-0 flex-1">
                                        <VisuallyHidden><SheetTitle>{finding.title}</SheetTitle></VisuallyHidden>
                                        <FindingTitleField finding={finding} {...fieldProps} className="text-xl font-bold text-white tracking-tight leading-tight" />
                                        <div className="mt-1.5 flex flex-wrap items-center gap-2">
                                            <ReportNumberBadge finding={finding} />
                                            <FindingSeverityField finding={finding} {...fieldProps} compact />
                                            <FindingStatusSelect value={finding.status} onChange={d.handleStatusChange} disabled={!canEdit} size="sm" />
                                            <FindingCategoryField finding={finding} {...fieldProps} />
                                            {finding.cvss_score != null && (
                                                <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-400">
                                                    {finding.score_outcome ? `${d.scoreModelLabel}: ${finding.score_outcome}` : `${d.scoreModelLabel} ${finding.cvss_score}`}
                                                </Badge>
                                            )}
                                            <ScoreModelPolicyBadge finding={finding} />
                                            {d.engagement && (
                                                <Link
                                                    href={`/engagements/${d.engagement.id}?tab=findings`}
                                                    onClick={close}
                                                    className="text-xs text-primary hover:underline flex items-center gap-1"
                                                >
                                                    <Target className="h-3 w-3" /> {d.engagement.name}
                                                </Link>
                                            )}
                                        </div>
                                        <div className="mt-2">
                                            <FindingTagsField finding={finding} {...fieldProps} />
                                        </div>
                                    </div>
                                </div>

                                {/* Action bar */}
                                <div className="flex items-center gap-2 mt-3 pt-3 border-t border-slate-800/60">
                                    <PinButton kind="finding" id={finding.id} label={finding.title} engagementId={finding.engagement_id} engagementName={d.engagement?.name} />
                                    <Button
                                        size="sm" variant="outline"
                                        className="border-slate-700 text-slate-300 text-xs h-8"
                                        onClick={() => { close(); router.push(`/findings/${finding.id}${returnQuery}`); }}
                                    >
                                        <ExternalLink className="h-3.5 w-3.5 mr-1.5" /> Full Page
                                    </Button>
                                    {canEdit && (
                                        <Button
                                            size="sm" variant="outline"
                                            className="border-slate-700 text-slate-300 text-xs h-8"
                                            onClick={() => { close(); router.push(`/findings/${finding.id}/edit${returnQuery}`); }}
                                        >
                                            <Pencil className="h-3.5 w-3.5 mr-1.5" /> Edit
                                        </Button>
                                    )}
                                    <div className="ml-auto flex items-center gap-2">
                                        {d.activeUsers.length > 0 && <PresenceIndicator users={d.activeUsers} />}
                                        <VersionHistoryPanel entityType="finding" entityId={finding.id} currentData={finding} />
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

                                {(finding.description || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Description" icon={FileText} iconColor="text-primary">
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="description"
                                                previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950/30 p-3 rounded-lg border border-slate-800/50" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(finding.impact || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Impact" icon={AlertTriangle} iconColor="text-orange-400">
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="impact"
                                                previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950/30 p-3 rounded-lg border border-slate-800/50" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(finding.steps_to_reproduce || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Steps to Reproduce" icon={FileText} iconColor="text-blue-400">
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="steps_to_reproduce"
                                                previewWrapperClassName="bg-slate-950 p-2 rounded-lg border border-slate-800 shadow-inner overflow-hidden" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(finding.technical_details || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Technical Details" icon={Bug} iconColor="text-red-400">
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="technical_details"
                                                previewWrapperClassName="bg-slate-900/40 p-3 rounded-lg border border-slate-800/60 overflow-hidden" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(finding.mitigations || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Remediation" icon={ShieldAlert} iconColor="text-emerald-400">
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="mitigations"
                                                previewWrapperClassName="bg-green-500/5 border border-green-500/20 p-2 rounded-lg overflow-hidden" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(finding.fix_verification || canEdit) && (
                                    <>
                                        <CollapsibleSection title="How to confirm the fix" icon={ShieldCheck} iconColor="text-emerald-400">
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="fix_verification"
                                                previewWrapperClassName="bg-slate-950/40 p-2 rounded-lg border border-slate-800/40 overflow-hidden" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(finding.references || canEdit) && (
                                    <>
                                        <CollapsibleSection title="External References" icon={ExternalLink} iconColor="text-slate-400">
                                            <FindingMarkdownField finding={finding} {...fieldProps} field="references"
                                                previewWrapperClassName="bg-slate-950/40 p-2 rounded-lg border border-slate-800/40 overflow-hidden" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                <CollapsibleSection title="Risk Assessment" icon={AlertTriangle} iconColor="text-amber-400">
                                    <FindingScorePanel finding={finding} {...fieldProps} scoreModelLabel={d.scoreModelLabel} compact />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                <FindingPeerReview findingId={finding.id} />
                                <Separator className="bg-slate-800/60" />

                                <CollapsibleSection
                                    title="Affected Targets"
                                    icon={Target}
                                    iconColor="text-cyan-400"
                                    right={<FindingRemediationCount finding={finding} />}
                                >
                                    <FindingAffectedTargets finding={finding} canEdit={canEdit} onToggle={d.toggleAssetRemediation} linkQuery={returnQuery} onNavigate={close} />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                {/* Classification (portion marking) */}
                                {canEdit && (
                                    <>
                                        <CollapsibleSection title="Classification Marking" icon={Shield} iconColor="text-slate-400">
                                            <FindingClassification finding={finding} onChange={d.saveClassification} />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(canEdit || (finding.attack_technique_ids?.length ?? 0) > 0) && (
                                    <>
                                        <CollapsibleSection
                                            title="ATT&CK Techniques"
                                            icon={Shield}
                                            iconColor="text-purple-400"
                                            right={(finding.attack_technique_ids?.length ?? 0) > 0 ? (
                                                <span className="text-[10px] font-bold tabular-nums text-slate-500">{finding.attack_technique_ids?.length}</span>
                                            ) : undefined}
                                        >
                                            <FindingTechniques finding={finding} canEdit={canEdit} onChange={d.saveTechniques} />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                <CollapsibleSection
                                    title="Linked Resources"
                                    icon={Link2}
                                    iconColor="text-indigo-400"
                                    right={canEdit ? <FindingLinkButton onClick={d.openLinkDialog} /> : undefined}
                                >
                                    <FindingLinkedResources
                                        finding={finding}
                                        engagementId={engagementId}
                                        intelItems={d.intelItems}
                                        infraItems={d.infraItems}
                                        showAssets
                                        linkQuery={returnQuery}
                                        onNavigate={close}
                                    />
                                </CollapsibleSection>

                                <Separator className="bg-slate-800/60" />

                                <CustomFieldsDisplay entity="finding" value={finding.custom_fields} />

                                {/* Attack Chain */}
                                <ChainLinksSection
                                    engagementId={engagementId}
                                    entityType="finding"
                                    entityId={finding.id}
                                    entityName={finding.title}
                                    canEdit={canEdit}
                                />
                                <Separator className="bg-slate-800/60" />

                                {d.linkedNotes.length > 0 && (
                                    <>
                                        <LinkedNoteRows notes={d.linkedNotes} engagementId={engagementId} onNavigate={close} />
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {/* The page's Attack Graph card is intentionally page-only: too large for the sheet. */}

                                {/* Evidence — collapsed by default (matches full page) */}
                                <CollapsibleSection
                                    title="Evidence"
                                    icon={Layers}
                                    iconColor="text-primary"
                                    defaultOpen={false}
                                    right={<FindingEvidenceCount finding={finding} />}
                                >
                                    <FindingEvidenceList finding={finding} canEdit={canEdit} compact className="space-y-3" />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                <CollapsibleSection title="Metadata" icon={User} iconColor="text-slate-400" contentClassName="space-y-3">
                                    <FindingMetadata finding={finding} users={d.engagement?.assigned_users} />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                <FindingDiscussions finding={finding} users={d.engagement?.assigned_users} />
                            </div>
                    </>
                )}
            </DetailSheetShell>

            {d.dialogs}
        </>
    );
}
