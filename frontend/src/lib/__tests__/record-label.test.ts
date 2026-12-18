import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { isTruncated, recordDetail, tooltipMayOpen } from '@/lib/record-label';

// components/ui/record-label.tsx (RecordLabel / TruncatedText): the tooltip
// opens only when a [data-truncate] line is cut off, and reads
// "<full title>" over "<record type> · <context>". The vitest env is node with
// no JSX transform, so the pure parts live in lib/record-label.ts.

/** A stand-in for a laid-out element: its box and content sizes. */
function box(o: { sw?: number; cw?: number; sh?: number; ch?: number; truncate?: boolean; children?: Element[] }): Element {
    return {
        scrollWidth: o.sw ?? 100, clientWidth: o.cw ?? 100, scrollHeight: o.sh ?? 20, clientHeight: o.ch ?? 20,
        hasAttribute: (name: string) => name === 'data-truncate' && !!o.truncate,
        querySelectorAll: () => o.children ?? [],
    } as unknown as Element;
}

describe('isTruncated', () => {
    it('is false for nothing and for text that fits', () => {
        expect(isTruncated(null)).toBe(false);
        expect(isTruncated(box({ truncate: true }))).toBe(false);
    });
    it('measures the element itself when it is a truncated line', () => {
        expect(isTruncated(box({ truncate: true, sw: 240, cw: 120 }))).toBe(true);
        // A line-clamped block overflows vertically instead.
        expect(isTruncated(box({ truncate: true, sh: 60, ch: 40 }))).toBe(true);
    });
    it('ignores sub-pixel rounding', () => {
        expect(isTruncated(box({ truncate: true, sw: 100.4, cw: 100 }))).toBe(false);
    });
    it('looks at the [data-truncate] lines inside a wrapper (title / second line)', () => {
        const title = box({ truncate: true });
        const sub = box({ truncate: true, sw: 300, cw: 150 });
        expect(isTruncated(box({ sw: 400, cw: 100, children: [title] }))).toBe(false);  // the wrapper itself doesn't count
        expect(isTruncated(box({ children: [title, sub] }))).toBe(true);
    });
});

describe('tooltipMayOpen', () => {
    const cut = box({ truncate: true, sw: 200, cw: 100 });
    const fits = box({ truncate: true });
    it('opens only when the text is cut off', () => {
        expect(tooltipMayOpen(true, false, cut)).toBe(true);
        expect(tooltipMayOpen(true, false, fits)).toBe(false);
        expect(tooltipMayOpen(true, false, null)).toBe(false);
    });
    it('alwaysTooltip opens regardless, and a close is always a close', () => {
        expect(tooltipMayOpen(true, true, fits)).toBe(true);
        expect(tooltipMayOpen(false, true, cut)).toBe(false);
        expect(tooltipMayOpen(false, false, cut)).toBe(false);
    });
});

describe('tooltip content', () => {
    it('joins record type and context, leaving out the empty parts', () => {
        expect(recordDetail('Finding', 'Meridian')).toBe('Finding · Meridian');
        expect(recordDetail('Finding', null)).toBe('Finding');
        expect(recordDetail(undefined, 'Meridian')).toBe('Meridian');
        expect(recordDetail()).toBe('');
    });
});

describe('component wiring', () => {
    const src = readFileSync(join(__dirname, '..', '..', 'components', 'ui', 'record-label.tsx'), 'utf8');
    it('gates the tooltip on the measured overflow', () => {
        expect(src).toContain('tooltipMayOpen(o, always, ref.current)');
        // Every truncated line is measurable.
        expect(src.match(/data-truncate/g)?.length).toBeGreaterThanOrEqual(4);
    });
    it('tooltip body is the full title then the record detail line', () => {
        expect(src).toMatch(/<div className="break-words">\{title\}<\/div>/);
        expect(src).toContain('recordDetail(kind, context)');
    });
});
