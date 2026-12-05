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

    it('every button whose only content is a lucide icon has an aria-label', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
                if (!name.endsWith('.tsx')) continue;
                const s = readFileSync(p, 'utf8');
                const imp = s.match(/import\s*\{([^}]*)\}\s*from\s*['"]lucide-react['"]/);
                if (!imp) continue;
                const icons = new Set(imp[1].split(',').map((x) => x.trim().split(/\s+as\s+/).pop()!).filter(Boolean));
                for (const m of s.matchAll(/<(Button|button)\b/g)) {
                    const end = tagEnd(s, m.index! + m[0].length);
                    const tag = s.slice(m.index!, end + 1);
                    if (tag.endsWith('/>') || /aria-label=/.test(tag)) continue;
                    const close = s.indexOf(`</${m[1]}>`, end);
                    const inner = s.slice(end + 1, close).replace(/\{\/\*[\s\S]*?\*\/\}/g, '').trim();
                    const only = inner.match(/^<([A-Z]\w*)\b[^<>]*\/>$/);
                    if (only && icons.has(only[1])) bad.push(`${p.slice(root.length + 1)}:${s.slice(0, m.index).split('\n').length}`);
                }
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });
});
