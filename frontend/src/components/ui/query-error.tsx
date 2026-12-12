'use client';

import type { ReactNode } from 'react';
import { AlertTriangle, RotateCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { queryErrorDetail, queryErrorStatus } from '@/lib/query-error';
import { cn } from '@/lib/utils';

export { queryErrorDetail };

/**
 * What a list, table, chart or panel shows when its query failed, so a
 * failure never reads as "nothing here yet" or a spinner that never stops:
 * a title, the error detail when it's safe to show, and a Retry button
 * (left out for a 403 / 404, which a retry can't change).
 *
 * `compact` is the small in-card form for dashboard widgets and tabs.
 */
export function QueryError({
    error, onRetry, title = "Couldn't load this", action, compact, className,
}: {
    error?: unknown;
    onRetry?: () => void;
    title?: string;
    /** Extra action shown beside Retry, e.g. a "Back" link. */
    action?: ReactNode;
    compact?: boolean;
    className?: string;
}) {
    const status = queryErrorStatus(error);
    const canRetry = !!onRetry && status !== 403 && status !== 404;
    const detail = queryErrorDetail(error);
    return (
        <div
            role="alert"
            className={cn(
                'flex flex-col items-center justify-center text-center',
                compact ? 'flex-1 py-4' : 'py-12',
                className,
            )}
        >
            <AlertTriangle
                className={cn('text-destructive/80', compact ? 'mb-1.5 h-5 w-5' : 'mb-3 h-8 w-8')}
                aria-hidden
            />
            <p className={cn('font-medium text-foreground', compact ? 'text-xs' : 'text-sm')}>{title}</p>
            {detail && (
                <p className={cn('mt-1 max-w-md break-words text-muted-foreground', compact ? 'text-[11px]' : 'text-xs')}>
                    {detail}
                </p>
            )}
            {(canRetry || action) && (
                <div className={cn('flex items-center gap-2', compact ? 'mt-2' : 'mt-4')}>
                    {canRetry && (
                        <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className={compact ? 'h-7 gap-1.5 px-2.5 text-xs' : 'gap-1.5'}
                            onClick={() => onRetry?.()}
                        >
                            <RotateCw className="h-3.5 w-3.5" aria-hidden /> Retry
                        </Button>
                    )}
                    {action}
                </div>
            )}
        </div>
    );
}
