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
});
