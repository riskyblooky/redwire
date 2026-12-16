'use client';

/**
 * The shared frame around every plugin page (app/plugins/layout.tsx): the app
 * shell, the plugin's name as the page header, and one empty / error state
 * when the plugin is disabled, failed to load, waits for a restart, or the
 * caller lacks its permissions. Plugin pages render body content only; they
 * must not wrap themselves in DashboardLayout.
 */
import type { ReactNode } from 'react';
import Link from 'next/link';
import { AlertTriangle, Lock, Plug, PowerOff, RotateCw } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageHeader, PageShell } from '@/components/layout/page-shell';
import { Button } from '@/components/ui/button';
import { PageLoader } from '@/components/ui/spinner';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { usePluginPageInfo, type PluginPageInfo } from '@/lib/hooks/use-plugins';

const STATES: Record<Exclude<PluginPageInfo['status'], 'active' | 'not_found'>, { icon: LucideIcon; tone: string; title: string; body: string }> = {
    disabled: {
        icon: PowerOff, tone: 'text-slate-500',
        title: 'This plugin is disabled',
        body: 'An administrator has turned it off. Its pages come back when it is enabled again.',
    },
    failed: {
        icon: AlertTriangle, tone: 'text-red-400',
        title: 'This plugin failed to load',
        body: 'The backend could not start it. An administrator can see the error under Admin › Plugins.',
    },
    pending_restart: {
        icon: RotateCw, tone: 'text-yellow-500',
        title: 'Waiting for a backend restart',
        body: 'The plugin was enabled after the backend started. Its page is available once the backend restarts.',
    },
    forbidden: {
        icon: Lock, tone: 'text-slate-500',
        title: 'You don’t have access to this plugin',
        body: 'It requires permissions your account doesn’t hold.',
    },
};

/** Centered empty / error state, also used by app/plugins/error.tsx. */
export function PluginPageState({ icon: Icon, tone, title, children, action }: {
    icon: LucideIcon;
    tone: string;
    title: string;
    children: ReactNode;
    action?: ReactNode;
}) {
    return (
        <div className="flex flex-col items-center justify-center rounded-lg border border-slate-800 bg-slate-900/50 px-6 py-16 text-center">
            <Icon className={`mb-4 h-10 w-10 ${tone}`} />
            <h2 className="text-lg font-semibold text-white">{title}</h2>
            <div className="mt-2 max-w-md text-sm text-slate-400">{children}</div>
            {action && <div className="mt-4 flex flex-wrap justify-center gap-2">{action}</div>}
        </div>
    );
}

function AdminPluginsLink() {
    const canSee = useGlobalPermission('manage_plugins');
    if (!canSee) return null;
    return (
        <Button asChild variant="outline" size="sm" className="border-slate-700">
            <Link href="/admin?tab=plugins">Open Admin › Plugins</Link>
        </Button>
    );
}

export function PluginPageFrame({ slug, children }: { slug: string | null; children: ReactNode }) {
    const { data: info, isLoading, isError } = usePluginPageInfo(slug);

    let body: ReactNode;
    let header: ReactNode = null;
    if (!slug || info?.status === 'not_found') {
        // No plugin by that slug: a hand-authored route under app/plugins
        // (or Next's 404). Shell only, the page brings its own heading.
        body = children;
    } else if (isLoading) {
        body = <PageLoader className="py-16" />;
    } else if (isError || !info) {
        body = (
            <PluginPageState icon={AlertTriangle} tone="text-red-400" title="Couldn’t load this plugin">
                The plugin’s status couldn’t be fetched. Try again in a moment.
            </PluginPageState>
        );
    } else {
        header = (
            <PageHeader
                icon={Plug}
                title={info.name || slug}
                subtitle={info.description || undefined}
            />
        );
        if (info.status === 'active') {
            body = children;
        } else {
            const s = STATES[info.status];
            body = (
                <PluginPageState
                    icon={s.icon}
                    tone={s.tone}
                    title={s.title}
                    action={info.status === 'forbidden' ? undefined : <AdminPluginsLink />}
                >
                    {s.body}
                </PluginPageState>
            );
        }
    }

    return (
        <DashboardLayout>
            <PageShell>
                {header}
                {/* One wrapper: Next hands a layout's children over as a
                    keyless list, which React flags beside a sibling. */}
                <div>{body}</div>
            </PageShell>
        </DashboardLayout>
    );
}
