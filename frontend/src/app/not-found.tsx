import { NotFoundView } from '@/components/layout/shell-fallback';

// Skip static prerender — works around a Next 15.5.x quirk where the
// prerender step tries to render a pages-router internal /_error and
// fails with "<Html> should not be imported outside of pages/_document".
export const dynamic = 'force-dynamic';

/** Inside the app shell when signed in; bare otherwise (components/layout/shell-fallback.tsx). */
export default function NotFound() {
    return <NotFoundView />;
}
