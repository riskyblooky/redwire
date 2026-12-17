import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// A Radix menu item that opens a Dialog / AlertDialog / Sheet / confirm
// synchronously leaves `pointer-events: none` on <body> once the dialog
// closes, and the page stops taking clicks. Such handlers must go through
// `afterMenuClose` (lib/after-menu-close.ts); RowActionsMenu defers on its own.
//
// Static check: every <DropdownMenuItem> / <ContextMenuItem> whose onClick /
// onSelect looks like it opens something (sets an *Open / *Dialog / *Target
// state, calls confirm(), or an on/handle Delete / Edit / Rename / Link /
// Create / Move / Reset / Toggle* callback) must mention afterMenuClose.
// Navigation, editor commands and in-place toggles don't match.
const OPENS = /\bset\w*(Open|Dialog|Target|Editing)\w*\(|\bconfirm\(|\b(on|handle)(Delete|Edit|Rename|Link|Create|Add[A-Z]|Move|Reset|Toggle|Apply|Export)\w*|\bopen[A-Z]\w*\(/;

/** The opening tag starting at `start`: up to the first `>` outside braces that isn't `=>`. */
function openingTag(s: string, start: number): string {
    let depth = 0;
    for (let i = start; i < s.length; i++) {
        const c = s[i];
        if (c === '{') depth++;
        else if (c === '}') depth--;
        else if (c === '>' && depth === 0 && s[i - 1] !== '=') return s.slice(start, i + 1);
    }
    return s.slice(start);
}

/** The `{...}` value of each onClick / onSelect attribute in a tag. */
function handlers(tag: string): string[] {
    const out: string[] = [];
    for (const m of tag.matchAll(/\bon(Click|Select)=\{/g)) {
        let depth = 0;
        const from = m.index! + m[0].length - 1;
        for (let i = from; i < tag.length; i++) {
            if (tag[i] === '{') depth++;
            else if (tag[i] === '}' && --depth === 0) { out.push(tag.slice(from, i + 1)); break; }
        }
    }
    return out;
}

describe('menu items that open dialogs', () => {
    it('defer the action with afterMenuClose', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
                if (!name.endsWith('.tsx')) continue;
                const s = readFileSync(p, 'utf8');
                for (const m of s.matchAll(/<(DropdownMenuItem|ContextMenuItem)\b/g)) {
                    for (const h of handlers(openingTag(s, m.index!))) {
                        if (OPENS.test(h) && !h.includes('afterMenuClose')) {
                            bad.push(`${p.slice(root.length + 1)}:${s.slice(0, m.index).split('\n').length} ${h.slice(0, 80)}`);
                        }
                    }
                }
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });

    it('the check sees an undeferred dialog opener', () => {
        const tag = openingTag('<DropdownMenuItem className="x" onClick={(e) => { e.stopPropagation(); setLinkDialogOpen(true); }}>Link</DropdownMenuItem>', 0);
        const [h] = handlers(tag);
        expect(OPENS.test(h)).toBe(true);
        expect(OPENS.test('{() => router.push(`/x`)}')).toBe(false);
        expect(OPENS.test('{() => editor.chain().focus().toggleHeading({ level: 1 }).run()}')).toBe(false);
    });
});
