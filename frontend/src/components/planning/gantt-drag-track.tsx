'use client';

/**
 * The timeline track of one Planning Gantt row, with drag-to-reschedule.
 *
 * Drag the bar to move the engagement (start and end shift together), drag
 * its edges to resize; days snap. Keyboard: with the track focused,
 * Shift+←/→ moves by a day, Ctrl+Shift+←/→ (⌘ on a Mac) moves the end,
 * Enter saves, Escape cancels (not Alt: Alt+← is the browser's Back). The
 * parent owns the preview (so conflicts recompute live) and the save; this
 * only turns pointer / key input into a date range.
 *
 * With `bounds` (a phase row) the range stays inside them: a move stops at
 * the edge keeping its length, an edge stops at the bound.
 *
 * Draggable only with `engagement_edit` on the engagement (usePermission, the
 * check the edit page's write gate uses) and when the parent says the status
 * allows edits (`editable`: COMPLETED is locked to override holders).
 */
import { useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import { format, parseISO } from 'date-fns';
import { usePermission } from '@/lib/hooks/use-permissions';
import { applyDragWithin, daysFromPixels, sameRange, type DateRange, type DragMode } from '@/lib/gantt-drag';
import { cn } from '@/lib/utils';

interface Props {
    engagementId: string;
    /** Names the track for screen readers (the engagement, or "engagement: phase"). */
    engagementName: string;
    /** The saved range. */
    range: DateRange;
    /** The range being previewed, when this row is being dragged / nudged. */
    preview: DateRange | null;
    /** Status allows edits (the permission is checked here). */
    editable: boolean;
    /** Keep the range inside these dates (a phase inside its engagement). */
    bounds?: DateRange | null;
    totalDays: number;
    /** Same mapping as the bars: range → left/width in % of the track. */
    getPosition: (start: string | null, end: string | null) => { left: number; width: number };
    /** Whether the range's start / end lies inside the visible window. */
    startVisible: boolean;
    endVisible: boolean;
    onPreview: (range: DateRange | null) => void;
    onCommit: (range: DateRange) => void;
    className?: string;
    children: ReactNode;
}

const fmt = (iso: string) => format(parseISO(iso), 'MMM d');
export const formatRange = (r: DateRange) => `${fmt(r.start)} – ${r.end ? fmt(r.end) : 'ongoing'}`;

export function GanttDragTrack({
    engagementId, engagementName, range, preview, editable, bounds = null, totalDays, getPosition,
    startVisible, endVisible, onPreview, onCommit, className, children,
}: Props) {
    const canEdit = usePermission(engagementId, 'engagement_edit');
    const canDrag = canEdit && editable;
    const drag = useRef<{ mode: DragMode; x: number; width: number; delta: number; pointerId: number } | null>(null);
    const [dragging, setDragging] = useState(false);

    const pos = getPosition(range.start, range.end);
    const shown = preview ?? range;
    const previewPos = preview ? getPosition(preview.start, preview.end) : null;

    const begin = (e: PointerEvent<HTMLDivElement>, mode: DragMode) => {
        const width = e.currentTarget.closest('[data-gantt-track]')?.getBoundingClientRect().width ?? 0;
        drag.current = { mode, x: e.clientX, width, delta: 0, pointerId: e.pointerId };
    };

    const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
        if (!canDrag || e.button !== 0) return;
        const handle = (e.target as HTMLElement).closest('[data-gantt-handle]')?.getAttribute('data-gantt-handle') as DragMode | null;
        if (handle) {
            begin(e, handle);
        } else {
            // Only a press on the bar itself moves it.
            if (!overBar(e)) return;
            begin(e, 'move');
        }
        e.currentTarget.setPointerCapture(e.pointerId);
    };

    const overBar = (e: PointerEvent<HTMLDivElement>) => {
        const rect = e.currentTarget.getBoundingClientRect();
        const pct = ((e.clientX - rect.left) / rect.width) * 100;
        return pct >= pos.left - 0.5 && pct <= pos.left + pos.width + 0.5;
    };

    const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
        const d = drag.current;
        if (!d) {
            // Hover feedback without a re-render: grab over the bar only.
            if (canDrag) e.currentTarget.style.cursor = overBar(e) ? 'grab' : '';
            return;
        }
        if (d.pointerId !== e.pointerId) return;
        const delta = daysFromPixels(e.clientX - d.x, d.width, totalDays);
        if (delta === d.delta) return;
        d.delta = delta;
        if (!dragging) setDragging(true);
        const next = applyDragWithin(range, d.mode, delta, bounds);
        onPreview(sameRange(next, range) ? null : next);
    };

    const end = (e: PointerEvent<HTMLDivElement>, cancel: boolean) => {
        const d = drag.current;
        if (!d || d.pointerId !== e.pointerId) return;
        drag.current = null;
        setDragging(false);
        if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
        if (cancel || d.delta === 0) { onPreview(null); return; }
        const next = applyDragWithin(range, d.mode, d.delta, bounds);
        if (sameRange(next, range)) { onPreview(null); return; }
        onCommit(next);
    };

    const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
        if (!canDrag) return;
        if (e.shiftKey && !e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
            e.preventDefault();
            e.stopPropagation();
            const step = e.key === 'ArrowLeft' ? -1 : 1;
            const next = applyDragWithin(shown, e.ctrlKey || e.metaKey ? 'end' : 'move', step, bounds);
            onPreview(sameRange(next, range) ? null : next);
        } else if (e.key === 'Enter' && preview) {
            e.preventDefault();
            e.stopPropagation();
            onCommit(preview);
        } else if (e.key === 'Escape' && preview) {
            e.preventDefault();
            e.stopPropagation();
            onPreview(null);
        }
    };

    return (
        <div
            data-gantt-track
            className={cn(className, canDrag && 'touch-none select-none', dragging && 'cursor-grabbing')}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={e => end(e, false)}
            onPointerCancel={e => end(e, true)}
            {...(canDrag ? {
                tabIndex: 0,
                role: 'group',
                'aria-label': `${engagementName}: ${formatRange(shown)}. Shift+Arrow keys move it by a day, Ctrl+Shift+Arrow keys move the end, Enter saves, Escape cancels.`,
                onKeyDown,
                onBlur: () => { if (preview && !drag.current) onPreview(null); },
            } : {})}
        >
            {children}

            {canDrag && !preview && (
                <>
                    {startVisible && (
                        <div data-gantt-handle="start" aria-hidden
                            className="absolute top-0 bottom-0 z-10 w-2 -translate-x-1/2 cursor-ew-resize rounded-sm hover:bg-primary/40"
                            style={{ left: `${pos.left}%` }} />
                    )}
                    {endVisible && (
                        <div data-gantt-handle="end" aria-hidden
                            className="absolute top-0 bottom-0 z-10 w-2 -translate-x-1/2 cursor-ew-resize rounded-sm hover:bg-primary/40"
                            style={{ left: `${pos.left + pos.width}%` }} />
                    )}
                </>
            )}

            {previewPos && preview && (
                <>
                    <div className="pointer-events-none absolute top-0.5 bottom-0.5 z-10 rounded-sm border-2 border-dashed border-primary"
                        style={{ left: `${previewPos.left}%`, width: `${previewPos.width}%` }} />
                    <div className="pointer-events-none absolute top-1/2 z-20 -translate-y-1/2 whitespace-nowrap rounded bg-popover px-1.5 py-0.5 text-[10px] font-semibold text-popover-foreground shadow ring-1 ring-primary/50"
                        style={{ left: `${Math.min(previewPos.left, 80)}%` }}>
                        {formatRange(preview)}
                    </div>
                </>
            )}
            {canDrag && (
                <span className="sr-only" aria-live="polite">{preview ? `New dates ${formatRange(preview)}` : ''}</span>
            )}
        </div>
    );
}
