/**
 * A finding template's defaults (severity, score, tags) against a finding
 * that already has values: what applying them would change. The edit page
 * offers each as a choice instead of overwriting (the new-finding page
 * applies them outright, see findings/new/page.tsx applyTemplate; the
 * scoring rules here are the same: a scored default brings its model and
 * inputs only when the engagement allows the model, else just the values).
 */
import type { PickerTemplate } from '@/lib/hooks/use-template-picker';

export interface FindingDefaultsState {
    severity: string;
    cvss_score: number | string;
    cvss_vector: string;
    score_model: string;
    score_inputs: Record<string, unknown> | null;
    tag_ids: string[];
}

export type ScorePatch = Pick<FindingDefaultsState, 'cvss_vector' | 'score_model' | 'score_inputs'> & { cvss_score: number };

export interface TemplateDefaultChanges {
    /** The template's severity, when it sets one that differs. */
    severity: { from: string; to: string } | null;
    /** The template's score, when it differs from the finding's. ``modelId``
     *  is set when its scoring inputs come along (then the server derives
     *  the severity from them). */
    score: {
        from: { score: number | null; vector: string };
        to: { score: number | null; vector: string };
        modelId: string | null;
        patch: ScorePatch;
    } | null;
    /** Template tags (that still exist) the finding doesn't have yet. */
    addTagIds: string[];
}

const num = (v: number | string | null | undefined): number | null => {
    if (v === '' || v == null) return null;
    const n = Number(v);
    return Number.isNaN(n) ? null : n;
};

const sameInputs = (a: Record<string, unknown> | null, b: Record<string, unknown> | null | undefined) =>
    JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

export function templateDefaultChanges(
    template: PickerTemplate, current: FindingDefaultsState,
    allowedModelIds: readonly string[], knownTagIds: readonly string[],
): TemplateDefaultChanges {
    const severity = template.default_severity && template.default_severity !== current.severity
        ? { from: current.severity, to: template.default_severity } : null;

    let score: TemplateDefaultChanges['score'] = null;
    const scored = !!(template.default_score_model && template.default_score_inputs
        && allowedModelIds.includes(template.default_score_model));
    const hasValues = template.default_cvss_score != null || !!template.default_cvss_vector;
    if (scored || hasValues) {
        const patch: ScorePatch = {
            cvss_score: template.default_cvss_score ?? num(current.cvss_score) ?? 0,
            cvss_vector: template.default_cvss_vector ?? (template.default_cvss_score != null ? '' : current.cvss_vector),
            score_model: scored ? template.default_score_model! : '',
            score_inputs: scored ? template.default_score_inputs! : null,
        };
        const fromScore = num(current.cvss_score);
        const toScore = num(patch.cvss_score);
        const differs = fromScore !== toScore || (current.cvss_vector || '') !== (patch.cvss_vector || '')
            || (scored && (current.score_model !== patch.score_model || !sameInputs(current.score_inputs, patch.score_inputs)));
        if (differs) {
            score = {
                from: { score: fromScore, vector: current.cvss_vector || '' },
                to: { score: toScore, vector: patch.cvss_vector || '' },
                modelId: scored ? patch.score_model : null,
                patch,
            };
        }
    }

    const known = new Set(knownTagIds);
    const have = new Set(current.tag_ids);
    const addTagIds = [...new Set((template.default_tag_ids ?? []).filter(t => known.has(t) && !have.has(t)))];

    return { severity, score, addTagIds };
}

export const hasTemplateDefaultChanges = (c: TemplateDefaultChanges) =>
    !!c.severity || !!c.score || c.addTagIds.length > 0;
