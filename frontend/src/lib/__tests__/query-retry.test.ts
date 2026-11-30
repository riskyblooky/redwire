import { describe, expect, it } from 'vitest';
import { isForbidden, shouldRetryQuery } from '../query-retry';

const err = (status?: number) => (status ? { response: { status } } : new Error('Network Error'));

describe('shouldRetryQuery', () => {
    it('never retries a refusal or a missing record', () => {
        for (const s of [401, 403, 404]) expect(shouldRetryQuery(0, err(s))).toBe(false);
    });
    it('retries network errors and 5xx up to three times', () => {
        expect(shouldRetryQuery(0, err())).toBe(true);
        expect(shouldRetryQuery(2, err(503))).toBe(true);
        expect(shouldRetryQuery(3, err(500))).toBe(false);
    });
    it('isForbidden is 403 only', () => {
        expect(isForbidden(err(403))).toBe(true);
        expect(isForbidden(err(404))).toBe(false);
        expect(isForbidden(null)).toBe(false);
    });
});
