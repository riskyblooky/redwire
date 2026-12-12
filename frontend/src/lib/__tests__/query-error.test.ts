import { describe, expect, it } from 'vitest';
import { queryErrorDetail } from '@/lib/query-error';

describe('queryErrorDetail', () => {
    it('shows the server detail', () => {
        expect(queryErrorDetail({ response: { status: 404, data: { detail: 'Help document not found' } } }))
            .toBe('Help document not found');
    });

    it('says a 403 plainly when the server gave no reason', () => {
        expect(queryErrorDetail({ response: { status: 403, data: {} } }))
            .toBe('You do not have permission to perform this action.');
    });

    it("doesn't echo axios's status-code message for a bare 5xx", () => {
        expect(queryErrorDetail({ message: 'Request failed with status code 500', response: { status: 500, data: {} } }))
            .toBe('The server ran into an error.');
    });

    it('names a network failure', () => {
        expect(queryErrorDetail({ isAxiosError: true, message: 'Network Error' })).toBe("The server couldn't be reached.");
    });

    it('shows nothing for a non-HTTP error or no error', () => {
        expect(queryErrorDetail(new Error('boom'))).toBeUndefined();
        expect(queryErrorDetail(null)).toBeUndefined();
    });
});
