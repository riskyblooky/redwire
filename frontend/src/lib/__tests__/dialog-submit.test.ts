import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// Dialogs whose text field isn't a form field: Enter has no single action.
const NO_PRIMARY = new Map<string, string>([
    ['app/infrastructure/page.tsx', 'full-page editor with nested sub-forms'],
    ['components/dashboard/widget-picker.tsx', 'search box over a pick list'],
    ['components/engagements/testcases-tab.tsx', 'runbook search over a pick list'],
    ['components/engagements/spray-tracker.tsx', 'file picker wizard'],
]);

describe('dialogs', () => {
    it('a dialog with a text field and a footer has a primary action for Enter', () => {
        const root = join(__dirname, '..', '..');
        const bad: string[] = [];
        const walk = (dir: string) => {
            for (const name of readdirSync(dir)) {
                const p = join(dir, name);
                if (statSync(p).isDirectory()) { if (name !== '__tests__' && name !== 'ui') walk(p); continue; }
                if (!name.endsWith('.tsx')) continue;
                const rel = p.slice(root.length + 1);
                if (NO_PRIMARY.has(rel)) continue;
                const s = readFileSync(p, 'utf8');
                for (const m of s.matchAll(/<DialogContent\b/g)) {
                    const end = s.indexOf('</DialogContent>', m.index!);
                    const block = s.slice(m.index!, end);
                    const textInput = /<Input\b(?![^>]*type=["'](?:checkbox|file|color|range)["'])/.test(block);
                    if (!textInput || !block.includes('<DialogFooter')) continue;
                    // A footer of only Cancel / Close / destructive buttons has no primary.
                    const footer = block.slice(block.lastIndexOf('<DialogFooter'));
                    const primary = /<Button\b(?![^>]*variant=["{]?["']?(?:outline|ghost|link|secondary|destructive))/.test(footer);
                    if (!primary) continue;
                    if (/type="submit"|<form\b|onKeyDown=/.test(block)) continue;
                    bad.push(`${rel}:${s.slice(0, m.index).split('\n').length}`);
                }
            }
        };
        walk(root);
        expect(bad).toEqual([]);
    });
});
