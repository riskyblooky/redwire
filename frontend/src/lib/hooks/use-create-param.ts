'use client';

import { useEffect } from 'react';
import { useSearchParams } from 'next/navigation';

/**
 * ``?create=1`` on an engagement tab (a dashboard quick action) opens that
 * tab's create dialog once the caller's create permission is known, then
 * drops the parameter so a reload or Back doesn't open it again. Without the
 * permission nothing opens.
 */
export function useCreateParam(canCreate: boolean, open: () => void) {
    const searchParams = useSearchParams();
    const wanted = searchParams?.get('create') === '1';

    useEffect(() => {
        if (!wanted || !canCreate) return;
        open();
        // The history API, as the engagement page's tab switch does (Next
        // syncs useSearchParams with it): a router.replace is a route
        // navigation that a list's own URL write can overtake.
        const next = new URLSearchParams(window.location.search);
        next.delete('create');
        const qs = next.toString();
        window.history.replaceState(window.history.state, '', qs ? `?${qs}` : window.location.pathname);
    }, [wanted, canCreate]); // eslint-disable-line react-hooks/exhaustive-deps
}
