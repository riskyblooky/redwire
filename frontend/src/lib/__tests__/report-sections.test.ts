import { describe, expect, it } from 'vitest';
import {
    adoptSavedSectionIds, blockMarkState, clearMarking, duplicateBlock, initiallyFolded, insertBlock, insertIndexFor, moveBlock, newBlock, removeBlock, sectionFromServer,
    sectionSnapshot, toSectionPayload, toTemplateSectionPayload, type LocalSection,
} from '@/lib/report-sections';

const sec = (over: Partial<LocalSection> = {}): LocalSection => ({
    localId: 'local_x', block_type: 'text', title: 'T', content: '<p>c</p>', options: null, ...over,
});

describe('toSectionPayload', () => {
    it('numbers sort_order by list position and keeps existing ids', () => {
        const payload = toSectionPayload([
            sec({ localId: 'l1', id: 'srv-1', title: 'Exec summary' }),
            sec({ localId: 'l2', block_type: 'finding_details', title: 'Findings', content: '', options: { layout: 'flow' } }),
            sec({ localId: 'l3', id: 'srv-3', block_type: 'cleanup', title: 'Cleanup' }),
        ]);
        expect(payload.map(p => p.sort_order)).toEqual([0, 1, 2]);
        expect(payload.map(p => p.id)).toEqual(['srv-1', undefined, 'srv-3']);
        expect(payload.map(p => p.block_type)).toEqual(['text', 'finding_details', 'cleanup']);
        expect(payload.map(p => p.options)).toEqual([null, { layout: 'flow' }, null]);
        // The server derives the old kind from the block type.
        expect(payload[0]).not.toHaveProperty('section_type');
        expect(payload[1]).toMatchObject({ title: 'Findings', content: '' });
    });

    it('never sends the client-only localId', () => {
        const [p] = toSectionPayload([sec({ id: 'a' })]);
        expect(p).not.toHaveProperty('localId');
    });

    it('normalises empty markings to null and page break to a boolean', () => {
        const [a, b, c] = toSectionPayload([
            sec(),
            sec({ classification_level: '', classification_suffix: '', page_break_before: undefined }),
            sec({ classification_level: 'SECRET', classification_suffix: 'NOFORN', page_break_before: true }),
        ]);
        expect(a).toMatchObject({ classification_level: null, classification_suffix: null, page_break_before: false });
        expect(b).toMatchObject({ classification_level: null, classification_suffix: null, page_break_before: false });
        expect(c).toMatchObject({ classification_level: 'SECRET', classification_suffix: 'NOFORN', page_break_before: true });
    });

    it('maps an empty layout to an empty list', () => {
        expect(toSectionPayload([])).toEqual([]);
    });
});

describe('toTemplateSectionPayload', () => {
    it('sends a block as a layout does, without ids, keeping marking, page break and options', () => {
        const out = toTemplateSectionPayload([
            sec({ id: 'srv-1', classification_level: 'SECRET', page_break_before: true }),
            sec({ block_type: 'test_cases', title: 'TCs', content: '', options: { show_details: false } }),
        ]);
        expect(out).toEqual([
            { block_type: 'text', title: 'T', content: '<p>c</p>', sort_order: 0, options: null, content_ref_id: null,
                classification_level: 'SECRET', classification_suffix: null, page_break_before: true },
            { block_type: 'test_cases', title: 'TCs', content: '', sort_order: 1, options: { show_details: false },
                content_ref_id: null, classification_level: null, classification_suffix: null, page_break_before: false },
        ]);
    });
});

describe('sectionFromServer', () => {
    it('reads the block fields, an empty options object as none, and defaults a missing type to text', () => {
        const s = sectionFromServer({ id: 'a', block_type: 'cover', title: 'Cover', content: '', sort_order: 0, options: {} });
        expect(s).toMatchObject({ id: 'a', block_type: 'cover', options: null, page_break_before: false, content_ref_id: null });
        expect(s.localId).toMatch(/^local_/);
        const t = sectionFromServer({ id: 'b', block_type: '', title: 'X', content: 'c', sort_order: 1, options: { show_title: false }, content_ref_id: 'lib-1' });
        expect(t).toMatchObject({ block_type: 'text', options: { show_title: false }, content_ref_id: 'lib-1' });
    });
});

describe('block list operations', () => {
    const list = [sec({ localId: 'a', title: 'A' }), sec({ localId: 'b', title: 'B' }), sec({ localId: 'c', title: 'C' })];
    const titles = (l: LocalSection[]) => l.map(s => s.title);

    it('newBlock is titled after the kind, with default options', () => {
        const b = newBlock('finding_details', [{ kind: 'finding_details', label: 'Finding details' }]);
        expect(b).toMatchObject({ block_type: 'finding_details', title: 'Finding details', options: null, content: '' });
        expect(newBlock('text', []).title).toBe('New section');
        expect(newBlock('unknown_kind', []).title).toBe('unknown_kind');
    });

    it('insertBlock adds at a position, or at the end', () => {
        const x = sec({ localId: 'x', title: 'X' });
        expect(titles(insertBlock(list, x, 1))).toEqual(['A', 'X', 'B', 'C']);
        expect(titles(insertBlock(list, x, 0))).toEqual(['X', 'A', 'B', 'C']);
        expect(titles(insertBlock(list, x))).toEqual(['A', 'B', 'C', 'X']);
        expect(titles(insertBlock(list, x, 99))).toEqual(['A', 'B', 'C', 'X']);
        expect(titles(list)).toEqual(['A', 'B', 'C']);
    });

    it('removeBlock drops one block by localId', () => {
        expect(titles(removeBlock(list, 'b'))).toEqual(['A', 'C']);
        expect(titles(removeBlock(list, 'nope'))).toEqual(['A', 'B', 'C']);
    });

    it('moveBlock puts the dragged block where it was dropped', () => {
        expect(titles(moveBlock(list, 'a', 'c'))).toEqual(['B', 'C', 'A']);
        expect(titles(moveBlock(list, 'c', 'a'))).toEqual(['C', 'A', 'B']);
        expect(titles(moveBlock(list, 'b', 'b'))).toEqual(['A', 'B', 'C']);
        expect(moveBlock(list, 'a', 'missing')).toBe(list);
    });

    it('duplicateBlock copies after the original, without the server id and with its own options object', () => {
        const src = [sec({ localId: 'a', id: 'srv', title: 'A', options: { severities: ['HIGH'] }, page_break_before: true }), sec({ localId: 'b', title: 'B' })];
        const { list: out, copy } = duplicateBlock(src, 'a');
        expect(titles(out)).toEqual(['A', 'A', 'B']);
        expect(copy).toMatchObject({ title: 'A', page_break_before: true, options: { severities: ['HIGH'] } });
        expect(copy!.id).toBeUndefined();
        expect(copy!.localId).not.toBe('a');
        expect(copy!.options).not.toBe(src[0].options);
        expect(duplicateBlock(src, 'missing').copy).toBeUndefined();
    });

    it('sectionSnapshot changes with anything the preview prints, not with the localId', () => {
        const a = sec({ localId: 'one' });
        expect(sectionSnapshot(a)).toBe(sectionSnapshot({ ...a, localId: 'two' }));
        expect(sectionSnapshot(a)).not.toBe(sectionSnapshot({ ...a, options: { show_title: false } }));
        expect(sectionSnapshot(a)).not.toBe(sectionSnapshot({ ...a, title: 'Other' }));
    });
});

describe('adoptSavedSectionIds', () => {
    it('assigns server ids by sort_order, whatever order the response lists them in', () => {
        const local = [sec({ localId: 'l1', id: 'old-1' }), sec({ localId: 'l2' }), sec({ localId: 'l3' })];
        const saved = [
            { id: 'new-3', sort_order: 2 },
            { id: 'old-1', sort_order: 0 },
            { id: 'new-2', sort_order: 1 },
        ];
        const out = adoptSavedSectionIds(local, saved);
        expect(out.map(s => [s.localId, s.id])).toEqual([['l1', 'old-1'], ['l2', 'new-2'], ['l3', 'new-3']]);
    });

    it('keeps the local id where the response has no section at that position', () => {
        const out = adoptSavedSectionIds([sec({ id: 'a' }), sec({ id: 'b' })], [{ id: 'z', sort_order: 0 }]);
        expect(out.map(s => s.id)).toEqual(['z', 'b']);
        expect(adoptSavedSectionIds([sec({ id: 'keep' })], []).map(s => s.id)).toEqual(['keep']);
    });

    it('does not mutate the sections or the response', () => {
        const local = [sec({ localId: 'l1' })];
        const saved = [{ id: 'b', sort_order: 1 }, { id: 'a', sort_order: 0 }];
        const out = adoptSavedSectionIds(local, saved);
        expect(local[0].id).toBeUndefined();
        expect(out[0]).not.toBe(local[0]);
        expect(saved.map(s => s.id)).toEqual(['b', 'a']);
    });

    it('round-trips with toSectionPayload: what was sent is what is adopted', () => {
        const local = [sec({ localId: 'l1' }), sec({ localId: 'l2', id: 'kept' })];
        const sent = toSectionPayload(local);
        const response = sent.map((p, i) => ({ id: p.id ?? `gen-${i}`, sort_order: p.sort_order }));
        expect(adoptSavedSectionIds(local, response).map(s => s.id)).toEqual(['gen-0', 'kept']);
    });
});

describe('insert at an insert line', () => {
    const list = ['A', 'B', 'C'].map((t, i) => sec({ localId: `l${i}`, title: t }));
    const titles = (l: LocalSection[]) => l.map(s => s.title);
    const x = sec({ localId: 'x', title: 'X' });

    it('an insert line wins over the selection, and is clamped to the list', () => {
        expect(insertIndexFor(list, { at: 0, selectedId: 'l2' })).toBe(0);
        expect(insertIndexFor(list, { at: 2, selectedId: 'l0' })).toBe(2);
        expect(insertIndexFor(list, { at: 3 })).toBe(3);
        expect(insertIndexFor(list, { at: 99 })).toBe(3);
        expect(insertIndexFor(list, { at: -4 })).toBe(0);
    });

    it('without one: after the selected block, else at the end', () => {
        expect(insertIndexFor(list, { at: null, selectedId: 'l0' })).toBe(1);
        expect(insertIndexFor(list, { selectedId: 'gone' })).toBeNull();
        expect(insertIndexFor(list, {})).toBeNull();
    });

    it('puts the block between the two blocks the line sits between', () => {
        const at = (n: number | null) => titles(insertBlock(list, x, insertIndexFor(list, { at: n })));
        expect(at(0)).toEqual(['X', 'A', 'B', 'C']);
        expect(at(1)).toEqual(['A', 'X', 'B', 'C']);
        expect(at(2)).toEqual(['A', 'B', 'X', 'C']);
        expect(at(3)).toEqual(['A', 'B', 'C', 'X']);
        expect(titles(insertBlock(list, x, insertIndexFor(list, { selectedId: 'l1' })))).toEqual(['A', 'B', 'X', 'C']);
    });
});

describe('blockMarkState', () => {
    const levels = [{ abbreviation: 'U', full_name: 'Unclassified' }, { abbreviation: 'S', full_name: 'Secret' }];

    it('no mark: nothing', () => {
        expect(blockMarkState(sec(), levels)).toEqual({ kind: 'none' });
        expect(blockMarkState(sec({ classification_level: '' }), null)).toEqual({ kind: 'none' });
    });

    it('a level of the profile: valid, with its full name', () => {
        expect(blockMarkState(sec({ classification_level: 'S', classification_suffix: 'NF' }), levels))
            .toEqual({ kind: 'valid', text: 'S//NF', label: 'Secret' });
    });

    it('not flagged while the profile is not known yet', () => {
        expect(blockMarkState(sec({ classification_level: 'U' }), undefined)).toEqual({ kind: 'valid', text: 'U' });
    });

    it('no profile (or an empty one): not in use', () => {
        expect(blockMarkState(sec({ classification_level: 'U' }), null))
            .toEqual({ kind: 'unused', text: 'U', level: 'U', reason: 'no-profile' });
        expect(blockMarkState(sec({ classification_level: 'U' }), [])).toMatchObject({ kind: 'unused', reason: 'no-profile' });
    });

    it('a level the profile lacks: not in profile', () => {
        expect(blockMarkState(sec({ classification_level: 'TS', classification_suffix: 'SCI' }), levels))
            .toEqual({ kind: 'unused', text: 'TS//SCI', level: 'TS', reason: 'not-in-profile' });
    });

    it('clearMarking drops level and suffix, and the payload sends nulls', () => {
        const cleared = clearMarking(sec({ classification_level: 'U', classification_suffix: 'X', title: 'Keep' }));
        expect(cleared).toMatchObject({ classification_level: null, classification_suffix: null, title: 'Keep' });
        expect(blockMarkState(cleared, null)).toEqual({ kind: 'none' });
        expect(toSectionPayload([cleared])[0]).toMatchObject({ classification_level: null, classification_suffix: null });
    });
});

describe('expanded view folds at open', () => {
    const kinds = ['cover', 'contents', 'risk_overview', 'text', 'attack_narrative', 'findings_summary', 'cover'];
    const list = kinds.map((k, i) => sec({ localId: `l${i}`, block_type: k }));

    it('folds the cover, contents, risk overview and attack narrative wherever they are', () => {
        expect([...initiallyFolded(list)]).toEqual(['l0', 'l1', 'l2', 'l4', 'l6']);
    });

    it('keeps the selected block open', () => {
        expect([...initiallyFolded(list, 'l4')]).toEqual(['l0', 'l1', 'l2', 'l6']);
    });

    it('folds nothing when there are none', () => {
        expect(initiallyFolded([sec({ localId: 'a' })]).size).toBe(0);
    });
});
