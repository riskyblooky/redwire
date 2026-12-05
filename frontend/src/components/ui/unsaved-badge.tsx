import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** The amber "Unsaved changes" marker on edit pages. */
export function UnsavedBadge({ size = 'sm', className, children = 'Unsaved changes' }: { size?: 'xs' | 'sm'; className?: string; children?: ReactNode }) {
    return (
        <span className={cn('flex shrink-0 items-center text-amber-400', size === 'xs' ? 'gap-1.5 text-xs' : 'gap-2 text-sm', className)}>
            <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-amber-400 animate-pulse" />
            <span>{children}</span>
        </span>
    );
}
