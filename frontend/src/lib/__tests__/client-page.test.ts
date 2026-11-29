import { describe, expect, it } from 'vitest';

import { clientPage } from '../client-page';

const rows = Array.from({ length: 60 }, (_, i) => i);

describe('clientPage', () => {
    it('slices the requested page', () => {
        expect(clientPage(rows, 1, 25).rows).toEqual(rows.slice(0, 25));
        expect(clientPage(rows, 3, 25)).toEqual({ rows: rows.slice(50), page: 3 });
    });

    it('clamps a page past the end to the last one', () => {
        expect(clientPage(rows.slice(0, 30), 3, 25)).toEqual({ rows: rows.slice(25, 30), page: 2 });
    });

    it('treats an empty list as one empty page', () => {
        expect(clientPage([], 4, 25)).toEqual({ rows: [], page: 1 });
        expect(clientPage(rows, 0, 25).page).toBe(1);
    });
});
