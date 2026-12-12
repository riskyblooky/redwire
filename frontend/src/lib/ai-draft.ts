/**
 * Pure helpers for Draft with AI (POST /ai/draft): the request body, the
 * cleanup of the model's text, and how a draft lands in the field.
 */
import type { AiDraftTarget } from '@/lib/types';

/** How an accepted draft is applied: an empty field takes it (insert); a
 *  filled one is replaced or appended to. */
export type DraftApplyMode = 'insert' | 'replace' | 'append';

// Sentinel markers the backend wraps around untrusted data. They must never
// reach a field, but a weaker model can echo them into its answer.
const TOOL_DATA_BEGIN = '<<<REDWIRE_UNTRUSTED_TOOL_DATA_BEGIN>>>';
const TOOL_DATA_END = '<<<REDWIRE_UNTRUSTED_TOOL_DATA_END>>>';

/** Strip any data block the model echoed back so raw tool JSON or record
 *  context never lands in the editor: complete BEGIN…END spans, an unclosed
 *  BEGIN still streaming, and stray markers. */
export function sanitizeAiOutput(s: string): string {
    if (!s) return s;
    let out = s.replace(new RegExp(`${TOOL_DATA_BEGIN}[\\s\\S]*?${TOOL_DATA_END}`, 'g'), '');
    const begin = out.indexOf(TOOL_DATA_BEGIN);
    if (begin !== -1) out = out.slice(0, begin);
    return out.split(TOOL_DATA_END).join('');
}

/** A draft ready to insert: sanitized, unwrapped from a code fence the model
 *  put around the whole answer (```markdown … ```), and trimmed. A fence that
 *  is only part of the text is content and stays. */
export function cleanDraftOutput(s: string): string {
    const text = sanitizeAiOutput(s || '').trim();
    const m = /^```(?:markdown|md)?[ \t]*\n([\s\S]*?)\n?```$/i.exec(text);
    if (m && !m[1].includes('```')) return m[1].trim();
    return text;
}

/** True when the field holds nothing worth keeping. */
export function isBlankField(text: string | null | undefined): boolean {
    return !(text ?? '').trim();
}

/** The button's label: a first draft for an empty field, else a redraft. */
export function draftButtonLabel(empty: boolean): string {
    return empty ? 'Draft with AI' : 'Redraft';
}

/** The apply actions the preview offers for this field. */
export function draftApplyModes(current: string | null | undefined): DraftApplyMode[] {
    return isBlankField(current) ? ['insert'] : ['replace', 'append'];
}

/** The field's text after applying ``draft`` (for plain textareas; editors
 *  apply it through TipTap instead). */
export function applyDraftText(current: string | null | undefined, draft: string, mode: DraftApplyMode): string {
    const base = current ?? '';
    if (mode === 'append' && !isBlankField(base)) return `${base.trimEnd()}\n\n${draft}`;
    return draft;
}

/** Drop null, undefined and blank values, so the prompt carries only facts
 *  that are set. */
function compactContext(ctx?: AiDraftTarget['recordContext']): Record<string, string | number> | undefined {
    if (!ctx) return undefined;
    const out: Record<string, string | number> = {};
    for (const [k, v] of Object.entries(ctx)) {
        if (v === null || v === undefined) continue;
        if (typeof v === 'string' && !v.trim()) continue;
        out[k] = v;
    }
    return Object.keys(out).length ? out : undefined;
}

/** The POST /ai/draft body (schemas/ai.py DraftRequest). */
export function draftRequestBody(
    target: AiDraftTarget,
    { instruction, currentText }: { instruction?: string; currentText?: string },
): Record<string, unknown> {
    const body: Record<string, unknown> = { resource_type: target.resourceType, field: target.field };
    if (target.resourceId) body.resource_id = target.resourceId;
    if (target.engagementId) body.engagement_id = target.engagementId;
    if (target.sectionTitle?.trim()) body.section_title = target.sectionTitle.trim();
    const ctx = compactContext(target.recordContext);
    if (ctx) body.record_context = ctx;
    if (instruction?.trim()) body.instruction = instruction.trim();
    if (!isBlankField(currentText)) body.current_text = currentText;
    return body;
}
