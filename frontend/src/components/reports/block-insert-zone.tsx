'use client';

import { Plus } from 'lucide-react';
import { cn } from '@/lib/utils';

/** Between two blocks (and above the first / below the last): hovering shows
 *  a line with a + that adds a block at that position. The + is a real
 *  button, so it is reachable with Tab and shows on focus. Without edit
 *  rights it is only the gap. */
export function InsertZone({ at, count, onInsert, canEdit, roomy }: {
    /** The index the new block gets (0: above the first; count: at the end). */
    at: number;
    count: number;
    onInsert: (at: number) => void;
    canEdit: boolean;
    /** The expanded view's taller gap. */
    roomy?: boolean;
}) {
    if (!canEdit) return <div aria-hidden className={roomy ? 'h-3' : 'h-1.5'} />;
    const where = at === 0 ? 'at the top' : at >= count ? 'at the end' : `after block ${at}`;
    return (
        <div data-insert-at={at} className={cn('group/insert relative', roomy ? 'h-6' : 'h-3')}>
            <div className="pointer-events-none absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-transparent transition-colors group-hover/insert:bg-primary/40 group-focus-within/insert:bg-primary/40" />
            <button type="button" aria-label={`Add a block ${where}`} title="Add a block here"
                onClick={() => onInsert(at)}
                className={cn(
                    'absolute left-0 top-1/2 -translate-y-1/2 z-10 flex items-center justify-center rounded-full border border-border bg-card text-muted-foreground transition-all',
                    'opacity-0 group-hover/insert:opacity-100 focus-visible:opacity-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring',
                    'hover:border-primary/40 hover:bg-primary/20 hover:text-primary',
                    roomy ? 'h-5 w-5' : 'h-4 w-4',
                )}>
                <Plus className={roomy ? 'h-3 w-3' : 'h-2.5 w-2.5'} />
            </button>
        </div>
    );
}
