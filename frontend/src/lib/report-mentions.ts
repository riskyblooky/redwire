/**
 * Finding and figure mentions in report text (docs/report-engine-weasyprint.md 7.3).
 *
 * A mention is stored in the markdown as a link, `[F03](rw:finding/<id>)` or
 * `[Figure](rw:figure/<evidence id>)`: the editor shows it as a link whose
 * text is the label at the time it was inserted, and the report always
 * prints the finding's current reference (its frozen number once a report
 * holding it was issued). The backend resolves them
 * (backend/utils/reports/xrefs.py); here we only insert them and let the
 * editor's Link extension keep them (it drops hrefs with schemes it doesn't
 * know, so `rw:` mentions are allowed explicitly, in exactly these two forms).
 */
import type { Editor } from '@tiptap/core';

export type MentionKind = 'finding' | 'figure';

const UUID = '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}';

/** A mention href, and nothing else (no path, query or fragment). */
export const MENTION_HREF = new RegExp(`^rw:(finding|figure)/(${UUID})$`);

/** A mention in markdown, as the editor stores it. */
export const MENTION_MARKDOWN = new RegExp(`\\[((?:\\\\.|[^\\[\\]\\\\\\n])*)\\]\\(rw:(finding|figure)/(${UUID})\\)`, 'g');

export function mentionHref(kind: MentionKind, id: string): string {
    return `rw:${kind}/${id}`;
}

export function isMentionHref(url: string | null | undefined): boolean {
    return !!url && MENTION_HREF.test(url);
}

/** The Link extension's `isAllowedUri`: its own check, plus our mentions. */
export function allowLinkUri(url: string, ctx: { defaultValidate: (url: string) => boolean }): boolean {
    return isMentionHref(url) || ctx.defaultValidate(url);
}

/** A template or report variable name: "engagement.name" and "report.date"
 *  look like domains (.name, .date are TLDs), so typing `{{ engagement.name }}`
 *  must not turn the name into a link. */
const VARIABLE_NAME = /^(?:https?:\/\/)?(?:asset|client|counts|engagement|marking|operator|report)(?:\.[a-z_]+){1,3}\/?$/;

/** The Link extension's `shouldAutoLink`: everything but variable names. */
export function shouldAutoLink(url: string): boolean {
    return !VARIABLE_NAME.test(url);
}

/** The mentions in a markdown text, in order. */
export function parseMentions(markdown: string): { kind: MentionKind; id: string; label: string }[] {
    return [...(markdown || '').matchAll(MENTION_MARKDOWN)].map(m => ({
        kind: m[2] as MentionKind, id: m[3].toLowerCase(), label: m[1].replace(/\\(.)/g, '$1'),
    }));
}

/** A mention as editor content: the label as a link to the target, then a
 *  space outside the link so typing carries on as plain text. */
export function mentionContent(kind: MentionKind, id: string, label: string) {
    return [
        { type: 'text', text: label, marks: [{ type: 'link', attrs: { href: mentionHref(kind, id) } }] },
        { type: 'text', text: ' ' },
    ];
}

export function insertMention(editor: Editor, kind: MentionKind, id: string, label: string): boolean {
    return editor.chain().focus().insertContent(mentionContent(kind, id, label)).run();
}

/** A report variable as typed in text. */
export function variableToken(name: string): string {
    return `{{ ${name} }}`;
}

export function insertVariable(editor: Editor, name: string): boolean {
    return editor.chain().focus().insertContent(variableToken(name)).run();
}

/** The label a finding mention is inserted with: its reference in the report,
 *  else a note that it is not in it (the report prints that too). */
export function findingMentionLabel(ref: string | null | undefined): string {
    return ref || '[finding not in this report]';
}
