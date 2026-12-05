import type { ComponentType, ReactNode } from 'react';
import { cn } from '@/lib/utils';

const WIDTH = {
    full: '',
    wide: 'max-w-7xl mx-auto',
    medium: 'max-w-6xl mx-auto',
    narrow: 'max-w-5xl mx-auto',
    prose: 'max-w-3xl mx-auto',
} as const;

export type PageWidth = keyof typeof WIDTH;

/** The padded content container inside DashboardLayout. */
export function PageShell({ width = 'full', className, children }: { width?: PageWidth; className?: string; children: ReactNode }) {
    return <div className={cn('p-6 space-y-6', WIDTH[width], className)}>{children}</div>;
}

/**
 * The page heading: icon + h1, optional subtitle, optional back control on
 * the left and actions on the right.
 */
export function PageHeader({ icon: Icon, title, subtitle, actions, back, className }: {
    icon?: ComponentType<{ className?: string }>;
    title: ReactNode;
    subtitle?: ReactNode;
    actions?: ReactNode;
    back?: ReactNode;
    className?: string;
}) {
    return (
        <div className={cn('flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between', className)}>
            <div className="flex shrink-0 items-center gap-3">
                {back}
                <div>
                    <h1 className="text-3xl font-bold tracking-tight text-white flex items-center gap-3">
                        {Icon && <Icon className="h-8 w-8 text-primary shrink-0" />}
                        {title}
                    </h1>
                    {subtitle && <div className="text-sm text-slate-400 mt-1">{subtitle}</div>}
                </div>
            </div>
            {actions && <div className="flex min-w-0 flex-wrap items-center gap-2 sm:justify-end">{actions}</div>}
        </div>
    );
}
