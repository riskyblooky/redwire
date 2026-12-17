'use client';

import { useEffect, useRef } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

import { PAGE_SIZES } from '@/lib/list-params';
import { infiniteProgress } from '@/lib/list-paging';
import { Spinner } from '@/components/ui/spinner';

export { PAGE_SIZES };

interface ListPaginationProps {
    /** 1-based. */
    page: number;
    pageSize: number;
    /** Rows matching the filters (X-Total-Count). */
    total: number;
    onPageChange: (page: number) => void;
    onPageSizeChange?: (size: number) => void;
    isFetching?: boolean;
    className?: string;
    /** Infinite-scroll mode (from ``useListPaging``): the rows requested so
     *  far and how to ask for the next chunk. Replaces the page controls. */
    infinite?: { limit: number; maxRows?: number; onLoadMore: () => void };
    /** While the list loads: hold the bar's space, invisible and inert, for
     *  the expected ``total`` (``useExpectedRows``), so the list's skeleton
     *  plus this is as tall as the loaded list plus its bar. */
    placeholder?: boolean;
}

/**
 * The paging bar under a server-paged list: "26–50 of 132", page size, and
 * previous / next. Hidden when everything fits on one page at the smallest
 * size, so short lists look as they did. With ``infinite`` set it is the
 * infinite-scroll footer instead.
 */
export function ListPagination({ placeholder, ...props }: ListPaginationProps) {
    if (!placeholder) return <PagerBar {...props} />;
    // isFetching keeps the infinite footer's load-more observer off.
    return <div aria-hidden className="invisible"><PagerBar {...props} isFetching /></div>;
}

function PagerBar({
    page, pageSize, total, onPageChange, onPageSizeChange, isFetching, className, infinite,
}: Omit<ListPaginationProps, 'placeholder'>) {
    if (infinite) {
        return <InfiniteFooter total={total} step={pageSize} isFetching={isFetching} className={className} {...infinite} />;
    }
    const pages = Math.max(1, Math.ceil(total / pageSize));
    if (total <= PAGE_SIZES[0] && page === 1) return null;
    const first = total === 0 ? 0 : (page - 1) * pageSize + 1;
    const last = Math.min(total, page * pageSize);

    return (
        <div className={cn('flex flex-wrap items-center justify-between gap-3 pt-4 text-xs text-muted-foreground', className)}>
            <span className="tabular-nums" aria-live="polite">
                {first}–{last} of {total}
                {isFetching && <Spinner size="xs" className="ml-2 inline" />}
            </span>
            <div className="flex items-center gap-3">
                {onPageSizeChange && (
                    <label className="flex items-center gap-1.5">
                        <span>Per page</span>
                        <select
                            value={pageSize}
                            onChange={(e) => onPageSizeChange(Number(e.target.value))}
                            className="h-7 rounded border border-slate-700 bg-slate-900 px-1.5 text-xs text-slate-200 focus:border-primary focus:outline-none"
                        >
                            {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
                        </select>
                    </label>
                )}
                <span className="tabular-nums">Page {Math.min(page, pages)} of {pages}</span>
                <div className="flex items-center gap-1">
                    <Button
                        size="icon" variant="ghost" className="h-7 w-7"
                        disabled={page <= 1} onClick={() => onPageChange(page - 1)} aria-label="Previous page"
                    >
                        <ChevronLeft className="h-4 w-4" />
                    </Button>
                    <Button
                        size="icon" variant="ghost" className="h-7 w-7"
                        disabled={page >= pages} onClick={() => onPageChange(page + 1)} aria-label="Next page"
                    >
                        <ChevronRight className="h-4 w-4" />
                    </Button>
                </div>
            </div>
        </div>
    );
}

/**
 * Under an infinite-scroll list: "Showing 50 of 132", a sentinel that loads
 * the next chunk when it scrolls into view, and a Load more button for
 * keyboard and screen-reader users (and for when the observer can't fire).
 * Hidden when the first chunk holds every row.
 */
function InfiniteFooter({ total, limit, maxRows, step, onLoadMore, isFetching, className }: {
    total: number; limit: number; maxRows?: number; step: number; onLoadMore: () => void; isFetching?: boolean; className?: string;
}) {
    const { shown, hasMore, capped, next } = infiniteProgress(total, limit, step, maxRows);
    const sentinel = useRef<HTMLDivElement>(null);
    // One request per window: the observer can fire again before the
    // bigger window's fetch has started.
    const askedAt = useRef<number | null>(null);

    useEffect(() => {
        const el = sentinel.current;
        if (!el || !hasMore || isFetching || typeof IntersectionObserver === 'undefined') return;
        const io = new IntersectionObserver((entries) => {
            if (!entries.some((e) => e.isIntersecting) || askedAt.current === limit) return;
            askedAt.current = limit;
            onLoadMore();
        }, { rootMargin: '0px 0px 300px 0px' });
        io.observe(el);
        return () => io.disconnect();
    }, [hasMore, isFetching, limit, onLoadMore]);

    if (total <= Math.min(limit, step) && !capped) return null;

    return (
        <div className={cn('flex flex-wrap items-center justify-between gap-3 pt-4 text-xs text-muted-foreground', className)}>
            <span className="tabular-nums" aria-live="polite">
                Showing {shown} of {total}
                {isFetching && <Spinner size="xs" className="ml-2 inline" />}
            </span>
            {hasMore ? (
                <>
                    <div ref={sentinel} aria-hidden className="h-px w-px" />
                    <Button size="sm" variant="outline" className="h-7 text-xs" disabled={isFetching}
                        onClick={() => { askedAt.current = limit; onLoadMore(); }}>
                        Load {next} more
                    </Button>
                </>
            ) : capped ? (
                <span>Showing the first {shown}. Narrow the filters, or switch to pages in your profile, to see the rest.</span>
            ) : (
                <span>All loaded</span>
            )}
        </div>
    );
}
