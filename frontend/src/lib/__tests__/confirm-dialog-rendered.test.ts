import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// useConfirmDialog() returns the dialog as a component the caller must render;
// without it `confirm()` opens nothing and the action never runs (Delete Tag
// did nothing from 2026-02 to 2026-12 that way).
describe('useConfirmDialog', () => {
    it('every caller renders the ConfirmDialog it gets back', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
                if (!/\.tsx?$/.test(name)) continue;
                const rel = p.slice(root.length + 1);
                if (rel === join('components', 'ui', 'confirm-dialog.tsx')) continue;
                const s = readFileSync(p, 'utf8');
                for (const m of s.matchAll(/const\s*\{([^}]*)\}\s*=\s*useConfirmDialog\(\)/g)) {
                    const names = m[1].split(',').map(x => x.trim());
                    // `ConfirmDialog` or `ConfirmDialog: Alias`
                    const entry = names.find(n => /^ConfirmDialog\b/.test(n));
                    const alias = entry?.includes(':') ? entry.split(':')[1].trim() : entry;
                    if (!alias || !new RegExp(`<${alias}\\b`).test(s)) {
                        bad.push(`${rel}:${s.slice(0, m.index).split('\n').length}`);
                    }
                }
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });
});
