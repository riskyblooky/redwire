'use client';

import { useCallback, useEffect, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';

/**
 * A tab whose selection lives in one URL search param (``?tab=``, ``?sub=``),
 * so a tab can be linked to and Back / Forward follow it.
 *
 * Reads the param on every render: a value not in ``allowed`` (or none)
 * shows ``fallback`` without rewriting the URL, so a link to a tab the
 * user can't see (or one whose permissions are still loading) isn't
 * clobbered. The setter switches at once and records the choice with
 * ``router.replace`` (no history entry per click), dropping the params in
 * ``clear`` — e.g. a top-level tab change drops the old tab's ``sub``
 * (an entry ending in ``*`` drops every param with that prefix, ``op_*``).
 */
export function useUrlTab(
    param: string,
    allowed: readonly string[],
    fallback: string,
    clear: readonly string[] = [],
): [string, (next: string) => void] {
    const searchParams = useSearchParams();
    const router = useRouter();
    const pathname = usePathname();
    const raw = searchParams?.get(param) ?? null;

    // The clicked tab until the URL catches up (router.replace lands async).
    const [pending, setPending] = useState<string | null>(null);
    useEffect(() => { setPending(null); }, [raw]);

    const fromUrl = raw && allowed.includes(raw) ? raw : fallback;
    const value = pending && allowed.includes(pending) ? pending : fromUrl;

    const clearKey = clear.join(',');
    const set = useCallback((next: string) => {
        setPending(next);
        const qs = new URLSearchParams(typeof window !== 'undefined' ? window.location.search : searchParams?.toString() || '');
        if (qs.get(param) === next) return;
        qs.set(param, next);
        for (const k of clearKey ? clearKey.split(',') : []) {
            if (k.endsWith('*')) {
                const prefix = k.slice(0, -1);
                for (const key of [...qs.keys()]) if (key.startsWith(prefix)) qs.delete(key);
            } else {
                qs.delete(k);
            }
        }
        router.replace(`${pathname}?${qs.toString()}`, { scroll: false });
    }, [param, clearKey, pathname, router, searchParams]);

    return [value, set];
}
