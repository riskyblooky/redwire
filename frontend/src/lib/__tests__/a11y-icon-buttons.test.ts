import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/** End of a JSX opening tag, skipping `>` inside `{...}` (arrow functions). */
function tagEnd(s: string, i: number): number {
    let depth = 0;
    for (let j = i; j < s.length; j++) {
        const c = s[j];
        if (c === '{') depth++;
        else if (c === '}') depth--;
        else if (c === '>' && depth === 0) return j;
    }
    return -1;
}

describe('icon-only buttons', () => {
    it('every <Button size="icon"> has an aria-label', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
                if (!name.endsWith('.tsx')) continue;
                const s = readFileSync(p, 'utf8');
                for (const m of s.matchAll(/<Button\b/g)) {
                    const end = tagEnd(s, m.index! + 7);
                    const tag = s.slice(m.index!, end + 1);
                    if (/size="icon/.test(tag) && !/aria-label=/.test(tag)) {
                        bad.push(`${p.slice(root.length + 1)}:${s.slice(0, m.index).split('\n').length}`);
                    }
                }
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });

    it('every button whose only content is a lucide icon (or a ternary of two) has an aria-label', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
                if (!name.endsWith('.tsx')) continue;
                const s = readFileSync(p, 'utf8');
                // Every lucide import (some files have more than one), plus the
                // busy-state Spinner that toggles with an icon (`{busy ? <Spinner/> : <Send/>}`).
                const imps = [...s.matchAll(/import\s*\{([^}]*)\}\s*from\s*['"]lucide-react['"]/g)];
                if (!imps.length) continue;
                const icons = new Set(imps.flatMap((imp) => imp[1].split(',').map((x) => x.trim().split(/\s+as\s+/).pop()!)).filter(Boolean));
                icons.add('Spinner');
                for (const m of s.matchAll(/<(Button|button)\b/g)) {
                    const end = tagEnd(s, m.index! + m[0].length);
                    const tag = s.slice(m.index!, end + 1);
                    if (tag.endsWith('/>') || /aria-label=/.test(tag)) continue;
                    const close = s.indexOf(`</${m[1]}>`, end);
                    const inner = s.slice(end + 1, close).replace(/\{\/\*[\s\S]*?\*\/\}/g, '').trim();
                    const only = inner.match(/^<([A-Z]\w*)\b[^<>]*\/>$/);
                    // `{cond ? <IconA .../> : <IconB .../>}` (a toggle) is icon-only too.
                    const either = inner.match(/^\{[^<]*?\?\s*<([A-Z]\w*)\b[^<>]*\/>\s*:\s*<([A-Z]\w*)\b[^<>]*\/>\s*\}$/);
                    if ((only && icons.has(only[1])) || (either && icons.has(either[1]) && icons.has(either[2]))) bad.push(`${p.slice(root.length + 1)}:${s.slice(0, m.index).split('\n').length}`);
                }
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });
});

describe('file pickers', () => {
    it('a div / span / row that opens a file picker on click is keyboard-operable (activate() or a role)', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
                if (!name.endsWith('.tsx')) continue;
                const s = readFileSync(p, 'utf8');
                for (const m of s.matchAll(/<(div|span|li|tr|TableRow|Card)\b/g)) {
                    const end = tagEnd(s, m.index! + m[0].length);
                    const tag = s.slice(m.index!, end + 1);
                    // A drop zone's click opens the hidden <input type="file"> (`inputRef.current?.click()`).
                    if (/onClick=/.test(tag) && /\.click\(\)/.test(tag) && !/activate\(|role=/.test(tag)) {
                        bad.push(`${p.slice(root.length + 1)}:${s.slice(0, m.index).split('\n').length}`);
                    }
                }
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });
});
