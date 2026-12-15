'use client';

/**
 * Client-side paging for a short in-panel list: `usePagedRows` slices the
 * rows, `MiniPager` shows "11–20 of 57" with previous / next. Hidden when
 * everything fits on one page.
 */

import { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';

export function usePagedRows<T>(rows: T[], pageSize = 10) {
    const [page, setPage] = useState(1);
    const pages = Math.max(1, Math.ceil(rows.length / pageSize));
    // A filter or a removal can leave the page past the end.
    useEffect(() => { if (page > pages) setPage(pages); }, [page, pages]);
    const current = Math.min(page, pages);
    return {
        rows: rows.slice((current - 1) * pageSize, current * pageSize),
        pager: { page: current, pages, total: rows.length, pageSize, setPage },
    };
}

export function MiniPager({ page, pages, total, pageSize, setPage }: {
    page: number; pages: number; total: number; pageSize: number; setPage: (p: number) => void;
}) {
    if (pages <= 1) return null;
    const first = (page - 1) * pageSize + 1;
    const last = Math.min(total, page * pageSize);
    return (
        <div className="flex items-center justify-end gap-1 text-[11px] text-muted-foreground">
            <span className="tabular-nums mr-1" aria-live="polite">{first}–{last} of {total}</span>
            <Button variant="ghost" size="icon" className="h-6 w-6" aria-label="Previous page"
                disabled={page <= 1} onClick={() => setPage(page - 1)}>
                <ChevronLeft className="h-3.5 w-3.5" />
            </Button>
            <Button variant="ghost" size="icon" className="h-6 w-6" aria-label="Next page"
                disabled={page >= pages} onClick={() => setPage(page + 1)}>
                <ChevronRight className="h-3.5 w-3.5" />
            </Button>
        </div>
    );
}
