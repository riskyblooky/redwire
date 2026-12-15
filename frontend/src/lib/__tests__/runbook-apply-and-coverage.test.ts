import { describe, expect, it } from 'vitest';
import { buildItemTree, subtreeIds, toggleSubtree } from '@/lib/runbook-tree';
import { rollupCount, templatesFor } from '@/lib/template-coverage';
import { TECHNIQUE_MAP } from '@/lib/attack-data';
import type { RunbookItem } from '@/lib/hooks/use-runbooks';

const item = (id: string, parent_id: string | null, sort_order = 0): RunbookItem =>
    ({ id, runbook_id: 'rb', template_id: `t-${id}`, parent_id, sort_order, template: null });

// A -> B -> C, D (root)
const items = [item('C', 'B'), item('A', null, 0), item('B', 'A'), item('D', null, 1)];

describe('runbook tree selection', () => {
    it('builds a sorted forest', () => {
        const tree = buildItemTree(items);
        expect(tree.map(n => n.id)).toEqual(['A', 'D']);
        expect(tree[0].children[0].children[0].id).toBe('C');
    });

    it('collects a subtree', () => {
        expect(subtreeIds(items, 'A').sort()).toEqual(['A', 'B', 'C']);
        expect(subtreeIds(items, 'D')).toEqual(['D']);
    });

    it('ticks and unticks a node with everything under it', () => {
        const all = new Set(['A', 'B', 'C', 'D']);
        expect([...toggleSubtree(items, all, 'B')].sort()).toEqual(['A', 'D']);
        expect([...toggleSubtree(items, new Set(), 'B')].sort()).toEqual(['B', 'C']);
        // A child alone stays possible (the server moves it up).
        expect([...toggleSubtree(items, new Set(['A']), 'A')]).toEqual([]);
    });
});

describe('template coverage', () => {
    const ref = (id: string) => ({ id, title: id, category: null, status: 'PUBLISHED' as const });
    const techniques = {
        T1059: { testcase_templates: [ref('tc1')], finding_templates: [ref('ft1')] },
        'T1059.001': { testcase_templates: [ref('tc1'), ref('tc2')], finding_templates: [] },
    };

    it('counts by source', () => {
        expect(templatesFor(techniques.T1059, 'both')).toBe(2);
        expect(templatesFor(techniques.T1059, 'finding')).toBe(1);
        expect(templatesFor(undefined, 'both')).toBe(0);
    });

    it('rolls sub-techniques into the base technique, each template once', () => {
        const base = TECHNIQUE_MAP.get('T1059')!;
        expect(rollupCount(techniques, base, 'both')).toBe(3);
        expect(rollupCount(techniques, base, 'testcase')).toBe(2);
        expect(rollupCount(techniques, TECHNIQUE_MAP.get('T1566')!, 'both')).toBe(0);
    });
});
