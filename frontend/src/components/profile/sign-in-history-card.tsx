'use client';

/**
 * Profile → Security: the caller's own sign-in history (GET /auth/me/sign-ins)
 * and "Sign out everywhere" (POST /auth/me/revoke-sessions).
 */

import { useState } from 'react';
import { History, LogOut } from 'lucide-react';
import { toast } from 'sonner';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { ListPagination } from '@/components/ui/list-pagination';
import { QueryError } from '@/components/ui/query-error';
import { PageLoader, Spinner } from '@/components/ui/spinner';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { apiErrorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/dates';
import { useMySignIns, useRevokeMySessions, type MySignIn } from '@/lib/hooks/use-sign-ins';
import { describeUserAgent } from '@/lib/user-agent';
import { cn, timeAgo } from '@/lib/utils';
import { useAuthStore } from '@/stores/auth-store';

const FILTERS = [
    { value: 'all', label: 'All' },
    { value: 'success', label: 'Succeeded' },
    { value: 'failure', label: 'Failed' },
] as const;

const REASONS: Record<string, string> = {
    invalid_credentials: 'Wrong password',
    inactive_account: 'Account disabled',
    mfa_invalid: 'Wrong 2FA code',
    invalid_totp_code: 'Wrong 2FA code',
    invalid_recovery_code: 'Wrong recovery code',
};

const PROVIDERS: Record<string, string> = { local: 'Password', ldap: 'LDAP', saml: 'SSO (SAML)' };

function method(e: MySignIn): string {
    if (e.event_type === 'mfa_challenge') return '2FA step';
    const base = e.provider ? (PROVIDERS[e.provider] ?? e.provider) : 'Password';
    if (e.mfa === 'recovery_code') return `${base} + recovery code`;
    if (e.mfa) return `${base} + 2FA`;
    return base;
}

export function SignInHistoryCard() {
    const [filter, setFilter] = useState<(typeof FILTERS)[number]['value']>('all');
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(25);
    const query = useMySignIns({
        skip: (page - 1) * pageSize,
        limit: pageSize,
        outcome: filter === 'all' ? undefined : filter,
    });
    const rows = query.data?.items ?? [];

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0">
                <div className="space-y-1.5">
                    <CardTitle className="flex items-center gap-2 text-lg text-white">
                        <History className="h-5 w-5 text-sky-400" />
                        Your sign-in history
                    </CardTitle>
                    <CardDescription>
                        Recent sign-ins to your account, including failed attempts. Don&apos;t recognise one? Change your
                        password and sign out everywhere.
                    </CardDescription>
                </div>
                <div className="flex items-center gap-0.5 rounded-lg border border-slate-800 bg-slate-950/40 p-0.5" role="group" aria-label="Filter sign-ins">
                    {FILTERS.map(f => (
                        <button key={f.value}
                            onClick={() => { setFilter(f.value); setPage(1); }}
                            aria-pressed={filter === f.value}
                            className={cn('rounded-md px-2.5 py-1 text-xs font-medium transition-colors',
                                filter === f.value ? 'bg-primary/15 text-primary' : 'text-slate-400 hover:text-slate-200')}>
                            {f.label}
                        </button>
                    ))}
                </div>
            </CardHeader>
            <CardContent>
                {query.isError ? (
                    <QueryError compact title="Couldn't load your sign-in history" error={query.error}
                        onRetry={() => { void query.refetch(); }} />
                ) : query.isLoading ? (
                    <PageLoader size="lg" className="py-8" />
                ) : rows.length === 0 ? (
                    <p className="py-6 text-center text-sm text-muted-foreground">
                        {filter === 'all' ? 'No sign-ins recorded yet.' : 'No sign-ins match this filter.'}
                    </p>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                            <thead>
                                <tr className="border-b border-slate-800 text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                                    <th className="py-2 pr-3 font-medium">When</th>
                                    <th className="py-2 pr-3 font-medium">Result</th>
                                    <th className="py-2 pr-3 font-medium">Method</th>
                                    <th className="py-2 pr-3 font-medium">IP address</th>
                                    <th className="py-2 font-medium">Device</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-800/70">
                                {rows.map(e => (
                                    <tr key={e.id}>
                                        <td className="whitespace-nowrap py-2 pr-3 text-slate-300" title={formatDateTime(e.created_at)}>
                                            {timeAgo(e.created_at)}
                                        </td>
                                        <td className="whitespace-nowrap py-2 pr-3">
                                            {e.outcome === 'success' ? (
                                                <span className="text-emerald-400">Succeeded</span>
                                            ) : (
                                                <span className="text-red-400">
                                                    Failed{e.reason ? <span className="text-slate-400"> · {REASONS[e.reason] ?? e.reason}</span> : null}
                                                </span>
                                            )}
                                        </td>
                                        <td className="whitespace-nowrap py-2 pr-3 text-slate-300">{method(e)}</td>
                                        <td className="whitespace-nowrap py-2 pr-3 font-mono text-xs text-slate-300">{e.ip ?? '—'}</td>
                                        <td className="max-w-[220px] truncate py-2 text-slate-400" title={e.user_agent ?? ''}>
                                            {describeUserAgent(e.user_agent)}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
                <ListPagination
                    page={page}
                    pageSize={pageSize}
                    total={query.data?.total ?? 0}
                    onPageChange={setPage}
                    onPageSizeChange={size => { setPageSize(size); setPage(1); }}
                    isFetching={query.isFetching && !query.isLoading}
                />
            </CardContent>
        </Card>
    );
}

export function SignOutEverywhereCard() {
    const revoke = useRevokeMySessions();
    const logout = useAuthStore(s => s.logout);
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const run = async () => {
        const ok = await confirm({
            title: 'Sign out everywhere?',
            description: 'Every session on every browser and device ends now, this one included — you will sign in again. API tokens keep working; revoke them above if you need to.',
            confirmLabel: 'Sign out everywhere',
            variant: 'warning',
        });
        if (ok !== true) return;
        try {
            await revoke.mutateAsync();
            toast.success('Signed out everywhere. Sign in again to continue.');
            logout();
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Couldn\'t sign out everywhere. Your sessions are unchanged; try again.'));
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
            <CardHeader>
                <CardTitle className="flex items-center gap-2 text-lg text-white">
                    <LogOut className="h-5 w-5 text-amber-400" />
                    Sign out everywhere
                </CardTitle>
                <CardDescription>
                    End every session you have open — other browsers, other devices, and this one. Use it after signing
                    in on a shared machine or if you see a sign-in you don&apos;t recognise.
                </CardDescription>
            </CardHeader>
            <CardContent>
                <Button variant="outline" className="gap-2 border-amber-500/40 text-amber-300 hover:bg-amber-500/10"
                    onClick={() => { void run(); }} disabled={revoke.isPending}>
                    {revoke.isPending ? <Spinner size="sm" /> : <LogOut className="h-4 w-4" />}
                    Sign out everywhere
                </Button>
            </CardContent>
            <ConfirmDialog />
        </Card>
    );
}
