'use client';

/**
 * Test case detail side sheet (engagement Test Cases tab): a single column of
 * collapsible sections. Data, handlers and dialogs come from
 * useTestCaseDetail; the sections' content is shared with the full page
 * (components/testcases/testcase-detail-sections.tsx). Only the layout and
 * the sheet's navigation (close on navigate) live here.
 */

import { useRouter } from 'next/navigation';
import { PinButton } from '@/components/layout/pin-button';
import { SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { DetailSheetShell, LinkedNoteRows } from '@/components/engagements/detail-sheet-parts';
import { Button } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';
import { Pencil, Trash2, FileText, StickyNote, Bug, Clock, Terminal, ExternalLink, CheckCircle, Play, Layers, ClipboardCheck, Link2, Shield } from 'lucide-react';
import { CustomFieldsDisplay } from '@/components/custom-fields/custom-fields-display';
import { ChainLinksSection } from '@/components/engagements/chain-links-section';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import { useTypeColor } from '@/lib/hooks/use-configurable-types';
import { useTestCaseDetail } from '@/components/testcases/use-testcase-detail';
import {
    TestCaseTitleField, TestCaseCategoryField, TestCaseTagsField, TestCaseDetectionField,
    TestCaseExecutionBadge, TestCaseRunbookSource, TestCaseVerdictBadge, TestCaseMarkdownField, TestCaseExecutionResult,
    TestCaseTechniques, TestCaseClassification, TestCaseLinkButton, TestCaseLinkedResources,
    TestCaseEvidenceList, TestCaseEvidenceCount, TestCaseMetadata, TestCaseDiscussion,
} from '@/components/testcases/testcase-detail-sections';
import { cn } from '@/lib/utils';
import Link from 'next/link';
import { track } from '@/lib/usage-features';

interface TestCaseDetailSheetProps {
    testcaseId: string | null;
    engagementId: string;
    open: boolean;
    onOpenChange: (open: boolean) => void;
    nonModal?: boolean;
}

export function TestCaseDetailSheet({ testcaseId, engagementId, open, onOpenChange, nonModal }: TestCaseDetailSheetProps) {
    const router = useRouter();
    const close = () => onOpenChange(false);
    const d = useTestCaseDetail(testcaseId || '', { engagementId, open, onDeleted: close });
    const { canEdit, saveField } = d;
    const fieldProps = { canEdit, saveField };
    const typeColor = useTypeColor('testcase');
    const returnQuery = `?engagementId=${engagementId}&tab=testcases`;

    return (
        <>
            <DetailSheetShell
                open={open}
                onOpenChange={onOpenChange}
                nonModal={nonModal}
                record={d.testcase}
                isLoading={d.isLoading}
                error={d.error}
                loadingTitle="Loading test case details"
                accentColor={(tc) => typeColor(tc.category)}
            >
                {(testcase) => (
                    <>
                            {/* Header */}
                            <SheetHeader className="p-5 pb-0">
                                <div className="flex items-start gap-3 pr-8">
                                    <div className="min-w-0 flex-1">
                                        <SheetTitle className="text-xl font-bold text-white tracking-tight leading-tight">
                                            <TestCaseTitleField testcase={testcase} {...fieldProps} className="text-xl font-bold text-white tracking-tight" />
                                        </SheetTitle>
                                        <div className="mt-1.5 flex flex-wrap items-center gap-2">
                                            <TestCaseCategoryField testcase={testcase} {...fieldProps} />
                                            <TestCaseExecutionBadge testcase={testcase} compact />
                                            <TestCaseDetectionField testcase={testcase} canEdit={canEdit} onChange={d.saveDetection} />
                                            {d.engagement && (
                                                <Link href={`/engagements/${d.engagement.id}?tab=testcases`} className="text-xs text-primary hover:underline flex items-center gap-1" onClick={close}>
                                                    <ClipboardCheck className="h-3 w-3" /> {d.engagement.name}
                                                </Link>
                                            )}
                                            <TestCaseRunbookSource testcase={testcase} className="text-xs" onNavigate={close} />
                                        </div>
                                        <div className="mt-2">
                                            <TestCaseTagsField testcase={testcase} {...fieldProps} />
                                        </div>
                                    </div>
                                </div>

                                {/* Action bar */}
                                <div className="flex flex-wrap items-center gap-2 mt-3 pt-3 border-t border-slate-800/60">
                                    {d.activeUsers.length > 0 && <PresenceIndicator users={d.activeUsers} />}
                                    <VersionHistoryPanel entityType="testcase" entityId={testcase.id} currentData={testcase} />
                                    <PinButton kind="testcase" id={testcase.id} label={testcase.title} engagementId={testcase.engagement_id} engagementName={d.engagement?.name} />
                                    <Button
                                        size="sm" variant="outline"
                                        className="border-slate-700 text-slate-300 text-xs h-8"
                                        onClick={() => { close(); router.push(`/testcases/${testcase.id}${returnQuery}`); }}
                                    >
                                        <ExternalLink className="h-3.5 w-3.5 mr-1.5" /> Full Page
                                    </Button>
                                    {canEdit && (
                                        <Button
                                            size="sm" variant="outline"
                                            className="border-slate-700 text-slate-300 text-xs h-8"
                                            onClick={() => { close(); router.push(`/testcases/${testcase.id}/edit${returnQuery}`); }}
                                        >
                                            <Pencil className="h-3.5 w-3.5 mr-1.5" /> Edit
                                        </Button>
                                    )}
                                    {d.canCreateFinding && (
                                        <Button
                                            size="sm" variant="outline"
                                            className="border-primary/30 text-primary hover:bg-primary/10 text-xs h-8"
                                            onClick={() => { close(); router.push(`/findings/new?engagementId=${testcase.engagement_id}&testCaseId=${testcase.id}&tab=testcases`); }}
                                            {...track('finding.create')}
                                        >
                                            <Bug className="h-3.5 w-3.5 mr-1.5" /> Add Finding
                                        </Button>
                                    )}
                                    {d.canDelete && (
                                        <Button
                                            size="sm" variant="outline"
                                            className="border-red-500/20 text-red-400 hover:bg-red-500/10 text-xs h-8 ml-auto"
                                            onClick={d.handleDelete}
                                        >
                                            <Trash2 className="h-3.5 w-3.5 mr-1.5" /> Delete
                                        </Button>
                                    )}
                                </div>
                            </SheetHeader>

                            {/* Content */}
                            <div className="flex-1 p-5 space-y-5 overflow-y-auto">

                                {(testcase.description || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Description" icon={FileText} iconColor="text-primary">
                                            <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="description"
                                                previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950/30 p-3 rounded-lg border border-slate-800/50" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(testcase.steps || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Execution Steps" icon={Terminal} iconColor="text-blue-400">
                                            <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="steps"
                                                previewWrapperClassName="bg-slate-900/40 p-2 rounded-lg border border-slate-800/60 overflow-hidden" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(testcase.expected_result || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Expected Result" icon={CheckCircle} iconColor="text-green-400">
                                            <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="expected_result"
                                                previewWrapperClassName="bg-green-500/5 border border-green-500/20 p-2 rounded-lg overflow-hidden" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {/* Execution Result — record pass/fail/no-verdict + actual result */}
                                <CollapsibleSection
                                    title="Execution Result"
                                    icon={Play}
                                    iconColor="text-blue-400"
                                    right={<TestCaseVerdictBadge testcase={testcase} compact />}
                                    className={cn('rounded-lg border border-l-2 p-3',
                                        testcase.is_executed
                                            ? (testcase.is_successful === true ? 'bg-green-500/[0.04] border-l-green-500/60 border-slate-800'
                                                : testcase.is_successful === false ? 'bg-red-500/[0.04] border-l-red-500/60 border-slate-800'
                                                    : 'bg-slate-500/[0.04] border-l-slate-500/60 border-slate-800')
                                            : 'bg-slate-900/40 border-l-blue-500/50 border-slate-800')}
                                    contentClassName="mt-3"
                                >
                                    <TestCaseExecutionResult testcase={testcase} canEdit={canEdit} execution={d.execution} compact />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                {/* Notes (the test case's own notes field) */}
                                {(testcase.notes || canEdit) && (
                                    <>
                                        <CollapsibleSection title="Notes" icon={StickyNote} iconColor="text-teal-400">
                                            <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="notes"
                                                previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950/30 p-3 rounded-lg border border-slate-800/50" />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {/* Evidence — collapsed by default (matches full page) */}
                                <CollapsibleSection
                                    title="Evidence"
                                    icon={Layers}
                                    iconColor="text-primary"
                                    defaultOpen={false}
                                    right={<TestCaseEvidenceCount testcase={testcase} />}
                                >
                                    <TestCaseEvidenceList testcase={testcase} canEdit={canEdit} compact className="space-y-3" />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                {/* Classification (portion marking) */}
                                {canEdit && (
                                    <>
                                        <CollapsibleSection title="Classification Marking" icon={Shield} iconColor="text-slate-400">
                                            <TestCaseClassification testcase={testcase} onChange={d.saveClassification} />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {(canEdit || (testcase.attack_technique_ids?.length ?? 0) > 0) && (
                                    <>
                                        <CollapsibleSection
                                            title="ATT&CK Techniques"
                                            icon={Shield}
                                            iconColor="text-purple-400"
                                            right={(testcase.attack_technique_ids?.length ?? 0) > 0 ? (
                                                <span className="text-[10px] text-slate-600">({testcase.attack_technique_ids?.length})</span>
                                            ) : undefined}
                                        >
                                            <TestCaseTechniques testcase={testcase} canEdit={canEdit} onChange={d.saveTechniques} />
                                        </CollapsibleSection>
                                        <Separator className="bg-slate-800/60" />
                                    </>
                                )}

                                {/* Linked Resources — the colored icon carries the type */}
                                <CollapsibleSection
                                    title="Linked Resources"
                                    icon={Link2}
                                    iconColor="text-indigo-400"
                                    right={canEdit ? <TestCaseLinkButton onClick={d.openLinkDialog} /> : undefined}
                                >
                                    <TestCaseLinkedResources
                                        testcase={testcase}
                                        engagementId={engagementId}
                                        canEdit={canEdit}
                                        intelItems={d.intelItems}
                                        infraItems={d.infraItems}
                                        onUnlinkFinding={d.unlinkFinding}
                                        onUnlinkAsset={d.unlinkAsset}
                                        onNavigate={close}
                                    />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                <CustomFieldsDisplay entity="testcase" value={testcase.custom_fields} />

                                {/* Attack Chain */}
                                <ChainLinksSection
                                    engagementId={engagementId}
                                    entityType="testcase"
                                    entityId={testcase.id}
                                    entityName={testcase.title}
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

                                <CollapsibleSection title="Metadata" icon={Clock} iconColor="text-slate-400" contentClassName="space-y-3">
                                    <TestCaseMetadata testcase={testcase} users={d.engagement?.assigned_users} />
                                </CollapsibleSection>
                                <Separator className="bg-slate-800/60" />

                                <TestCaseDiscussion testcase={testcase} users={d.engagement?.assigned_users} />
                            </div>
                    </>
                )}
            </DetailSheetShell>

            {d.dialogs}
        </>
    );
}
