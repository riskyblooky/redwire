'use client';

import { useEffect } from 'react';
import { ErrorView } from '@/components/layout/shell-fallback';

/** Route error boundary: inside the app shell when signed in, bare otherwise
 *  (components/layout/shell-fallback.tsx). Errors in the root layout itself
 *  land in global-error.tsx. */
export default function ErrorBoundary({
    error,
    reset,
}: {
    error: Error & { digest?: string };
    reset: () => void;
}) {
    useEffect(() => {
        // Log to browser console so operators can grab the message from
        // DevTools if reporting a bug. Server logs already capture the
        // upstream cause.
        console.error(error);
    }, [error]);

    return <ErrorView error={error} reset={reset} />;
}
