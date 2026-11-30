import { describe, expect, it } from 'vitest';
import { apiErrorMessage, getErrorMessage } from '../api';

const axiosError = (status: number, detail?: unknown) => ({
    message: `Request failed with status code ${status}`,
    response: { status, data: detail === undefined ? {} : { detail } },
});

describe('getErrorMessage', () => {
    it('uses the server reason when there is one', () => {
        expect(getErrorMessage(axiosError(409, 'Name already exists'), 'Failed')).toBe('Name already exists');
    });

    it('flattens a 422 validation list instead of [object Object]', () => {
        const err = axiosError(422, [{ loc: ['body', 'title'], msg: 'Field required' }]);
        expect(getErrorMessage(err, 'Failed')).toBe('title: Field required');
        expect(apiErrorMessage(err, 'Failed')).toBe('title: Field required');
    });

    it("falls back to the caller's message, not axios's", () => {
        expect(getErrorMessage(axiosError(500), 'Failed to delete rule')).toBe('Failed to delete rule');
        expect(getErrorMessage(new Error('Network Error'), 'Failed to save')).toBe('Failed to save');
    });

    it('says a bare 403 is a permission problem', () => {
        expect(getErrorMessage(axiosError(403), 'Failed')).toMatch(/permission/);
    });
});
