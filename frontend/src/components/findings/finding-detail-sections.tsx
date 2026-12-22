'use client';

/**
 * Presentational pieces shared by the finding detail page and the finding
 * detail sheet (see `use-finding-detail.tsx` for the pattern). Each renders
 * content only; the views wrap them in a Card section or a CollapsibleSection.
 * `compact` is the sheet's denser sizing.
 */

import { useState, type MouseEvent, type ReactNode } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import {
    CheckCircle2, Check, Clock, Copy, ExternalLink, Key, Link2, Lock, Plus, Radar, Server, Shield,
    Sparkles, CheckSquare, StickyNote, User,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Progress } from '@/components/ui/progress';
import { InlineMarkdownField } from '@/components/ui/inline/inline-markdown-field';
import { InlineSelectField, type InlineSelectOption } from '@/components/ui/inline/inline-select-field';
import { InlineComboboxField, type InlineComboboxOption } from '@/components/ui/inline/inline-combobox-field';
import { InlineTagsField } from '@/components/ui/inline/inline-tags-field';
import { InlineTextField } from '@/components/ui/inline/inline-text-field';
import { InlineCvssField } from '@/components/ui/inline/inline-cvss-field';
import { TechniquePicker } from '@/components/ui/technique-picker';
import { ScoreModelPolicyBadge } from '@/components/findings/score-model-policy-badge';
import { EvidenceUpload } from '@/components/findings/evidence-upload';
import { EvidenceCard } from '@/components/findings/evidence-card';
import { EntityClassificationField } from '@/components/marking/entity-classification-field';
import { MetaCreator, MetaDate, MetaRow } from '@/components/engagements/detail-sheet-parts';
import { CleanupDetailModal } from '@/components/engagements/cleanup-detail-modal';
import { IntelDetailDialog } from '@/components/intel/intel-detail-dialog';
import DiscussionSection from '@/components/discussions/discussion-section';
import { useTags, type Finding } from '@/lib/hooks/use-findings';
import { useEngagementMarkingProfile } from '@/lib/hooks/use-marking-profiles';
import { useConfigurableTypes, useTypeColor } from '@/lib/hooks/use-configurable-types';
import type { IntelItem } from '@/lib/hooks/use-intel';
import type { InfraItem } from '@/lib/hooks/use-infra';
import type { AssignedUser } from '@/lib/hooks/use-engagements';
import type { CleanupArtifact } from '@/lib/hooks/use-cleanup-artifacts';
import { useAuthStore } from '@/stores/auth-store';
import { buildFindingContext } from '@/lib/ai-entity-context';
import { TECHNIQUE_MAP } from '@/lib/attack-data';
import { SEVERITY_BADGE } from '@/lib/severity';
import { TYPE_FALLBACK_HEX } from '@/lib/type-style';
import { cn } from '@/lib/utils';
import { activate } from '@/lib/a11y';
import { findingAssets, type FindingAsset, type SaveFindingField } from './use-finding-detail';

// ── Header fields ────────────────────────────────────────────────────

const SEVERITY_OPTIONS: InlineSelectOption[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']
    .map((s) => ({ value: s, label: s, badgeClass: SEVERITY_BADGE[s] }));

interface FieldProps {
    finding: Finding;
    canEdit: boolean;
    saveField: SaveFindingField;
}

export function FindingTitleField({ finding, canEdit, saveField, className }: FieldProps & { className: string }) {
    return (
        <InlineTextField
            value={finding.title}
            canEdit={canEdit}
            onSave={(v) => saveField({ title: v })}
            className={className}
            placeholder="Finding title"
        />
    );
}

export function FindingSeverityField({ finding, canEdit, saveField, compact }: FieldProps & { compact?: boolean }) {
    return (
        <InlineSelectField
            value={finding.severity}
            options={SEVERITY_OPTIONS}
            canEdit={canEdit}
            onSave={(v) => saveField({ severity: v })}
            renderRead={(_opt, val) => (
                <Badge className={cn('px-2 py-0.5', compact && 'text-[10px] font-bold uppercase border', SEVERITY_BADGE[val] || SEVERITY_BADGE.INFO)}>{val}</Badge>
            )}
        />
    );
}

/** Hidden for read-only viewers when the finding has no category. */
export function FindingCategoryField({ finding, canEdit, saveField }: FieldProps) {
    const { data: findingTypes = [] } = useConfigurableTypes('finding');
    if (!finding.category && !canEdit) return null;
    const options: InlineComboboxOption[] = findingTypes.map((t) => ({ value: t.name, label: t.name, color: t.color }));
    return (
        <InlineComboboxField
            value={finding.category || ''}
            options={options}
            canEdit={canEdit}
            onSave={(v) => saveField({ category: v })}
            placeholder="Search categories…"
            emptyLabel="no category"
        />
    );
}

export function FindingTagsField({ finding, canEdit, saveField }: FieldProps) {
    const { data: allTags = [] } = useTags('finding');
    return (
        <InlineTagsField
            tags={finding.tags}
            allTags={allTags}
            selectedIds={(finding.tags || []).map((t) => t.id)}
            canEdit={canEdit}
            onSave={(ids) => saveField({ tag_ids: ids })}
        />
    );
}

// ── Narrative (markdown) fields ──────────────────────────────────────

export type FindingNarrativeField = 'description' | 'impact' | 'steps_to_reproduce' | 'technical_details' | 'mitigations'
    | 'fix_verification' | 'references';

const NARRATIVE_EMPTY_TEXT: Record<FindingNarrativeField, string> = {
    description: 'Double-click to add a description…',
    impact: 'Double-click to add potential impact…',
    steps_to_reproduce: 'Double-click to add reproduction steps…',
    technical_details: 'Double-click to add technical details…',
    mitigations: 'Double-click to add remediation guidance…',
    fix_verification: 'Double-click to add how to confirm the fix (the check that shows it is gone)…',
    references: 'Double-click to add external references…',
};

/** One annotatable, AI-assisted markdown field of the finding. */
export function FindingMarkdownField({ finding, field, canEdit, saveField, previewWrapperClassName, emptyText }: FieldProps & {
    field: FindingNarrativeField;
    previewWrapperClassName: string;
    emptyText?: string;
}) {
    return (
        <InlineMarkdownField
            value={finding[field] || ''}
            canEdit={canEdit}
            onSave={(v) => saveField({ [field]: v })}
            annotatable
            resourceType="finding"
            resourceId={finding.id}
            field={field}
            engagementId={finding.engagement_id}
            fieldContext={{ resourceType: 'finding', fieldName: field, entityContext: buildFindingContext(finding), draft: { resourceType: 'finding', field, resourceId: finding.id } }}
            previewWrapperClassName={previewWrapperClassName}
            emptyText={emptyText ?? NARRATIVE_EMPTY_TEXT[field]}
        />
    );
}

// ── Score panel ──────────────────────────────────────────────────────

/** The score widget; double-click opens the scoring calculator for editors.
 *  The page shows the policy badge inside it, the sheet in its header. */
export function FindingScorePanel({ finding, canEdit, saveField, scoreModelLabel, compact }: FieldProps & {
    scoreModelLabel: string;
    compact?: boolean;
}) {
    const [copied, setCopied] = useState(false);
    const score = finding.cvss_score || 0;
    const copyVector = async (e: MouseEvent, vector: string) => {
        e.stopPropagation();
        try {
            await navigator.clipboard.writeText(vector);
            setCopied(true);
            toast.success('CVSS vector copied');
            setTimeout(() => setCopied(false), 1500);
        } catch {
            toast.error('Failed to copy');
        }
    };
    return (
        <InlineCvssField
            vector={finding.cvss_vector}
            scoreModel={finding.score_model}
            scoreInputs={finding.score_inputs}
            engagementId={finding.engagement_id}
            canEdit={canEdit}
            onSave={(r) => saveField({ cvss_score: r.score ?? null, cvss_vector: r.vector ?? null, severity: r.severity, score_model: r.model_id, score_inputs: r.inputs })}
        >
            <div className={cn('flex flex-col items-center justify-center bg-slate-950/50 rounded-2xl border border-slate-800/50 shadow-inner', compact ? 'p-4' : 'p-6')}>
                <span className={cn('font-black italic tracking-tighter cursor-default text-center',
                    compact ? 'text-4xl' : 'text-5xl transition-all hover:scale-110',
                    finding.score_outcome && (compact ? 'text-2xl not-italic' : 'text-3xl not-italic'),
                    score >= 9 ? cn('text-red-600', !compact && 'drop-shadow-[0_0_10px_rgba(220,38,38,0.3)]') :
                        score >= 7 ? cn('text-orange-500', !compact && 'drop-shadow-[0_0_10px_rgba(249,115,22,0.3)]') :
                            score >= 4 ? 'text-amber-500' : 'text-blue-500'
                )}>
                    {finding.score_outcome ?? (finding.cvss_score?.toFixed(1) || '0.0')}
                </span>
                <span className={cn('text-[9px] text-slate-500 font-black uppercase tracking-widest', compact ? 'mt-1' : 'mt-2')}>{scoreModelLabel}</span>
                {!compact && <ScoreModelPolicyBadge finding={finding} className="mt-2" />}
                {finding.cvss_vector && (
                    <button
                        type="button"
                        onClick={(e) => copyVector(e, finding.cvss_vector!)}
                        title="Click to copy"
                        className="mt-3 group w-full flex items-center justify-center gap-2 text-xs text-slate-300 font-mono bg-slate-950 px-3 py-2 rounded border border-slate-800/50 hover:border-primary/40 hover:bg-slate-950/80 transition-colors break-all leading-snug"
                    >
                        <span className="flex-1 text-center">{finding.cvss_vector}</span>
                        {copied
                            ? <Check className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                            : <Copy className="h-3.5 w-3.5 text-slate-500 group-hover:text-primary shrink-0 transition-colors" />}
                    </button>
                )}
            </div>
        </InlineCvssField>
    );
}

// ── Affected targets ─────────────────────────────────────────────────

function remediationProgress(finding: Finding) {
    const assets = findingAssets(finding);
    const done = assets.filter((a) => a.remediated).length;
    const pct = assets.length > 0 ? Math.round((done / assets.length) * 100) : 0;
    return { assets, done, total: assets.length, pct };
}

/** "n/m remediated" — the views put it in their section header. */
export function FindingRemediationCount({ finding }: { finding: Finding }) {
    const { done, total, pct } = remediationProgress(finding);
    if (total === 0) return null;
    return (
        <span className={cn(
            'text-[10px] font-bold tabular-nums',
            pct === 100 ? 'text-green-400' : pct > 0 ? 'text-amber-400' : 'text-slate-500'
        )}>
            {done}/{total} remediated
        </span>
    );
}

/** Progress bar + one row per affected asset with its remediation checkbox. */
export function FindingAffectedTargets({ finding, canEdit, onToggle, onNavigate, linkQuery = `?engagementId=${finding.engagement_id}&tab=findings` }: {
    finding: Finding;
    canEdit: boolean;
    onToggle: (assetId: string, remediated: boolean) => void;
    /** Called when an asset link is followed (the sheet closes itself). */
    onNavigate?: () => void;
    /** Return query for the asset links: the engagement tab Back leads to. */
    linkQuery?: string;
}) {
    const assetTypeColor = useTypeColor('asset');
    const { assets, done, total, pct } = remediationProgress(finding);
    return (
        <>
            {total > 0 && (
                <Progress
                    value={pct}
                    className={cn('h-1.5 bg-slate-800 mb-3', done === total && '[&>div]:bg-green-500')}
                />
            )}
            <div className="space-y-2">
                {total > 0 ? assets.map((asset) => (
                    <AffectedAssetRow key={asset.id} asset={asset} canEdit={canEdit} onToggle={onToggle} onNavigate={onNavigate} linkQuery={linkQuery} typeColor={assetTypeColor(asset.asset_type)} />
                )) : (
                    <div className="text-[10px] text-slate-500 italic p-3 text-center border border-dashed border-slate-800 rounded-lg">
                        No specific assets linked
                    </div>
                )}
            </div>
        </>
    );
}

function AffectedAssetRow({ asset, canEdit, onToggle, onNavigate, linkQuery, typeColor }: {
    asset: FindingAsset;
    canEdit: boolean;
    onToggle: (assetId: string, remediated: boolean) => void;
    onNavigate?: () => void;
    linkQuery: string;
    typeColor: string | undefined;
}) {
    const selectedPorts = asset.port_ids && asset.ports
        ? asset.ports.filter((p) => asset.port_ids!.includes(p.id))
        : [];
    return (
        <div className="space-y-1">
            <div className={cn(
                'flex items-center gap-2 p-2 rounded-lg border transition-all',
                asset.remediated ? 'bg-green-500/5 border-green-500/20' : 'bg-slate-950/40 border-slate-800/60'
            )}>
                <Checkbox
                    checked={asset.remediated}
                    onCheckedChange={(checked) => onToggle(asset.id, checked === true)}
                    className={cn('shrink-0', asset.remediated && 'data-[state=checked]:bg-green-500 data-[state=checked]:border-green-500')}
                    disabled={!canEdit}
                />
                <Link href={`/assets/${asset.id}${linkQuery}`} className="flex-1 min-w-0 group" onClick={(e) => { e.stopPropagation(); onNavigate?.(); }}>
                    <div className="flex items-center justify-between gap-2">
                        <span className={cn(
                            'text-xs font-bold truncate group-hover:text-primary transition-colors',
                            asset.remediated ? 'text-green-300 line-through opacity-70' : 'text-white'
                        )} title={asset.name}>{asset.name}</span>
                        <Badge variant="outline" className="text-[8px] px-1 py-0 h-4 border-none uppercase shrink-0" style={{ color: typeColor || TYPE_FALLBACK_HEX }}>
                            {asset.asset_type}
                        </Badge>
                    </div>
                    {asset.identifier && <span className="text-[9px] text-slate-500 font-mono mt-0.5 block truncate">{asset.identifier}</span>}
                </Link>
                {asset.remediated && <CheckCircle2 className="h-3.5 w-3.5 text-green-500 shrink-0" />}
            </div>
            {selectedPorts.length > 0 && (
                <div className="ml-8 flex flex-wrap gap-1">
                    {selectedPorts.map((port) => (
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
    );
}

// ── ATT&CK techniques ────────────────────────────────────────────────

/** Picker for editors, read-only badges otherwise. */
export function FindingTechniques({ finding, canEdit, onChange }: {
    finding: Finding;
    canEdit: boolean;
    onChange: (ids: string[]) => void;
}) {
    if (canEdit) {
        return (
            <TechniquePicker
                value={finding.attack_technique_ids || []}
                onChange={onChange}
                placeholder="Map ATT&CK techniques…"
            />
        );
    }
    return (
        <div className="flex flex-wrap gap-1.5">
            {(finding.attack_technique_ids || []).map((tid) => {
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
export function FindingClassification({ finding, onChange, heading, className }: {
    finding: Finding;
    onChange: (level: string | null, suffix: string | null) => void;
    heading?: ReactNode;
    className?: string;
}) {
    const profile = useEngagementMarkingProfile(finding.engagement_id);
    if (!profile) return null;
    return (
        <div className={className}>
            {heading}
            <EntityClassificationField
                engagementId={finding.engagement_id}
                level={finding.classification_level || null}
                suffix={finding.classification_suffix || null}
                inheritLabel="Inherit (engagement default)"
                label=""
                onChange={onChange}
            />
        </div>
    );
}

// ── Linked resources ─────────────────────────────────────────────────

/** The "+ Link" button the views put in the Linked Resources header. */
export function FindingLinkButton({ onClick }: { onClick: () => void }) {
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

/** One row per linked resource — the coloured icon carries the type. Owns the
 *  cleanup-artifact and intel detail dialogs its rows open. */
export function FindingLinkedResources({ finding, engagementId, intelItems, infraItems, notes, showAssets, linkQuery = `?engagementId=${engagementId}&tab=findings`, onNavigate }: {
    finding: Finding;
    engagementId: string;
    intelItems: IntelItem[];
    infraItems: InfraItem[];
    /** Linked notes as rows here (the sheet shows them in their own block). */
    notes?: { id: string; title: string }[];
    /** Also list the affected assets (the sheet does). */
    showAssets?: boolean;
    /** Appended to asset / test-case links (the sheet's return context). */
    linkQuery?: string;
    /** Called when a row navigates away (the sheet closes itself). */
    onNavigate?: () => void;
}) {
    const [viewCleanup, setViewCleanup] = useState<NonNullable<Finding['cleanup_artifacts']>[number] | null>(null);
    const [intelDetailId, setIntelDetailId] = useState<string | null>(null);
    const assets = showAssets ? findingAssets(finding) : [];
    const testcases = finding.testcases ?? [];
    const vaultItems = finding.vault_items ?? [];
    const cleanups = finding.cleanup_artifacts ?? [];
    const noteRows = notes ?? [];
    const total = assets.length + testcases.length + vaultItems.length + cleanups.length + noteRows.length + intelItems.length + infraItems.length;

    return (
        <>
            {total > 0 ? (
                <div className="space-y-1.5 max-h-72 overflow-y-auto">
                    {assets.map((asset) => (
                        <Link key={asset.id} href={`/assets/${asset.id}${linkQuery}`} onClick={onNavigate} className={cn(ROW, 'hover:border-cyan-500/30 group')}>
                            <Server className="h-3.5 w-3.5 text-cyan-400 shrink-0" />
                            <span className="text-xs font-medium text-white group-hover:text-cyan-300 truncate" title={asset.name}>{asset.name}</span>
                            {asset.identifier && <span className="text-[10px] text-slate-500 font-mono truncate ml-auto shrink-0">{asset.identifier}</span>}
                        </Link>
                    ))}
                    {testcases.map((tc) => {
                        const t = tc as typeof tc & { is_executed?: boolean; is_successful?: boolean };
                        return (
                            <Link key={tc.id} href={`/testcases/${tc.id}${linkQuery}`} onClick={onNavigate} className={cn(ROW, 'justify-between hover:border-emerald-500/30 group')}>
                                <div className="flex items-center gap-2 min-w-0">
                                    <CheckSquare className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                                    <span className="text-xs font-medium text-white group-hover:text-emerald-300 truncate" title={tc.title}>{tc.title}</span>
                                </div>
                                <Badge variant="outline" className={cn(
                                    'text-[8px] px-1 py-0 h-4 border-none uppercase font-bold shrink-0',
                                    t.is_executed
                                        ? (t.is_successful ? 'bg-green-500/10 text-green-400' : 'bg-red-500/10 text-red-400')
                                        : 'bg-slate-500/10 text-slate-400'
                                )}>
                                    {t.is_executed ? (t.is_successful ? 'Pass' : 'Fail') : 'Pending'}
                                </Badge>
                            </Link>
                        );
                    })}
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
                                'text-[8px] px-1 py-0 h-4 border-none uppercase font-bold shrink-0',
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

export function FindingEvidenceList({ finding, canEdit, compact, className }: {
    finding: Finding;
    canEdit: boolean;
    compact?: boolean;
    className?: string;
}) {
    const evidence = finding.evidence ?? [];
    return (
        <div className={className}>
            {canEdit && <EvidenceUpload findingId={finding.id} />}
            {evidence.length > 0 ? (
                <div className="space-y-3">
                    {evidence.map((ev) => (
                        <EvidenceCard key={ev.id} evidence={ev} findingId={finding.id} />
                    ))}
                </div>
            ) : (
                <div className={cn('text-center text-slate-500 border border-dashed border-slate-800 rounded-xl bg-slate-950/20', compact ? 'py-6' : 'py-8')}>
                    <Plus className={cn('mx-auto opacity-20', compact ? 'h-6 w-6 mb-1.5' : 'h-8 w-8 mb-2')} />
                    <p className="text-xs">No evidence attached</p>
                </div>
            )}
        </div>
    );
}

/** "n files" badge for the Evidence section header. */
export function FindingEvidenceCount({ finding }: { finding: Finding }) {
    return (
        <Badge variant="outline" className="bg-primary/10 text-primary border-none px-1.5 h-5 text-[10px]">
            {finding.evidence?.length || 0} files
        </Badge>
    );
}

// ── Metadata ─────────────────────────────────────────────────────────

/** Reporter / Created / Updated rows. */
export function FindingMetadata({ finding, users }: { finding: Finding; users?: AssignedUser[] }) {
    return (
        <>
            <MetaRow icon={User} label="Reporter">
                <MetaCreator
                    users={users}
                    id={finding.created_by}
                    username={finding.created_by_username}
                    fullName={finding.created_by_full_name}
                    avatarUser={{ id: finding.created_by, username: finding.created_by_username || finding.created_by, profile_photo: finding.created_by_profile_photo }}
                />
            </MetaRow>
            <MetaRow icon={Clock} label="Created"><MetaDate value={finding.created_at} /></MetaRow>
            {finding.updated_at && (
                <MetaRow icon={Clock} label="Updated"><MetaDate value={finding.updated_at} /></MetaRow>
            )}
        </>
    );
}

// ── Discussions ──────────────────────────────────────────────────────

/** Peer-review comments + remediation threads. */
export function FindingDiscussions({ finding, users }: { finding: Finding; users?: AssignedUser[] }) {
    const { user } = useAuthStore();
    return (
        <>
            <DiscussionSection
                engagementId={finding.engagement_id}
                resourceType="finding"
                resourceId={finding.id}
                currentUserId={user?.id}
                users={users}
                title="Peer-review comments"
            />
            <DiscussionSection
                engagementId={finding.engagement_id}
                resourceType="finding_remediation"
                resourceId={finding.id}
                currentUserId={user?.id}
                users={users}
                title="Remediation Threads"
                description="Track remediation progress and coordinate fixes with your team"
            />
        </>
    );
}
