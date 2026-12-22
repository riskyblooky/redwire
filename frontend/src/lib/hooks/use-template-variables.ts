/**
 * Template variables ({{ engagement.name }}, {{ client.name }} …) in finding
 * / test case / runbook template text.
 *
 * The substitution rules live in ONE place, the backend
 * (backend/utils/template_variables.py): the new finding / test case pages
 * and the template editors' preview call the resolve endpoint, and runbook
 * apply resolves server side. The client only lists the variables and spots
 * tokens for highlighting; it never substitutes.
 */
import { useMutation, useQuery } from '@tanstack/react-query';
import api from '../api';

export interface TemplateVariable {
    name: string;
    group: string;
    description: string;
    example: string;
}

/** The template text fields the resolve takes (send only the ones you have). */
export interface TemplateTextFields {
    title?: string | null;
    description?: string | null;
    impact?: string | null;
    mitigations?: string | null;
    fix_verification?: string | null;
    references?: string | null;
    steps?: string | null;
    expected_result?: string | null;
}

export interface TemplateVariablesResolution {
    fields: Partial<Record<keyof TemplateTextFields, string | null>>;
    /** `{{ … }}` that are no variable: left as written. */
    unknown: string[];
    /** Variables with no value here (no asset picked, unset date…): left as written. */
    unavailable: string[];
}

/** The variable list (static per release). */
export function useTemplateVariables() {
    return useQuery({
        queryKey: ['template-variables'],
        queryFn: async () => (await api.get<TemplateVariable[]>('/template-variables')).data,
        staleTime: Infinity,
    });
}

export async function resolveTemplateVariables(
    engagementId: string, fields: TemplateTextFields, assetIds: string[] = [],
): Promise<TemplateVariablesResolution> {
    const { data } = await api.post<TemplateVariablesResolution>(
        `/engagements/${encodeURIComponent(engagementId)}/template-variables/resolve`,
        { ...fields, asset_ids: assetIds },
    );
    return data;
}

export function useResolveTemplateVariables() {
    return useMutation({
        mutationFn: ({ engagementId, fields, assetIds }: { engagementId: string; fields: TemplateTextFields; assetIds?: string[] }) =>
            resolveTemplateVariables(engagementId, fields, assetIds),
    });
}

/** `{{ … }}` tokens in text (display only: highlighting, the unknown list). */
export const TEMPLATE_TOKEN = /\{\{([^{}\n]{0,200})\}\}/g;

/** The name inside a token, as the backend matches it: the editor may store
 *  `_` as `\_`, and autolinks a typed dotted name (`[operator.name](http://operator.name)`). */
export function tokenName(inner: string): string {
    const name = inner.trim().replace(/\\_/g, '_');
    const m = /^\[([^[\]()]{1,100})\]\((?:https?:\/\/)?([^()\s]{1,120}?)\/?\)$/.exec(name);
    return m && m[1] === m[2] ? m[1] : name;
}

export const hasTemplateTokens = (text?: string | null) => !!text && /\{\{[^{}\n]{0,200}\}\}/.test(text);

/** The tokens in these texts that are no known variable. */
export function unknownTokens(texts: (string | null | undefined)[], known: Set<string>): string[] {
    const out = new Set<string>();
    for (const t of texts) {
        if (!t) continue;
        for (const m of t.matchAll(TEMPLATE_TOKEN)) {
            const name = tokenName(m[1]);
            if (!known.has(name)) out.add(name);
        }
    }
    return [...out];
}

/** A one-line summary of what was left as written, for a toast; null when all resolved. */
export function unresolvedSummary(r: Pick<TemplateVariablesResolution, 'unknown' | 'unavailable'>): string | null {
    const parts: string[] = [];
    if (r.unknown.length) parts.push(`unknown: ${r.unknown.map(n => `{{ ${n} }}`).join(', ')}`);
    if (r.unavailable.length) parts.push(`no value here: ${r.unavailable.map(n => `{{ ${n} }}`).join(', ')}`);
    return parts.length ? `Template variables left as written (${parts.join('; ')})` : null;
}
