'use client';

/**
 * The 404 and error pages (app/not-found.tsx, app/error.tsx). Signed in, they
 * render inside DashboardLayout so the sidebar and search stay usable. Signed
 * out, or on an auth page (login, register, SSO callback...), they render bare:
 * the shell's queries would 401 there and bounce through the refresh flow.
 */
import type { ReactNode } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { BookOpen, Home, Search } from 'lucide-react';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { ErrorBoundary } from '@/components/ui/error-boundary';
import { useAuthStore } from '@/stores/auth-store';
import { PUBLIC_ROUTES } from '@/lib/login-redirect';
import { Button } from '@/components/ui/button';

function useInShell(): boolean {
    const pathname = usePathname();
    const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
    const isLoading = useAuthStore((s) => s.isLoading);
    return isAuthenticated && !isLoading && !PUBLIC_ROUTES.includes(pathname || '');
}

function FallbackBody({ mark, markClass, title, children, actions }: {
    mark: string;
    markClass: string;
    title: string;
    children: ReactNode;
    actions: ReactNode;
}) {
    return (
        <div className="max-w-md space-y-4 text-center">
            <div className={`font-mono text-6xl font-bold ${markClass}`}>{mark}</div>
            <h1 className="text-xl font-semibold text-white">{title}</h1>
            <div className="space-y-2 text-sm text-slate-400">{children}</div>
            <div className="flex flex-wrap justify-center gap-2">{actions}</div>
        </div>
    );
}

function Bare({ children }: { children: ReactNode }) {
    return <div className="flex min-h-screen items-center justify-center bg-slate-950 px-4 text-slate-100">{children}</div>;
}

function Frame({ inShell, children }: { inShell: boolean; children: ReactNode }) {
    if (!inShell) return <Bare>{children}</Bare>;
    // If the shell itself is what failed, fall back to the bare page rather
    // than throwing again up to global-error.
    return (
        <ErrorBoundary fallback={<Bare>{children}</Bare>}>
            <DashboardLayout>
                <div className="flex min-h-full items-center justify-center px-4 py-16">{children}</div>
            </DashboardLayout>
        </ErrorBoundary>
    );
}

export function NotFoundView() {
    const inShell = useInShell();
    const pathname = usePathname();
    return (
        <Frame inShell={inShell}>
            <FallbackBody
                mark="404"
                markClass="text-slate-500"
                title="Page not found"
                actions={inShell ? (
                    <>
                        <Button asChild><Link href="/dashboard"><Home className="mr-2 h-4 w-4" />Dashboard</Link></Button>
                        <Button asChild variant="outline" className="border-slate-700"><Link href="/search"><Search className="mr-2 h-4 w-4" />Search</Link></Button>
                        <Button asChild variant="ghost" className="text-slate-400 hover:text-white"><Link href="/help"><BookOpen className="mr-2 h-4 w-4" />Help</Link></Button>
                    </>
                ) : (
                    <Button asChild><Link href="/">Go home</Link></Button>
                )}
            >
                <p>The page you&apos;re looking for doesn&apos;t exist or has moved.</p>
                {inShell && pathname && <p className="break-all font-mono text-xs text-slate-500">{pathname}</p>}
            </FallbackBody>
        </Frame>
    );
}

export function ErrorView({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
    const inShell = useInShell();
    return (
        <Frame inShell={inShell}>
            <FallbackBody
                mark="!"
                markClass="text-red-500/70"
                title="Something went wrong"
                actions={(
                    <>
                        <Button onClick={() => reset()}>Try again</Button>
                        {inShell && (
                            <Button asChild variant="outline" className="border-slate-700"><Link href="/dashboard">Dashboard</Link></Button>
                        )}
                    </>
                )}
            >
                <p>An unexpected error interrupted rendering. Try again, or navigate away and back.</p>
                {error?.digest && <p className="font-mono text-xs text-slate-500">Digest: {error.digest}</p>}
            </FallbackBody>
        </Frame>
    );
}
