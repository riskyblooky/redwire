/**
 * Skeleton pieces shaped like the content they stand in for, so a list or a
 * card grid takes its final space while its query loads and nothing below it
 * jumps when the data arrives. Built on the plain `Skeleton` block.
 *
 * Draw as many rows / cards as will arrive (`useExpectedRows`,
 * lib/hooks/use-expected-rows: a known count such as the engagement tab
 * badges, else the count the list showed last time) and size them in px to
 * the real ones (`rowHeight` / `headerHeight` / `gap`, `cardHeight`), so the
 * placeholder block is exactly as tall as the loaded list.
 */
import type { CSSProperties } from 'react';
import { cn } from '@/lib/utils';
import { Skeleton } from '@/components/ui/skeleton';

/** Screen readers hear one "Loading" instead of a pile of empty blocks. */
function Busy({ label, className, style, children }: { label: string; className?: string; style?: CSSProperties; children?: React.ReactNode }) {
    return (
        <div role="status" aria-live="polite" aria-busy="true" className={className} style={style}>
            <span className="sr-only">{label}</span>
            {children}
        </div>
    );
}

/**
 * Rows of a table or list: an optional header strip, then `rows` bars.
 *
 * Sized (pass `rowHeight`): every row box is `rowHeight` px (the real row,
 * borders included) with `gap` px between rows (0 for a table), after a
 * `headerHeight` px header, and each bar sits inset in its box, so the block
 * is as tall as the loaded list. `rows` 0 draws no header (unless
 * `emptyHeader`: a table that keeps its header around the empty state) and
 * reserves `emptyHeight` px, the list's empty state.
 *
 * Unsized (no `rowHeight`): bars of `rowClassName` height (default h-12, a
 * table row with a badge in it) 8px apart.
 */
export function TableRowsSkeleton({
    rows = 8, header = true, rowClassName, className, label = 'Loading',
    rowHeight, headerHeight = 48, gap = 0, emptyHeight = 0, emptyHeader = false,
}: {
    rows?: number;
    header?: boolean;
    rowClassName?: string;
    className?: string;
    label?: string;
    rowHeight?: number;
    headerHeight?: number;
    gap?: number;
    emptyHeight?: number;
    emptyHeader?: boolean;
}) {
    const empty = rows <= 0;
    if (rowHeight !== undefined || empty) {
        const box = rowHeight ?? 48;
        // A table's rows touch: inset the bars so they read as rows.
        const inset = gap > 0 ? undefined : 'py-1';
        return (
            <Busy label={label} className={cn('flex flex-col', className)} style={{ rowGap: gap }}>
                {header && (!empty || emptyHeader) && (
                    <div style={{ height: headerHeight }} className="py-1">
                        <Skeleton className="h-full border-transparent bg-slate-900/30" />
                    </div>
                )}
                {empty ? (
                    emptyHeight > 0 && <div style={{ height: emptyHeight }} />
                ) : Array.from({ length: rows }, (_, i) => (
                    <div key={i} style={{ height: box }} className={inset}>
                        <Skeleton className={cn('h-full', rowClassName)} />
                    </div>
                ))}
            </Busy>
        );
    }
    return (
        <Busy label={label} className={cn('space-y-2', className)}>
            {header && <Skeleton className="h-8 border-transparent bg-slate-900/30" />}
            {Array.from({ length: rows }, (_, i) => (
                <Skeleton key={i} className={cn('h-12', rowClassName)} />
            ))}
        </Busy>
    );
}

/**
 * A grid of cards (default: the 1 / 2 / 3 column grid the tabs use), each
 * `cardHeight` px when given (else `cardClassName`, default h-44). `count` 0
 * reserves `emptyHeight` px instead.
 */
export function CardGridSkeleton({ count = 6, cardClassName, cardHeight, emptyHeight = 0, className, label = 'Loading' }: {
    count?: number;
    cardClassName?: string;
    cardHeight?: number;
    emptyHeight?: number;
    className?: string;
    label?: string;
}) {
    if (count <= 0) return <Busy label={label} style={{ height: emptyHeight }} />;
    return (
        <Busy label={label} className={cn('grid gap-4 md:grid-cols-2 lg:grid-cols-3', className)}>
            {Array.from({ length: count }, (_, i) => (
                <Skeleton key={i} className={cn('h-44 rounded-xl', cardClassName)}
                    {...(cardHeight !== undefined ? { style: { height: cardHeight } } : {})} />
            ))}
        </Busy>
    );
}

/** A record page's header: title, a line of badges / meta, and actions. */
export function DetailHeaderSkeleton({ className, label = 'Loading' }: { className?: string; label?: string }) {
    return (
        <Busy label={label} className={cn('flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between', className)}>
            <div className="space-y-2">
                <Skeleton className="h-9 w-72 max-w-full" />
                <div className="flex gap-2">
                    <Skeleton className="h-5 w-20" />
                    <Skeleton className="h-5 w-24" />
                    <Skeleton className="h-5 w-16" />
                </div>
            </div>
            <div className="flex gap-2">
                <Skeleton className="h-9 w-24" />
                <Skeleton className="h-9 w-28" />
            </div>
        </Busy>
    );
}

/**
 * A whole record page (finding / test case / asset): back button and header,
 * then the main column of section cards beside the right-hand details pane
 * (or its slim expand tab when `rightCollapsed`). Same grid as the pages.
 */
export function DetailPageSkeleton({ rightCollapsed = false, label = 'Loading' }: { rightCollapsed?: boolean; label?: string }) {
    return (
        <div className="p-6 space-y-6">
            <div className="flex items-center gap-4">
                <Skeleton className="h-10 w-10 shrink-0 border-transparent bg-transparent" />
                <DetailHeaderSkeleton className="flex-1" label={label} />
            </div>
            <div className={cn('grid gap-6', rightCollapsed ? 'lg:grid-cols-[1fr_auto]' : 'lg:grid-cols-4')}>
                <div className={cn('space-y-6', !rightCollapsed && 'lg:col-span-3')}>
                    <Skeleton className="h-48 rounded-xl" />
                    <Skeleton className="h-72 rounded-xl" />
                    <Skeleton className="h-40 rounded-xl" />
                </div>
                {rightCollapsed ? (
                    <Skeleton className="hidden h-28 w-8 lg:block" />
                ) : (
                    <div className="space-y-6">
                        <Skeleton className="h-64 rounded-xl" />
                        <Skeleton className="h-40 rounded-xl" />
                    </div>
                )}
            </div>
        </div>
    );
}
