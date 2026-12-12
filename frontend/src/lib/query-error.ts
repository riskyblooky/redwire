import { getErrorMessage } from '@/lib/api';

/** HTTP status of a failed request, if it got a response. */
export function queryErrorStatus(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

/**
 * The detail line under the title: the server's own explanation when it gave
 * one, a plain "couldn't reach the server" when the request never got a
 * response, else nothing. Never axios's "Request failed with status code 500"
 * or a stack trace.
 */
export function queryErrorDetail(error: unknown): string | undefined {
    if (!error) return undefined;
    const status = queryErrorStatus(error);
    if (status === undefined) {
        // No response: a network failure (or a non-HTTP error, shown as nothing).
        return (error as { isAxiosError?: boolean }).isAxiosError ? "The server couldn't be reached." : undefined;
    }
    const msg = getErrorMessage(error, '');
    if (msg) return msg;
    if (status >= 500) return 'The server ran into an error.';
    return undefined;
}
