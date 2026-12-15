'use client';

/**
 * The "Defaults for new findings" card on the finding template editor:
 * severity, score (raw, or from a scoring model's calculator) and tags the
 * template picker pre-fills on a new finding. Everything is optional; unset
 * keeps the finding form's own defaults (Medium / 5.0 / no tags).
 */

import { useState } from 'react';
import { Calculator, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { ScoringCalculatorModal } from '@/components/findings/scoring-calculator-modal';
import { useScoringModels } from '@/lib/hooks/use-scoring';
import { useTags } from '@/lib/hooks/use-tags';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn } from '@/lib/utils';

export interface FindingTemplateDefaults {
    severity: string | null;
    cvss_score: number | null;
    cvss_vector: string | null;
    score_model: string | null;
    score_inputs: Record<string, unknown> | null;
    tag_ids: string[];
}

export const EMPTY_TEMPLATE_DEFAULTS: FindingTemplateDefaults = {
    severity: null, cvss_score: null, cvss_vector: null, score_model: null, score_inputs: null, tag_ids: [],
};

/** The defaults of a loaded template, in the card's shape. */
export function templateDefaultsOf(t: {
    default_severity?: string | null; default_cvss_score?: number | null; default_cvss_vector?: string | null;
    default_score_model?: string | null; default_score_inputs?: Record<string, unknown> | null; default_tag_ids?: string[] | null;
}): FindingTemplateDefaults {
    return {
        severity: t.default_severity ?? null,
        cvss_score: t.default_cvss_score ?? null,
        cvss_vector: t.default_cvss_vector ?? null,
        score_model: t.default_score_model ?? null,
        score_inputs: t.default_score_inputs ?? null,
        tag_ids: t.default_tag_ids ?? [],
    };
}

/** The card's value as the API's default_* fields (nulls clear on update). */
export function templateDefaultsPayload(d: FindingTemplateDefaults) {
    const scored = !!d.score_model && !!d.score_inputs;
    return {
        default_severity: d.severity,
        default_cvss_score: d.cvss_score,
        default_cvss_vector: d.cvss_vector?.trim() || null,
        default_score_model: scored ? d.score_model : null,
        default_score_inputs: scored ? d.score_inputs : null,
        default_tag_ids: d.tag_ids,
    };
}

const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'];

export function FindingTemplateDefaultsCard({ value, onChange }: {
    value: FindingTemplateDefaults;
    onChange: (next: FindingTemplateDefaults) => void;
}) {
    const { data: models = [] } = useScoringModels();
    const { data: tags = [] } = useTags('finding');
    const [modelId, setModelId] = useState<string>(value.score_model || 'cvss31');
    const [calcOpen, setCalcOpen] = useState(false);
    const set = (patch: Partial<FindingTemplateDefaults>) => onChange({ ...value, ...patch });
    // Setting severity / score / vector by hand drops calculator inputs (the
    // server would recompute all three from them).
    const manual = (patch: Partial<FindingTemplateDefaults>) => set({ ...patch, score_model: null, score_inputs: null });
    const toggleTag = (id: string) => set({
        tag_ids: value.tag_ids.includes(id) ? value.tag_ids.filter(t => t !== id) : [...value.tag_ids, id],
    });
    const isSet = !!(value.severity || value.cvss_score != null || value.cvss_vector || value.tag_ids.length);
    const modelLabel = models.find(m => m.id === value.score_model)?.label;

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardContent className="p-6 space-y-4">
                <div className="flex items-start justify-between gap-4">
                    <div>
                        <Label>Defaults for new findings</Label>
                        <p className="text-xs text-slate-500 mt-1">
                            Pre-filled when a finding is created from this template. Leave empty to keep the form&apos;s own defaults (Medium, 5.0, no tags).
                        </p>
                    </div>
                    {isSet && (
                        <Button type="button" variant="ghost" size="sm" className="text-slate-400 hover:text-white gap-1"
                            onClick={() => onChange(EMPTY_TEMPLATE_DEFAULTS)}>
                            <X className="h-3.5 w-3.5" /> Clear
                        </Button>
                    )}
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    <div className="space-y-2">
                        <Label htmlFor="default-severity" className="text-xs text-slate-400">Severity</Label>
                        <Select value={value.severity ?? 'none'}
                            onValueChange={v => manual({ severity: v === 'none' ? null : v })}>
                            <SelectTrigger id="default-severity" className={cn('bg-slate-800/50 border-slate-700',
                                value.severity && SEVERITY_BADGE[value.severity])}>
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="none">No default</SelectItem>
                                {SEVERITIES.map(s => <SelectItem key={s} value={s}>{s[0] + s.slice(1).toLowerCase()}</SelectItem>)}
                            </SelectContent>
                        </Select>
                    </div>
                    <div className="space-y-2">
                        <Label htmlFor="default-score" className="text-xs text-slate-400">Score</Label>
                        <Input id="default-score" type="number" step="0.1" min="0" max="10"
                            value={value.cvss_score ?? ''} placeholder="No default"
                            onChange={e => {
                                const n = e.target.value === '' ? null : Number(e.target.value);
                                manual({ cvss_score: n != null && !isNaN(n) ? Math.min(10, Math.max(0, n)) : null });
                            }}
                            className="bg-slate-800/50 border-slate-700 font-mono" />
                    </div>
                    <div className="space-y-2">
                        <Label className="text-xs text-slate-400">Scoring calculator</Label>
                        <div className="flex gap-2">
                            <Select value={modelId} onValueChange={setModelId}>
                                <SelectTrigger className="bg-slate-800/50 border-slate-700 text-xs" aria-label="Scoring model">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    {models.map(m => <SelectItem key={m.id} value={m.id}>{m.label}</SelectItem>)}
                                </SelectContent>
                            </Select>
                            <Button type="button" variant="outline" className="border-slate-700 gap-1 shrink-0"
                                onClick={() => setCalcOpen(true)}>
                                <Calculator className="h-4 w-4" /> Calc
                            </Button>
                        </div>
                    </div>
                </div>
                <div className="space-y-2">
                    <Label htmlFor="default-vector" className="text-xs text-slate-400">
                        Vector{modelLabel && value.score_inputs ? <span className="text-slate-500"> (from {modelLabel})</span> : null}
                    </Label>
                    <Input id="default-vector" value={value.cvss_vector ?? ''} placeholder="CVSS:3.1/AV:N/AC:L/..."
                        onChange={e => manual({ cvss_vector: e.target.value || null })}
                        className="bg-slate-800/50 border-slate-700 font-mono text-xs" />
                </div>
                <div className="space-y-2">
                    <Label className="text-xs text-slate-400">Tags</Label>
                    {tags.length === 0 ? (
                        <p className="text-xs text-slate-500">No finding tags exist yet.</p>
                    ) : (
                        <div className="flex flex-wrap gap-1.5">
                            {tags.map(t => {
                                const on = value.tag_ids.includes(t.id);
                                return (
                                    <button key={t.id} type="button" aria-pressed={on} onClick={() => toggleTag(t.id)}
                                        className={cn('h-7 px-2.5 rounded-md text-xs border transition-colors',
                                            on ? 'bg-primary/15 border-primary/40 text-primary'
                                                : 'bg-slate-800/40 border-slate-700 text-slate-400 hover:text-slate-200 hover:bg-slate-800')}>
                                        {t.name}
                                    </button>
                                );
                            })}
                        </div>
                    )}
                </div>
                <ScoringCalculatorModal open={calcOpen} onOpenChange={setCalcOpen} modelId={modelId}
                    initialInputs={value.score_model === modelId ? value.score_inputs : null}
                    onApply={r => set({
                        severity: r.severity, cvss_score: r.score, cvss_vector: r.vector,
                        score_model: r.model_id, score_inputs: r.inputs,
                    })} />
            </CardContent>
        </Card>
    );
}
