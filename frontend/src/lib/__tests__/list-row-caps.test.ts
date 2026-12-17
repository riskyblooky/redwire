import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { LIST_ROW_CAPS } from '../list-row-caps';

/**
 * Every server-paged list states its endpoint's row cap, so an infinite list
 * never asks past it (a 422 that replaces the list with an error). The
 * backend half, backend/tests/test_list_row_caps.py, checks each
 * LIST_ROW_CAPS entry against its routes' ``limit`` ``le=``.
 */
describe('list row caps', () => {
    it('every useListPaging call passes maxRows from LIST_ROW_CAPS', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        let calls = 0;
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__') walk(p); continue; }
                if (!name.endsWith('.tsx')) continue;
                const s = readFileSync(p, 'utf8');
                for (const m of s.matchAll(/\buseListPaging\(\{/g)) {
                    calls++;
                    const args = s.slice(m.index!, s.indexOf('});', m.index!));
                    const cap = args.match(/\bmaxRows:\s*LIST_ROW_CAPS\.(\w+)\.max\b/);
                    if (!cap || !(cap[1] in LIST_ROW_CAPS)) {
                        bad.push(`${p.slice(root.length + 1)}:${s.slice(0, m.index).split('\n').length}`);
                    }
                }
            }
        };
        walk(root);
        expect(calls).toBeGreaterThan(10);
        expect(bad).toEqual([]);
    });

    it('every entry names at least one GET route and a positive cap', () => {
        for (const [key, { routes, max }] of Object.entries(LIST_ROW_CAPS)) {
            expect(routes.length, key).toBeGreaterThan(0);
            for (const r of routes) expect(r, key).toMatch(/^GET \/\S*$/);
            expect(max, key).toBeGreaterThan(0);
        }
    });
});
