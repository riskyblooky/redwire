import { describe, expect, it } from 'vitest';

import { INFINITE_MAX_ROWS, infiniteProgress, pagingWindow, parsePagingMode } from '../list-paging';

describe('parsePagingMode', () => {
    it('defaults anything unknown to pages', () => {
        expect(parsePagingMode('infinite')).toBe('infinite');
        expect(parsePagingMode('pages')).toBe('pages');
        expect(parsePagingMode(undefined)).toBe('pages');
        expect(parsePagingMode('scroll')).toBe('pages');
    });
});

describe('pagingWindow', () => {
    it('pages: the current page as skip / limit', () => {
        expect(pagingWindow('pages', 1, 25, 7)).toEqual({ skip: 0, limit: 25 });
        expect(pagingWindow('pages', 3, 50, 1)).toEqual({ skip: 100, limit: 50 });
    });

    it('infinite: one window from the top that grows a chunk at a time, ignoring the page', () => {
        expect(pagingWindow('infinite', 4, 25, 1)).toEqual({ skip: 0, limit: 25 });
        expect(pagingWindow('infinite', 1, 25, 3)).toEqual({ skip: 0, limit: 75 });
        expect(pagingWindow('infinite', 1, 25, 0)).toEqual({ skip: 0, limit: 25 });
    });

    it('infinite: stops at the per-request cap', () => {
        expect(pagingWindow('infinite', 1, 100, 9)).toEqual({ skip: 0, limit: INFINITE_MAX_ROWS });
    });
});

describe('infiniteProgress', () => {
    it('everything fits: nothing more to load', () => {
        expect(infiniteProgress(10, 25, 25)).toEqual({ shown: 10, hasMore: false, capped: false, next: 0 });
        expect(infiniteProgress(25, 25, 25)).toEqual({ shown: 25, hasMore: false, capped: false, next: 0 });
    });

    it('more rows: the next chunk is a step or what is left', () => {
        expect(infiniteProgress(60, 25, 25)).toEqual({ shown: 25, hasMore: true, capped: false, next: 25 });
        expect(infiniteProgress(60, 50, 25)).toEqual({ shown: 50, hasMore: true, capped: false, next: 10 });
    });

    it('the last chunk before the cap is trimmed to it', () => {
        expect(infiniteProgress(1000, 450, 100).next).toBe(50);
    });

    it('past the cap: capped, no more', () => {
        expect(infiniteProgress(1000, INFINITE_MAX_ROWS, 100)).toEqual({ shown: 500, hasMore: false, capped: true, next: 0 });
    });

    it('an empty list', () => {
        expect(infiniteProgress(0, 25, 25)).toEqual({ shown: 0, hasMore: false, capped: false, next: 0 });
    });
});

describe('per-list cap (maxRows)', () => {
    it('a list capped lower than the default stops its window there', () => {
        expect(pagingWindow('infinite', 1, 50, 3, 100)).toEqual({ skip: 0, limit: 100 });
        expect(pagingWindow('infinite', 1, 25, 3, 100)).toEqual({ skip: 0, limit: 75 });
    });

    it('and says it is capped at that number', () => {
        expect(infiniteProgress(300, 100, 50, 100)).toEqual({ shown: 100, hasMore: false, capped: true, next: 0 });
        expect(infiniteProgress(300, 175, 25, 200).next).toBe(25);
        expect(infiniteProgress(300, 150, 100, 200).next).toBe(50);
    });
});
