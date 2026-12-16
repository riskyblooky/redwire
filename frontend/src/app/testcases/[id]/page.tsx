/**
 * testcases/[id]/page.tsx — Test Case Detail Page
 *
 * Layout only: main column cards (description, execution steps, expected
 * result, custom fields; execution result; notes; evidence; attack graph), a
 * right sidebar (execution status widget, tags, classification marking,
 * ATT&CK techniques, attack chain, linked resources, metadata) and the
 * full-width discussion. Header: presence, version history, Edit, Add Finding
 * (finding_create) and Delete.
 *
 * Data, permissions, mutations, handlers and the confirm / link dialogs come
 * from useTestCaseDetail; section content is shared with the detail sheet via
 * components/testcases/testcase-detail-sections.tsx.
 */
'use client';

import { RecordUnavailable } from '@/components/ui/record-unavailable';
import { useParams } from '@/lib/hooks/use-params';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useGoBack } from '@/lib/nav-history';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PinButton } from '@/components/layout/pin-button';
import { useRecordVisit } from '@/lib/hooks/use-recents';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { TagList } from '@/components/ui/tag-list';
import { Separator } from '@/components/ui/separator';
import { ArrowLeft, Pencil, Trash2, CheckSquare, Play, CheckCircle2, Bug, StickyNote, FileText, Terminal, ClipboardCheck, Layers, ChevronDown, ChevronRight, Share2 } from 'lucide-react';
import Link from 'next/link';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { cn } from '@/lib/utils';
import { useRightPaneCollapsed, RightPaneCollapseButton, RightPaneExpandTab } from '@/components/ui/right-pane-collapse';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import { TemplateDriftBanner } from '@/components/templates/template-drift-banner';
import { TemplateNotesPanel } from '@/components/templates/template-notes-panel';
import { CustomFieldsDisplay } from '@/components/custom-fields/custom-fields-display';
import { ChainLinksSection } from '@/components/engagements/chain-links-section';
import { AttackGraph } from '@/components/engagements/attack-graph';
import { AnchoredCommentsProvider } from '@/components/discussions/anchored-comments-context';
import { useTypeColor } from '@/lib/hooks/use-configurable-types';
import { Spinner } from '@/components/ui/spinner';
import { TYPE_FALLBACK_HEX } from '@/lib/type-style';
import { useTestCaseDetail } from '@/components/testcases/use-testcase-detail';
import {
    TestCaseTitleField, TestCaseCategoryField, TestCaseTagsField, TestCaseDetectionField,
    TestCaseExecutionBadge, TestCaseRunbookSource, TestCaseVerdictBadge, TestCaseExecutionStatusPanel, TestCaseMarkdownField,
    TestCaseExecutionResult, TestCaseTechniques, TestCaseClassification, TestCaseLinkButton,
    TestCaseLinkedResources, TestCaseEvidenceList, TestCaseEvidenceCount, TestCaseMetadata, TestCaseDiscussion,
} from '@/components/testcases/testcase-detail-sections';
import { track } from '@/lib/usage-features';

export default function TestCaseDetailPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = useParams(params);
    const router = useRouter();
    const searchParams = useSearchParams();
    const returnEngagementId = searchParams?.get('engagementId');
    const returnTab = searchParams?.get('tab') || 'testcases';
    // Back: the page you came from, else this record's engagement tab
    // (the list root only before the record has loaded).
    const engagementIdRef = useRef<string | null>(null);
    const backFallback = useCallback(() => {
        const eng = returnEngagementId || engagementIdRef.current;
        return eng ? `/engagements/${eng}?tab=${returnTab}` : '/testcases';
    }, [returnEngagementId, returnTab]);
    const goBack = useGoBack(`/testcases/${id}`, backFallback);

    const d = useTestCaseDetail(id, { onDeleted: goBack });
    const { testcase, isLoading, error, engagement, canEdit, canDelete, saveField } = d;
    useEffect(() => { engagementIdRef.current = testcase?.engagement_id ?? null; }, [testcase?.engagement_id]);
    useRecordVisit('testcase', testcase?.id, testcase?.title, { engagementId: testcase?.engagement_id, engagementName: engagement?.name });
    const fieldProps = { canEdit, saveField };
    const typeColor = useTypeColor('testcase');

    const [isEvidenceCollapsed, setIsEvidenceCollapsed] = useState(true);
    const [isNotesCollapsed, setIsNotesCollapsed] = useState(true);
    const [isAttackGraphCollapsed, setIsAttackGraphCollapsed] = useState(true);
    const [isExecCollapsed, setIsExecCollapsed] = useState(false);
    // Execution Result card collapse — always expanded while recording a result.
    const execCollapsed = isExecCollapsed && !d.execution.isRecording;
    // Per-section collapse (main content sections). Default expanded.
    const [collapsedSec, setCollapsedSec] = useState<Record<string, boolean>>({});
    const toggleSec = (k: string) => setCollapsedSec(s => ({ ...s, [k]: !s[k] }));
    const [rightCollapsed, setRightCollapsed] = useRightPaneCollapsed('redwire_right_pane_testcase');

    if (isLoading) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }

    if (error || !testcase) {
        return <RecordUnavailable error={error} noun="Test case" backPath="/testcases" />;
    }

    return (
        <DashboardLayout>
            <AnchoredCommentsProvider>
            <div className="p-6 space-y-6">
                {/* Header */}
                <div className="flex flex-wrap items-center justify-between gap-4">
                    <div className="flex items-center gap-4 min-w-0">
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
                                <TestCaseTitleField testcase={testcase} {...fieldProps} className="text-3xl font-bold text-white tracking-tight" />
                                <PinButton kind="testcase" id={testcase.id} label={testcase.title} engagementId={testcase.engagement_id} engagementName={engagement?.name} />
                            </h1>
                            <div className="flex flex-wrap items-center gap-2 mt-1">
                                <TestCaseCategoryField testcase={testcase} {...fieldProps} />
                                <TestCaseExecutionBadge testcase={testcase} />
                                <TestCaseDetectionField testcase={testcase} canEdit={canEdit} onChange={d.saveDetection} />
                                {engagement && (
                                    <Link href={`/engagements/${engagement.id}?tab=${returnTab}`} className="text-sm text-primary hover:underline flex items-center gap-1 ml-2">
                                        <ClipboardCheck className="h-3 w-3" /> {engagement.name}
                                    </Link>
                                )}
                                <TestCaseRunbookSource testcase={testcase} className="text-sm ml-2" />
                                <TestCaseTagsField testcase={testcase} {...fieldProps} />
                            </div>
                        </div>
                    </div>
                    <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-2 relative z-30">
                        {d.activeUsers.length > 0 && <PresenceIndicator users={d.activeUsers} />}
                        <VersionHistoryPanel entityType="testcase" entityId={id} currentData={testcase} />
                        <div className="h-8 w-px bg-slate-800" />
                        <div className="flex gap-2">
                            {canEdit && (
                                <Button
                                    onClick={() => {
                                        const query = returnEngagementId ? `?engagementId=${returnEngagementId}&tab=${returnTab}` : '';
                                        router.push(`/testcases/${id}/edit${query}`);
                                    }}
                                    variant="outline"
                                    className="border-slate-700 text-slate-300"
                                >
                                    <Pencil className="h-4 w-4 mr-2" /> Edit
                                </Button>
                            )}
                            {d.canCreateFinding && (
                                <Button
                                    onClick={() => router.push(`/findings/new?engagementId=${testcase.engagement_id}&testCaseId=${id}&tab=${returnTab}`)}
                                    {...track('finding.create')}
                                    variant="outline"
                                    className="border-primary/30 text-primary hover:bg-primary/10"
                                >
                                    <Bug className="h-4 w-4 mr-2" />
                                    Add Finding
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

                <TemplateDriftBanner kind="testcase" recordId={id} templateId={testcase.source_template_id} />
                <TemplateNotesPanel kind="testcase" recordId={id} templateId={testcase.source_template_id} />

                {/* Main Grid: 4-col like findings */}
                <div className={cn("grid gap-6", rightCollapsed ? "lg:grid-cols-[1fr_auto]" : "lg:grid-cols-4")}>
                    {/* Main Content */}
                    <div className={cn("space-y-6", !rightCollapsed && "lg:col-span-3")}>
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs overflow-hidden">
                            <div className="h-1.5 w-full" style={{ backgroundColor: typeColor(testcase.category) || TYPE_FALLBACK_HEX }} />
                            <CardContent className="p-0">
                                <div className="p-5 space-y-4">
                                    {/* Description Section */}
                                    <section>
                                        <button type="button" onClick={() => toggleSec('desc')} className="flex items-center gap-2 mb-2 text-white w-full text-left">
                                            {collapsedSec['desc'] ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                            <FileText className="h-5 w-5 text-primary" />
                                            <h3 className="text-xl font-bold tracking-tight">Description</h3>
                                        </button>
                                        {!collapsedSec['desc'] && (
                                            <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="description"
                                                previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950/30 p-4 rounded-lg border border-slate-800/50" />
                                        )}
                                    </section>

                                    <Separator className="bg-slate-800/60" />

                                    {/* Execution Steps Section */}
                                    <section>
                                        <button type="button" onClick={() => toggleSec('steps')} className="flex items-center gap-2 mb-2 text-white w-full text-left">
                                            {collapsedSec['steps'] ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                            <Terminal className="h-5 w-5 text-blue-400" />
                                            <h3 className="text-xl font-bold tracking-tight">Execution Steps</h3>
                                        </button>
                                        {!collapsedSec['steps'] && (
                                            <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="steps"
                                                previewWrapperClassName="bg-slate-950 p-2 rounded-xl border border-slate-800 shadow-inner overflow-hidden" />
                                        )}
                                    </section>

                                    <Separator className="bg-slate-800/60" />

                                    {/* Expected Result Section */}
                                    <section>
                                        <button type="button" onClick={() => toggleSec('expected')} className="flex items-center gap-2 mb-2 text-white w-full text-left">
                                            {collapsedSec['expected'] ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                            <CheckCircle2 className="h-5 w-5 text-green-400" />
                                            <h3 className="text-xl font-bold tracking-tight">Expected Result</h3>
                                        </button>
                                        {!collapsedSec['expected'] && (
                                            <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="expected_result"
                                                previewWrapperClassName="bg-green-500/5 border border-green-500/20 p-2 rounded-xl shadow-[0_0_20px_rgba(34,197,94,0.03)] overflow-hidden" />
                                        )}
                                    </section>
                                    <CustomFieldsDisplay entity="testcase" value={testcase.custom_fields} className="pt-2" collapsible defaultCollapsed />
                                </div>
                            </CardContent>
                        </Card>

                        {/* Execution Result Card - Below main card, still in 3-col area */}
                        <Card className={cn("backdrop-blur-xs overflow-hidden border border-slate-800 border-l-2 transition-colors",
                            testcase.is_executed
                                ? (testcase.is_successful === true ? 'bg-green-500/[0.04] border-l-green-500/60'
                                    : testcase.is_successful === false ? 'bg-red-500/[0.04] border-l-red-500/60'
                                        : 'bg-slate-500/[0.04] border-l-slate-500/60')
                                : 'bg-slate-900/50 border-l-blue-500/50')}>
                            <CardHeader
                                className={cn("pb-3 border-b border-slate-800/60 cursor-pointer select-none hover:bg-slate-800/20 transition-colors", !execCollapsed && "mb-4")}
                                onClick={() => setIsExecCollapsed(v => !v)}
                            >
                                <div className="flex items-center justify-between">
                                    <CardTitle className="text-white text-lg flex items-center gap-2">
                                        {execCollapsed ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                        <Play className="h-4 w-4 text-blue-400" />
                                        Execution Result
                                    </CardTitle>
                                    <TestCaseVerdictBadge testcase={testcase} />
                                </div>
                            </CardHeader>
                            {!execCollapsed && (
                                <CardContent>
                                    <TestCaseExecutionResult testcase={testcase} canEdit={canEdit} execution={d.execution} />
                                </CardContent>
                            )}
                        </Card>

                        {/* Notes */}
                        {(testcase.notes || canEdit) && (
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader
                                    className="pb-3 border-b border-slate-800/60 cursor-pointer select-none hover:bg-slate-800/30 transition-colors"
                                    onClick={() => setIsNotesCollapsed(!isNotesCollapsed)}
                                >
                                    <CardTitle className="text-white text-lg flex items-center gap-2">
                                        {isNotesCollapsed ? <ChevronRight className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
                                        <StickyNote className="h-4 w-4 text-teal-400" />
                                        Notes
                                    </CardTitle>
                                </CardHeader>
                                {!isNotesCollapsed && (
                                    <CardContent className="pt-4">
                                        <TestCaseMarkdownField testcase={testcase} {...fieldProps} field="notes"
                                            previewWrapperClassName="prose prose-invert prose-sm max-w-none bg-slate-950/30 p-4 rounded-lg border border-slate-800/50" />
                                    </CardContent>
                                )}
                            </Card>
                        )}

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
                                    <TestCaseEvidenceCount testcase={testcase} />
                                </div>
                            </CardHeader>
                            {!isEvidenceCollapsed && (
                                <CardContent className="pt-4">
                                    <TestCaseEvidenceList testcase={testcase} canEdit={canEdit} className="space-y-4" />
                                </CardContent>
                            )}
                        </Card>

                        {/* Attack Graph — this test case's chain (same graph the reports use).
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
                                        engagementId={testcase.engagement_id}
                                        focusEntity={{ type: 'testcase', id: testcase.id }}
                                        canEdit={canEdit}
                                        heightClass="h-[460px]"
                                    />
                                </CardContent>
                            )}
                        </Card>
                    </div>

                    {/* Sidebar */}
                    {rightCollapsed ? (
                        <RightPaneExpandTab onClick={() => setRightCollapsed(false)} label="Details" />
                    ) : (
                    <div className="space-y-6">
                        <Card className="border-slate-800 bg-slate-900/50 overflow-hidden relative">
                            <div className="absolute top-0 right-0 p-4 opacity-5">
                                <CheckSquare className="h-24 w-24" />
                            </div>
                            <CardHeader className="pb-4">
                                <div className="flex items-center justify-between gap-2">
                                    <CardTitle className="text-[10px] font-black text-slate-500 uppercase tracking-[0.2em]">Test Details</CardTitle>
                                    <RightPaneCollapseButton onClick={() => setRightCollapsed(true)} className="relative z-10" />
                                </div>
                            </CardHeader>
                            <CardContent className="space-y-8">
                                <TestCaseExecutionStatusPanel testcase={testcase} />

                                <div className="space-y-6">
                                    {/* Tags */}
                                    {testcase.tags && testcase.tags.length > 0 && (
                                        <div>
                                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest mb-3">Tags</h4>
                                            <TagList tags={testcase.tags} max={8} />
                                        </div>
                                    )}

                                    {/* Classification (portion marking) */}
                                    {canEdit && (
                                        <TestCaseClassification
                                            testcase={testcase}
                                            onChange={d.saveClassification}
                                            className="mb-4"
                                            heading={<h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest mb-3">Classification Marking</h4>}
                                        />
                                    )}

                                    {/* ATT&CK Techniques */}
                                    {(canEdit || (testcase.attack_technique_ids?.length ?? 0) > 0) && (
                                        <div className="mb-4">
                                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest mb-3">
                                                ATT&amp;CK Techniques
                                                {(testcase.attack_technique_ids?.length ?? 0) > 0 && (
                                                    <span className="text-slate-600 ml-1">({testcase.attack_technique_ids?.length})</span>
                                                )}
                                            </h4>
                                            <TestCaseTechniques testcase={testcase} canEdit={canEdit} onChange={d.saveTechniques} />
                                        </div>
                                    )}

                                    {/* Attack Chain */}
                                    <div className="mb-4">
                                        <ChainLinksSection
                                            engagementId={testcase.engagement_id}
                                            entityType="testcase"
                                            entityId={testcase.id}
                                            entityName={testcase.title}
                                            canEdit={canEdit}
                                        />
                                    </div>
                                    <Separator className="bg-slate-800/60 mb-4" />

                                    {/* Linked Resources header with + Link button */}
                                    <div>
                                        <div className="flex items-center justify-between mb-3">
                                            <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Linked Resources</h4>
                                            {canEdit && <TestCaseLinkButton onClick={d.openLinkDialog} />}
                                        </div>
                                        <TestCaseLinkedResources
                                            testcase={testcase}
                                            engagementId={testcase.engagement_id}
                                            canEdit={canEdit}
                                            intelItems={d.intelItems}
                                            infraItems={d.infraItems}
                                            notes={d.linkedNotes}
                                            onUnlinkFinding={d.unlinkFinding}
                                            onUnlinkAsset={d.unlinkAsset}
                                            returnTab={returnTab}
                                        />
                                    </div>

                                    <Separator className="bg-slate-800/40" />

                                    {/* Metadata */}
                                    <div className="space-y-4">
                                        <TestCaseMetadata testcase={testcase} users={engagement?.assigned_users} />
                                    </div>
                                </div>
                            </CardContent>
                        </Card>
                    </div>
                    )}
                </div>

                {/* Peer-review comments (anchored + general threads) - Full Width */}
                <TestCaseDiscussion testcase={testcase} users={engagement?.assigned_users} />
            </div>
            {d.dialogs}
            </AnchoredCommentsProvider>
        </DashboardLayout>
    );
}
