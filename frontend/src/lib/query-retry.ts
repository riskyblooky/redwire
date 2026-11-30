/** Statuses a retry can't change: not signed in, not allowed, not there. */
const FINAL_STATUSES = new Set([401, 403, 404]);

/**
 * The QueryClient's default retry rule: up to three retries for network
 * errors and 5xx, none for 401 / 403 / 404, so a refusal reaches the page
 * at once (as an error it can show) instead of after three slow retries.
 * Hooks that used to catch a 403 and return [] now let it through.
 */
export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
    const status = (error as { response?: { status?: number } } | null)?.response?.status;
    if (status !== undefined && FINAL_STATUSES.has(status)) return false;
    return failureCount < 3;
}

/** True when a query failed because the server refused it (403). */
export function isForbidden(error: unknown): boolean {
    return (error as { response?: { status?: number } } | null)?.response?.status === 403;
}
