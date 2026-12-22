/**
 * Report text mentions and variables in the editor (docs/report-engine-weasyprint.md
 * 7.3, 9.4): a mention survives TipTap ↔ markdown, the Link extension keeps
 * exactly the two rw: forms, a variable token is stored as typed, and
 * linking / detaching a library item.
 *
 * Vitest runs without a DOM, so the editor here is headless (no view) and
 * takes content as JSON (a string would go through the DOM parser): it
 * serialises its document to markdown with tiptap-markdown, and the markdown
 * → HTML step is markdown-it's; the HTML → document step (which needs a DOM)
 * is covered through the Link mark's own parse rule.
 */
import { describe, expect, it } from 'vitest';
import { Editor } from '@tiptap/core';
import StarterKit from '@tiptap/starter-kit';
import Link from '@tiptap/extension-link';
import { Markdown } from 'tiptap-markdown';
import MarkdownIt from 'markdown-it';
import {
    allowLinkUri, isMentionHref, mentionContent, mentionHref, parseMentions, shouldAutoLink, variableToken,
} from '@/lib/report-mentions';
import { detachFromLibrary, linkToLibrary, type LocalSection } from '@/lib/report-sections';

const FID = '3f2b8c1e-9a4d-4e7b-8c21-5d6e7f809a1b';
const EID = '0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d';

type Inline = { type: 'text'; text: string; marks?: { type: string; attrs?: Record<string, unknown> }[] };

function editor(text: string | Inline[] = 'See ') {
    const inline: Inline[] = typeof text === 'string' ? [{ type: 'text', text }] : text;
    return new Editor({
        element: null,
        extensions: [
            StarterKit.configure({ link: false }),
            // As the app's editor configures it (components/ui/tiptap-editor.tsx).
            Link.extend({ inclusive: false }).configure({ openOnClick: false, isAllowedUri: allowLinkUri }),
            Markdown,
        ],
        content: { type: 'doc', content: [{ type: 'paragraph', content: inline }] },
    });
}

const markdownOf = (ed: Editor) => (ed.storage as unknown as { markdown: { getMarkdown(): string } }).markdown.getMarkdown();

/** The Link mark's parse rule on an <a href=…> (what loading HTML into the editor runs). */
function linkParse(ed: Editor, href: string) {
    const rule = ed.schema.marks.link.spec.parseDOM![0];
    const el = { getAttribute: (n: string) => (n === 'href' ? href : null) } as unknown as HTMLElement;
    return (rule.getAttrs as (el: HTMLElement) => false | Record<string, unknown> | null)(el);
}

describe('mention hrefs', () => {
    it('accepts the two forms only', () => {
        expect(isMentionHref(mentionHref('finding', FID))).toBe(true);
        expect(isMentionHref(mentionHref('figure', EID))).toBe(true);
        for (const bad of [
            `rw:finding/${FID}?x=1`, `rw:finding/${FID}/../x`, `rw:other/${FID}`, 'rw:finding/not-a-uuid',
            `RW:finding/${FID}`, ` rw:finding/${FID}`, 'rw:javascript:alert(1)', 'javascript:alert(1)',
        ]) expect(isMentionHref(bad), bad).toBe(false);
    });

    it('the Link extension keeps mentions and still refuses javascript:', () => {
        const ed = editor();
        expect(linkParse(ed, mentionHref('finding', FID))).not.toBe(false);
        expect(linkParse(ed, `rw:other/${FID}`)).toBe(false);
        expect(linkParse(ed, 'javascript:alert(1)')).toBe(false);
        expect(linkParse(ed, 'https://example.com')).not.toBe(false);
        ed.destroy();
    });
});

describe('mention round trip', () => {
    it('editor → markdown stores the rw: link', () => {
        const ed = editor();
        ed.commands.insertContentAt(ed.state.doc.content.size - 1, mentionContent('finding', FID, 'F03'));
        ed.commands.insertContentAt(ed.state.doc.content.size - 1, { type: 'text', text: 'and ' });
        ed.commands.insertContentAt(ed.state.doc.content.size - 1, mentionContent('figure', EID, '“Login page” (F03)'));
        const md = markdownOf(ed);
        expect(md).toContain(`[F03](rw:finding/${FID})`);
        expect(md).toContain(`(rw:figure/${EID})`);
        expect(parseMentions(md)).toEqual([
            { kind: 'finding', id: FID, label: 'F03' },
            { kind: 'figure', id: EID, label: '“Login page” (F03)' },
        ]);
        ed.destroy();
    });

    it('markdown → HTML keeps the href for the editor to load', () => {
        // tiptap-markdown's own markdown-it settings (html on, linkify off).
        const html = new MarkdownIt({ html: true }).render(`See [F03](rw:finding/${FID}) now.`);
        expect(html).toContain(`<a href="rw:finding/${FID}">F03</a>`);
    });

    it('a stored mention reloads and serialises back unchanged', () => {
        const href = mentionHref('finding', FID);
        // What the HTML parse builds from <a href=…>F03</a>, once the rule allows it.
        const ed = editor([
            { type: 'text', text: 'See ' },
            { type: 'text', text: 'F03', marks: [{ type: 'link', attrs: { href } }] },
            { type: 'text', text: ' now.' },
        ]);
        expect(linkParse(ed, href)).not.toBe(false);
        expect(markdownOf(ed)).toBe(`See [F03](rw:finding/${FID}) now.`);
        ed.destroy();
    });
});

describe('variables', () => {
    it('a variable token is stored as typed', () => {
        const ed = editor('Findings: ');
        ed.commands.insertContentAt(ed.state.doc.content.size - 1, { type: 'text', text: variableToken('counts.testcases.total') });
        expect(markdownOf(ed)).toBe('Findings: {{ counts.testcases.total }}');
        ed.destroy();
    });
});

describe('autolink', () => {
    it('leaves variable names alone and still links real addresses', () => {
        for (const v of ['engagement.name', 'report.date', 'client.name', 'counts.testcases.total', 'http://engagement.name'])
            expect(shouldAutoLink(v), v).toBe(false);
        for (const u of ['example.com', 'https://redwire.example/report', 'www.engagement.name.org'])
            expect(shouldAutoLink(u), u).toBe(true);
    });
});

describe('library link and detach', () => {
    const block: LocalSection = {
        localId: 'l1', id: 's1', block_type: 'text', title: 'Method', content: 'Our own words', options: null,
        content_ref_id: null,
    };

    it('linking drops the block text, detaching copies the item text and clears the link', () => {
        const linked = linkToLibrary(block, 'item-1');
        expect(linked).toMatchObject({ content_ref_id: 'item-1', content: '', id: 's1', title: 'Method' });
        const detached = detachFromLibrary(linked, 'The library text {{ engagement.name }}');
        expect(detached).toMatchObject({ content_ref_id: null, content: 'The library text {{ engagement.name }}', id: 's1' });
        expect(block.content).toBe('Our own words');          // not mutated
    });
});
