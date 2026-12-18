'use client';

/**
 * Presentational pieces shared by the test case detail page and the test case
 * detail sheet (see `use-testcase-detail.tsx` for the pattern). Each renders
 * content only; the views wrap them in a Card section or a CollapsibleSection.
 * `compact` is the sheet's denser sizing.
 */

import { useState, type ReactNode } from 'react';
import Link from 'next/link';
import {
    Bug, CheckCircle2, Clock, ExternalLink, GitBranch, Key, Link2, Lock, MinusCircle, Pencil, Play, Plus, Radar,
    Save, Server, Shield, Sparkles, StickyNote, User, X, XCircle,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { MarkdownEditor } from '@/components/ui/markdown-editor';
import { InlineMarkdownField } from '@/components/ui/inline/inline-markdown-field';
import { InlineComboboxField, type InlineComboboxOption } from '@/components/ui/inline/inline-combobox-field';
import { InlineTagsField } from '@/components/ui/inline/inline-tags-field';
import { InlineTextField } from '@/components/ui/inline/inline-text-field';
import { TechniquePicker } from '@/components/ui/technique-picker';
import { EvidenceUpload } from '@/components/findings/evidence-upload';
import { EvidenceCard } from '@/components/findings/evidence-card';
import { DetectionResultBadge, DetectionResultSelect } from '@/components/testcases/detection-result';
import { EntityClassificationField } from '@/components/marking/entity-classification-field';
import { MetaCreator, MetaDate, MetaRow } from '@/components/engagements/detail-sheet-parts';
import { CleanupDetailModal } from '@/components/engagements/cleanup-detail-modal';
import { IntelDetailDialog } from '@/components/intel/intel-detail-dialog';
import DiscussionSection from '@/components/discussions/discussion-section';
import { EditLockBanner } from '@/components/collaboration/edit-lock-banner';
import { useTags } from '@/lib/hooks/use-findings';
import type { TestCase } from '@/lib/hooks/use-testcases';
import type { Evidence } from '@/lib/types';
import { useEngagementMarkingProfile } from '@/lib/hooks/use-marking-profiles';
import { useConfigurableTypes, useTypeColor } from '@/lib/hooks/use-configurable-types';
import type { IntelItem } from '@/lib/hooks/use-intel';
import type { InfraItem } from '@/lib/hooks/use-infra';
import type { AssignedUser } from '@/lib/hooks/use-engagements';
import type { CleanupArtifact } from '@/lib/hooks/use-cleanup-artifacts';
import { useAuthStore } from '@/stores/auth-store';
import { buildTestcaseContext } from '@/lib/ai-entity-context';
import { TECHNIQUE_MAP } from '@/lib/attack-data';
import { SEVERITY_BADGE } from '@/lib/severity';
import { testcaseCategoryIcon, typeBadgeStyle } from '@/lib/type-style';
import { cn } from '@/lib/utils';
import { activate } from '@/lib/a11y';
import { testcaseLinks, type SaveTestCaseField, type TestCaseExecution } from './use-testcase-detail';

// ── Header fields ────────────────────────────────────────────────────

interface FieldProps {
    testcase: TestCase;
    canEdit: boolean;
    saveField: SaveTestCaseField;
}

export function TestCaseTitleField({ testcase, canEdit, saveField, className }: FieldProps & { className: string }) {
    return (
        <InlineTextField
            value={testcase.title}
            canEdit={canEdit}
            onSave={(v) => saveField({ title: v })}
            className={className}
            placeholder="Test case title"
        />
    );
}

/** Combobox for editors; a type-coloured badge with the category icon for
 *  read-only viewers (hidden when the test case has no category). */
export function TestCaseCategoryField({ testcase, canEdit, saveField }: FieldProps) {
    const { data: testcaseTypes = [] } = useConfigurableTypes('testcase');
    const typeColor = useTypeColor('testcase');
    if (!testcase.category && !canEdit) return null;
    const options: InlineComboboxOption[] = testcaseTypes.map((t) => ({ value: t.name, label: t.name, color: t.color }));
    const CatIcon = testcaseCategoryIcon(testcase.category);
    return (
        <InlineComboboxField
            value={testcase.category || ''}
            options={options}
            canEdit={canEdit}
            onSave={(v) => saveField({ category: v })}
            placeholder="Search categories…"
            emptyLabel="no category"
            renderRead={canEdit ? undefined : (_opt, val) => (
                <Badge className="gap-1.5 px-2 py-0.5 text-[10px] font-bold uppercase border" style={typeBadgeStyle(typeColor(val))}>
                    <CatIcon className="h-3 w-3" />
                    {val}
                </Badge>
            )}
        />
    );
}

export function TestCaseTagsField({ testcase, canEdit, saveField }: FieldProps) {
    const { data: allTags = [] } = useTags('testcase');
    return (
        <InlineTagsField
            tags={testcase.tags}
            allTags={allTags}
            selectedIds={(testcase.tags || []).map((t) => t.id)}
            canEdit={canEdit}
            onSave={(ids) => saveField({ tag_ids: ids })}
        />
    );
}

export function TestCaseDetectionField({ testcase, canEdit, onChange }: {
    testcase: TestCase;
    canEdit: boolean;
    onChange: (value: string) => void;
}) {
    return canEdit
        ? <DetectionResultSelect size="sm" value={testcase.detection_result} onChange={onChange} />
        : <DetectionResultBadge value={testcase.detection_result} />;
}

// ── Execution status ─────────────────────────────────────────────────

const VERDICT_BADGE = {
    pass: 'bg-green-500/10 text-green-400 border-green-500/20',
    fail: 'bg-red-500/10 text-red-400 border-red-500/20',
    none: 'bg-slate-500/10 text-slate-300 border-slate-500/20',
};

const verdictOf = (testcase: TestCase) =>
    testcase.is_successful === true ? 'pass' : testcase.is_successful === false ? 'fail' : 'none';

/** "From runbook X" when a runbook apply made this test case (links to the
 *  runbook in the template library). Nothing once the runbook is deleted. */
export function TestCaseRunbookSource({ testcase, className, onNavigate }: {
    testcase: TestCase; className?: string; onNavigate?: () => void;
}) {
    if (!testcase.source_runbook_id || !testcase.source_runbook_name) return null;
    const href = `/templates?tab=runbooks&rb_q=${encodeURIComponent(testcase.source_runbook_name)}`;
    return (
        <Link href={href} onClick={onNavigate} title="The runbook this test case was applied from"
            className={cn('flex items-center gap-1 text-muted-foreground hover:text-primary hover:underline', className)}>
            <GitBranch className="h-3 w-3" /> From runbook {testcase.source_runbook_name}
        </Link>
    );
}

/** Header status badge: Passed / Failed / Executed / Pending. */
export function TestCaseExecutionBadge({ testcase, compact }: { testcase: TestCase; compact?: boolean }) {
    const size = compact && 'px-2 py-0.5 text-[10px] border';
    if (!testcase.is_executed) {
        return <Badge className={cn('bg-amber-500/10 text-amber-400 border-amber-500/20', size)}>Pending</Badge>;
    }
    const verdict = verdictOf(testcase);
    return (
        <Badge className={cn('gap-1.5', VERDICT_BADGE[verdict], size)}>
            {verdict === 'pass' ? <><CheckCircle2 className="h-3 w-3" /> Passed</>
                : verdict === 'fail' ? <><XCircle className="h-3 w-3" /> Failed</>
                    : <><MinusCircle className="h-3 w-3" /> Executed</>}
        </Badge>
    );
}

/** Verdict badge (with an explanation tooltip) for the Execution Result
 *  section header; nothing until the test case is executed. */
export function TestCaseVerdictBadge({ testcase, compact }: { testcase: TestCase; compact?: boolean }) {
    if (!testcase.is_executed) return null;
    const verdict = verdictOf(testcase);
    return (
        <TooltipProvider delayDuration={200}>
            <Tooltip>
                <TooltipTrigger asChild>
                    <Badge className={cn('cursor-default', compact ? 'text-[10px] px-2 py-0.5' : 'text-sm px-3 py-1', VERDICT_BADGE[verdict])}>
                        {verdict === 'pass' ? 'Passed' : verdict === 'fail' ? 'Failed' : 'No verdict'}
                    </Badge>
                </TooltipTrigger>
                <TooltipContent className="max-w-[240px] text-center">
                    {verdict === 'pass' ? 'The actual result matched the expected result.'
                        : verdict === 'fail' ? 'The actual result did not match the expected result.'
                            : 'Executed, but no pass/fail verdict was recorded.'}
                </TooltipContent>
            </Tooltip>
        </TooltipProvider>
    );
}

/** Large PASS / FAIL / EXECUTED / PENDING widget (the page's sidebar). */
export function TestCaseExecutionStatusPanel({ testcase }: { testcase: TestCase }) {
    const verdict = verdictOf(testcase);
    return (
        <div className="flex flex-col items-center justify-center p-6 bg-slate-950/50 rounded-2xl border border-slate-800/50 shadow-inner">
            {!testcase.is_executed ? (
                <>
                    <Play className="h-12 w-12 text-amber-400 opacity-40 mb-2" />
                    <span className="text-2xl font-black text-amber-400/60 tracking-tight">PENDING</span>
                </>
            ) : verdict === 'pass' ? (
                <>
                    <CheckCircle2 className="h-12 w-12 text-green-400 drop-shadow-[0_0_10px_rgba(34,197,94,0.3)] mb-2" />
                    <span className="text-2xl font-black text-green-400 tracking-tight">PASS</span>
                </>
            ) : verdict === 'fail' ? (
                <>
                    <XCircle className="h-12 w-12 text-red-400 drop-shadow-[0_0_10px_rgba(239,68,68,0.3)] mb-2" />
                    <span className="text-2xl font-black text-red-400 tracking-tight">FAIL</span>
                </>
            ) : (
                <>
                    <MinusCircle className="h-12 w-12 text-slate-400 mb-2" />
                    <span className="text-2xl font-black text-slate-300 tracking-tight">EXECUTED</span>
                </>
            )}
            <span className="text-[9px] text-slate-500 font-black uppercase mt-2 tracking-widest">Execution Status</span>
        </div>
    );
}

// ── Narrative (markdown) fields ──────────────────────────────────────

export type TestCaseNarrativeField = 'description' | 'steps' | 'expected_result' | 'notes';

const NARRATIVE_EMPTY_TEXT: Record<TestCaseNarrativeField, string> = {
    description: 'Double-click to add a description…',
    steps: 'Double-click to add execution steps…',
    expected_result: 'Double-click to add the expected result…',
    notes: 'Double-click to add notes…',
};

/** One annotatable, AI-assisted markdown field of the test case. */
export function TestCaseMarkdownField({ testcase, field, canEdit, saveField, previewWrapperClassName }: FieldProps & {
    field: TestCaseNarrativeField;
    previewWrapperClassName: string;
}) {
    return (
        <InlineMarkdownField
            value={testcase[field] || ''}
            canEdit={canEdit}
            onSave={(v) => saveField({ [field]: v })}
            engagementId={testcase.engagement_id}
            annotatable
            resourceType="testcase"
            resourceId={testcase.id}
            field={field}
            fieldContext={{ resourceType: 'testcase', fieldName: field, entityContext: buildTestcaseContext(testcase), draft: { resourceType: 'testcase', field, resourceId: testcase.id } }}
            previewWrapperClassName={previewWrapperClassName}
            emptyText={NARRATIVE_EMPTY_TEXT[field]}
        />
    );
}

// ── Execution result ─────────────────────────────────────────────────

/** Record pass / fail / no verdict with the actual result, or save the
 *  actual result alone. */
export function TestCaseExecutionResult({ testcase, canEdit, execution, compact }: {
    testcase: TestCase;
    canEdit: boolean;
    execution: TestCaseExecution;
    compact?: boolean;
}) {
    const { isRecording } = execution;
    if (!testcase.is_executed && !testcase.actual_result && !isRecording) {
        return (
            <div className={cn('text-center', compact ? 'py-4' : 'py-8')}>
                <p className={cn('text-slate-400', compact ? 'mb-3 text-xs' : 'mb-6 text-lg')}>
                    {compact ? 'Not executed yet.' : 'This test case has not been executed yet.'}
                </p>
                {canEdit && (
                    <Button
                        onClick={execution.beginRecording}
                        size={compact ? 'sm' : 'lg'}
                        className={cn('bg-blue-500/10 hover:bg-blue-500/20 text-blue-300 border border-blue-500/30 hover:border-blue-500/50',
                            compact ? 'text-xs' : 'text-base px-8 shadow-[0_0_25px_rgba(59,130,246,0.06)] transition-all')}
                    >
                        <Play className={cn('fill-current', compact ? 'h-3.5 w-3.5 mr-1.5' : 'h-5 w-5 mr-2')} />
                        {compact ? 'Record Result' : 'Record Execution Result'}
                    </Button>
                )}
            </div>
        );
    }

    const btnSize = compact ? 'sm' : 'lg';
    const icon = compact ? 'h-4 w-4 mr-1.5' : 'h-5 w-5 mr-2';
    const smallIcon = compact ? 'h-4 w-4 mr-1.5' : 'h-4 w-4 mr-2';
    const btn = compact ? 'h-9 text-xs' : 'h-12';
    return (
        <div className={compact ? 'space-y-3' : 'space-y-6'}>
            {isRecording && <EditLockBanner otherEditors={execution.otherEditors} className={compact ? 'text-xs' : undefined} />}
            <div className="space-y-3">
                <Label className={cn('text-slate-300', compact ? 'text-xs' : 'text-base')}>Actual Result / Evidence</Label>
                {isRecording ? (
                    <MarkdownEditor
                        engagementId={testcase.engagement_id}
                        value={execution.actualResult}
                        onChange={execution.setActualResult}
                        placeholder={compact ? 'Describe what happened during testing…' : 'Describe exactly what happened during testing. Paste screenshots directly here…'}
                        minHeight={compact ? '220px' : '400px'}
                    />
                ) : (
                    <div className={cn('bg-slate-950/50 border border-slate-800 overflow-hidden', compact ? 'p-3 rounded-lg min-h-[80px]' : 'p-6 rounded-xl min-h-[150px]')}>
                        {/* Read-only here (it's edited by recording a result), but
                            text can be selected and commented on like the other fields. */}
                        <InlineMarkdownField
                            value={testcase.actual_result || ''}
                            canEdit={false}
                            collaborative={false}
                            onSave={async () => {}}
                            engagementId={testcase.engagement_id}
                            annotatable
                            resourceType="testcase"
                            resourceId={testcase.id}
                            field="actual_result"
                            emptyText="No result recorded"
                        />
                    </div>
                )}
            </div>

            {isRecording ? (
                <TooltipProvider delayDuration={200}>
                    <div className={cn('flex flex-wrap items-center border-t border-slate-800', compact ? 'gap-2 pt-2' : 'gap-3 pt-4')}>
                        <Tooltip>
                            <TooltipTrigger asChild>
                                <Button onClick={() => execution.record(true)} size={btnSize} className={cn('flex-1 font-semibold bg-green-500/10 hover:bg-green-500/20 text-green-300 border border-green-500/30 hover:border-green-500/50', btn, compact ? 'min-w-[100px]' : 'min-w-[140px] shadow-[0_0_20px_rgba(34,197,94,0.05)] transition-all')}>
                                    <CheckCircle2 className={icon} /> {compact ? 'Pass' : 'Pass Test'}
                                </Button>
                            </TooltipTrigger>
                            <TooltipContent className="max-w-[240px] text-center">The actual result matched the expected result — the test behaved as intended.</TooltipContent>
                        </Tooltip>
                        <Tooltip>
                            <TooltipTrigger asChild>
                                <Button onClick={() => execution.record(false)} size={btnSize} className={cn('flex-1 font-semibold bg-red-500/10 hover:bg-red-500/20 text-red-300 border border-red-500/30 hover:border-red-500/50', btn, compact ? 'min-w-[100px]' : 'min-w-[140px] shadow-[0_0_20px_rgba(239,68,68,0.05)] transition-all')}>
                                    <XCircle className={icon} /> {compact ? 'Fail' : 'Fail Test'}
                                </Button>
                            </TooltipTrigger>
                            <TooltipContent className="max-w-[240px] text-center">The actual result did not match the expected result — the test did not behave as intended.</TooltipContent>
                        </Tooltip>
                        <Tooltip>
                            <TooltipTrigger asChild>
                                <Button onClick={() => execution.record(null)} variant="outline" size={btnSize} className={cn('bg-slate-800/40 hover:bg-slate-800 text-slate-300 border border-slate-700 hover:border-slate-600 hover:text-white transition-all', btn, compact ? 'px-3' : 'px-5')}>
                                    <MinusCircle className={smallIcon} /> No Verdict
                                </Button>
                            </TooltipTrigger>
                            <TooltipContent className="max-w-[240px] text-center">Mark the test executed without asserting pass or fail.</TooltipContent>
                        </Tooltip>
                        {!compact && <div className="w-px self-stretch bg-slate-800 mx-1" />}
                        <Tooltip>
                            <TooltipTrigger asChild>
                                <Button onClick={execution.saveResult} variant="outline" size={btnSize} className={cn('bg-blue-500/5 hover:bg-blue-500/15 text-blue-300/90 border border-blue-500/25 hover:border-blue-500/40 transition-all', btn, compact ? 'px-3' : 'px-5')}>
                                    <Save className={smallIcon} /> Save
                                </Button>
                            </TooltipTrigger>
                            <TooltipContent className="max-w-[240px] text-center">Save the result without changing the execution status — for logging progress.</TooltipContent>
                        </Tooltip>
                        <Button variant="ghost" size={btnSize} onClick={execution.cancel} className={cn('text-slate-400 hover:text-white', btn)}>
                            Cancel
                        </Button>
                    </div>
                </TooltipProvider>
            ) : canEdit && (
                <div className={cn('flex justify-end', !compact && 'pt-2')}>
                    <Button
                        variant="outline"
                        size={compact ? 'sm' : undefined}
                        onClick={execution.beginUpdate}
                        className={cn('border-slate-700 text-slate-400 hover:text-white hover:bg-slate-800', compact && 'text-xs h-8')}
                    >
                        <Pencil className={compact ? 'h-3.5 w-3.5 mr-1.5' : 'h-4 w-4 mr-2'} />
                        Update Result
                    </Button>
                </div>
            )}
        </div>
    );
}

// ── ATT&CK techniques ────────────────────────────────────────────────

/** Picker for editors, read-only badges otherwise. */
export function TestCaseTechniques({ testcase, canEdit, onChange }: {
    testcase: TestCase;
    canEdit: boolean;
    onChange: (ids: string[]) => void;
}) {
    if (canEdit) {
        return (
            <TechniquePicker
                value={testcase.attack_technique_ids || []}
                onChange={onChange}
                placeholder="Map ATT&CK techniques…"
            />
        );
    }
    return (
        <div className="flex flex-wrap gap-1.5">
            {(testcase.attack_technique_ids || []).map((tid) => {
                const tech = TECHNIQUE_MAP.get(tid);
                return (
                    <Badge
                        key={tid}
                        variant="secondary"
                        className="bg-purple-500/15 text-purple-400 border-purple-500/30 gap-1 text-xs"
                    >
                        <Shield className="h-3 w-3 shrink-0" />
                        {tech ? `${tech.id} ${tech.name}` : tid}
                    </Badge>
                );
            })}
        </div>
    );
}

// ── Classification marking ───────────────────────────────────────────

/** Portion-marking picker. Renders nothing (heading included) when no
 *  marking profile applies to the engagement. */
export function TestCaseClassification({ testcase, onChange, heading, className }: {
    testcase: TestCase;
    onChange: (level: string | null, suffix: string | null) => void;
    heading?: ReactNode;
    className?: string;
}) {
    const profile = useEngagementMarkingProfile(testcase.engagement_id);
    if (!profile) return null;
    return (
        <div className={className}>
            {heading}
            <EntityClassificationField
                engagementId={testcase.engagement_id}
                level={testcase.classification_level || null}
                suffix={testcase.classification_suffix || null}
                inheritLabel="Inherit (engagement default)"
                label=""
                onChange={onChange}
            />
        </div>
    );
}

// ── Linked resources ─────────────────────────────────────────────────

/** The "+ Link" button the views put in the Linked Resources header. */
export function TestCaseLinkButton({ onClick }: { onClick: () => void }) {
    return (
        <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-[10px] text-indigo-400 hover:text-indigo-300 hover:bg-primary/10 gap-1"
            onClick={onClick}
        >
            <Link2 className="h-3 w-3" />
            + Link
        </Button>
    );
}

const ROW = 'flex items-center gap-2 p-2 bg-slate-900/40 rounded-lg border border-slate-800/60 transition-colors';

function UnlinkButton({ onClick }: { onClick: () => void }) {
    return (
        <Button
            aria-label="Unlink"
            variant="ghost"
            size="icon"
            className="h-6 w-6 text-slate-500 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-opacity shrink-0"
            onClick={onClick}
        >
            <X className="h-3.5 w-3.5" />
        </Button>
    );
}

/** One row per linked resource — the coloured icon carries the type. Editors
 *  can unlink findings and assets in place. Owns the cleanup-artifact and
 *  intel detail dialogs its rows open. */
export function TestCaseLinkedResources({
    testcase, engagementId, canEdit, intelItems, infraItems, notes, onUnlinkFinding, onUnlinkAsset, onNavigate, returnTab = 'testcases',
}: {
    testcase: TestCase;
    engagementId: string;
    canEdit: boolean;
    intelItems: IntelItem[];
    infraItems: InfraItem[];
    /** Linked notes as rows here (the sheet shows them in their own block). */
    notes?: { id: string; title: string }[];
    onUnlinkFinding: (findingId: string) => void;
    onUnlinkAsset: (assetId: string) => void;
    /** Called when a row navigates away (the sheet closes itself). */
    onNavigate?: () => void;
    /** The engagement tab Back leads to from a linked record. */
    returnTab?: string;
}) {
    const [viewCleanup, setViewCleanup] = useState<NonNullable<TestCase['cleanup_artifacts']>[number] | null>(null);
    const [intelDetailId, setIntelDetailId] = useState<string | null>(null);
    const { findings, assets, vaultItems, cleanups } = testcaseLinks(testcase);
    const noteRows = notes ?? [];
    const total = findings.length + assets.length + vaultItems.length + cleanups.length + noteRows.length + intelItems.length + infraItems.length;
    const linkQuery = `?engagementId=${engagementId}&tab=${returnTab}`;

    return (
        <>
            {total > 0 ? (
                <div className="space-y-1.5 max-h-72 overflow-y-auto">
                    {findings.map((f) => (
                        <div key={f.id} className={cn(ROW, 'hover:border-red-500/30 group')}>
                            <Bug className="h-3.5 w-3.5 text-red-400 shrink-0" />
                            <Link href={`/findings/${f.id}${linkQuery}`} onClick={onNavigate} className="text-xs font-medium text-white group-hover:text-red-300 truncate" title={f.title}>
                                {f.title}
                            </Link>
                            {f.severity && (
                                <Badge className={cn('text-[8px] px-1 py-0 h-4 border ml-auto shrink-0 uppercase font-bold', SEVERITY_BADGE[f.severity] || SEVERITY_BADGE.INFO)}>
                                    {f.severity}
                                </Badge>
                            )}
                            {canEdit && <UnlinkButton onClick={() => onUnlinkFinding(f.id)} />}
                        </div>
                    ))}
                    {assets.map((asset) => (
                        <div key={asset.id}>
                            <div className={cn(ROW, 'hover:border-cyan-500/30 group')}>
                                <Server className="h-3.5 w-3.5 text-cyan-400 shrink-0" />
                                <Link href={`/assets/${asset.id}${linkQuery}`} onClick={onNavigate} className="text-xs font-medium text-white group-hover:text-cyan-300 truncate" title={asset.name}>
                                    {asset.name}
                                </Link>
                                {asset.identifier && <span className="text-[10px] text-slate-500 font-mono truncate ml-auto shrink-0">{asset.identifier}</span>}
                                {canEdit && <UnlinkButton onClick={() => onUnlinkAsset(asset.id)} />}
                            </div>
                            {(asset.linked_ports?.length ?? 0) > 0 && (
                                <div className="ml-6 mt-1 flex flex-wrap gap-1">
                                    {asset.linked_ports!.map((port) => (
                                        <Badge
                                            key={port.id}
                                            variant="outline"
                                            className={cn(
                                                'text-[11px] px-2 py-0.5 h-5 border-none font-mono font-bold',
                                                port.state === 'OPEN' ? 'bg-green-500/10 text-green-400' :
                                                    port.state === 'FILTERED' ? 'bg-yellow-500/10 text-yellow-400' :
                                                        'bg-cyan-500/10 text-cyan-400'
                                            )}
                                        >
                                            {port.port_number}/{port.protocol}
                                        </Badge>
                                    ))}
                                </div>
                            )}
                        </div>
                    ))}
                    {vaultItems.map((vi) => (
                        <Link key={vi.id} href={`/engagements/${engagementId}?tab=vault`} onClick={onNavigate} className={cn(ROW, 'hover:border-amber-500/30 group')}>
                            {vi.item_type === 'KEY' ? <Key className="h-3.5 w-3.5 text-primary shrink-0" />
                                : vi.item_type === 'CREDENTIAL' ? <Lock className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                                    : <Shield className="h-3.5 w-3.5 text-emerald-400 shrink-0" />}
                            <span className="text-xs font-medium text-white group-hover:text-amber-300 truncate" title={vi.name}>{vi.name}</span>
                        </Link>
                    ))}
                    {cleanups.map((ca) => (
                        <button key={ca.id} type="button" onClick={() => setViewCleanup(ca)} className={cn(ROW, 'w-full justify-between hover:border-lime-500/30 hover:bg-lime-500/5 text-left')}>
                            <div className="flex items-center gap-2 min-w-0">
                                <Sparkles className="h-3.5 w-3.5 text-lime-400 shrink-0" />
                                <span className="text-xs font-medium text-white truncate" title={ca.title}>{ca.title}</span>
                            </div>
                            <Badge variant="outline" className={cn(
                                'text-[8px] px-1 py-0 h-4 border-none uppercase font-bold shrink-0 ml-2',
                                ca.status === 'CLEANED' ? 'bg-green-500/10 text-green-400' : 'bg-amber-500/10 text-amber-400'
                            )}>
                                {ca.status}
                            </Badge>
                        </button>
                    ))}
                    {noteRows.map((note) => (
                        <Link key={note.id} href={`/engagements/${engagementId}?tab=notes&noteId=${note.id}`} onClick={onNavigate} className={cn(ROW, 'hover:border-teal-500/30 group')}>
                            <StickyNote className="h-3.5 w-3.5 text-teal-400 shrink-0" />
                            <span className="text-xs font-medium text-slate-300 group-hover:text-teal-300 truncate" title={note.title}>{note.title}</span>
                        </Link>
                    ))}
                    {intelItems.map((item) => (
                        <div key={item.id} {...activate(() => setIntelDetailId(item.id))} className={cn(ROW, 'w-full hover:border-violet-500/30 group text-left cursor-pointer')}>
                            <Radar className="h-3.5 w-3.5 text-violet-400 shrink-0" />
                            <div className="flex-1 min-w-0">
                                <span className="text-xs font-medium text-white group-hover:text-violet-300 truncate block" title={item.title}>{item.title}</span>
                                {item.cve_id && <span className="text-[9px] font-mono text-red-400">{item.cve_id}</span>}
                            </div>
                            {/* GHSA-7f5w-xj7p-cjj4: scheme gate defends in depth against
                                a legacy javascript:/data: URI that predates the backend
                                Pydantic validator on IntelItemCreate/Update.source_url. */}
                            {item.source_url && /^https?:\/\//i.test(item.source_url) && (
                                <a href={item.source_url} target="_blank" rel="noopener noreferrer" className="text-slate-500 hover:text-violet-400 transition-colors shrink-0" onClick={(e) => e.stopPropagation()}>
                                    <ExternalLink className="h-3 w-3" />
                                </a>
                            )}
                        </div>
                    ))}
                    {infraItems.map((item) => (
                        <div key={item.id} className={ROW}>
                            <Server className="h-3.5 w-3.5 text-teal-400 shrink-0" />
                            <span className="text-xs font-medium text-white truncate" title={item.name}>{item.name}</span>
                        </div>
                    ))}
                </div>
            ) : (
                <div className="text-[10px] text-slate-500 italic p-3 text-center border border-dashed border-slate-800 rounded-lg">
                    Nothing linked yet
                </div>
            )}

            {intelDetailId && <IntelDetailDialog itemId={intelDetailId} onClose={() => setIntelDetailId(null)} />}
            <CleanupDetailModal
                artifact={viewCleanup as Partial<CleanupArtifact> | null}
                open={!!viewCleanup}
                onOpenChange={(o) => !o && setViewCleanup(null)}
            />
        </>
    );
}

// ── Evidence ─────────────────────────────────────────────────────────

export function TestCaseEvidenceList({ testcase, canEdit, compact, className }: {
    testcase: TestCase;
    canEdit: boolean;
    compact?: boolean;
    className?: string;
}) {
    const evidence = testcase.evidence ?? [];
    return (
        <div className={className}>
            {canEdit && <EvidenceUpload testcaseId={testcase.id} />}
            {evidence.length > 0 ? (
                <div className={compact ? 'space-y-2' : 'space-y-3'}>
                    {evidence.map((ev) => (
                        // The endpoint returns full evidence records; TestCase types only a subset.
                        <EvidenceCard key={ev.id} evidence={ev as Evidence} findingId={testcase.id} />
                    ))}
                </div>
            ) : (
                <div className={cn('text-center text-slate-500 border border-dashed border-slate-800 bg-slate-950/20', compact ? 'py-4 rounded-lg' : 'py-8 rounded-xl')}>
                    <Plus className={cn('mx-auto opacity-20', compact ? 'h-6 w-6 mb-1' : 'h-8 w-8 mb-2')} />
                    <p className={compact ? 'text-[11px]' : 'text-xs'}>No evidence attached</p>
                </div>
            )}
        </div>
    );
}

/** "n files" badge for the Evidence section header. */
export function TestCaseEvidenceCount({ testcase }: { testcase: TestCase }) {
    return (
        <Badge variant="outline" className="bg-primary/10 text-primary border-none px-1.5 h-5 text-[10px]">
            {testcase.evidence?.length || 0} files
        </Badge>
    );
}

// ── Metadata ─────────────────────────────────────────────────────────

/** Created By / Created rows. */
export function TestCaseMetadata({ testcase, users }: { testcase: TestCase; users?: AssignedUser[] }) {
    return (
        <>
            <MetaRow icon={User} label="Created By">
                <MetaCreator
                    users={users}
                    id={testcase.created_by}
                    username={testcase.created_by_username}
                    fullName={testcase.created_by_full_name}
                />
            </MetaRow>
            <MetaRow icon={Clock} label="Created"><MetaDate value={testcase.created_at} /></MetaRow>
        </>
    );
}

// ── Discussion ───────────────────────────────────────────────────────

/** Peer-review comments (anchored + general threads). */
export function TestCaseDiscussion({ testcase, users }: { testcase: TestCase; users?: AssignedUser[] }) {
    const { user } = useAuthStore();
    return (
        <DiscussionSection
            engagementId={testcase.engagement_id}
            resourceType="testcase"
            resourceId={testcase.id}
            currentUserId={user?.id}
            users={users}
            title="Peer-review comments"
        />
    );
}
