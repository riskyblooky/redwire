'use client';

/**
 * The selected block, rendered with the engagement's real data by the new
 * PDF engine (POST /reports/preview-block). A block that still equals its
 * saved copy is asked for by id; one with unsaved edits is sent as it is.
 * Requests wait PREVIEW_DEBOUNCE_MS after the last edit; a busy renderer
 * (503) is retried quietly (use-report-blocks.ts). Only for report_generate
 * holders: the caller doesn't render it otherwise. Minimised, it is a slim
 * rail (PreviewRail) and the block's editor takes the width; the choice is
 * remembered in localStorage.
 */
import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { Eye, PanelRightClose, PanelRightOpen, RefreshCw, ZoomIn, ZoomOut } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { apiErrorMessage } from '@/lib/api';
import { cn, pluralize } from '@/lib/utils';
import { useDebounce } from '@/lib/hooks/use-debounce';
import {
    isBusy, useBlockPreview, type BlockPreviewRequest, type ReportBlockKind, useEngagementChangedSince,
} from '@/lib/hooks/use-report-blocks';
import type { LocalSection } from '@/lib/report-sections';

export const PREVIEW_DEBOUNCE_MS = 800;

/** localStorage key: 'off' when the preview is minimised. */
export const PREVIEW_PREF = 'redwire_block_preview';

type PrefStorage = Pick<Storage, 'getItem' | 'setItem'>;

/** Whether the preview is shown (the default), as remembered. */
export function readPreviewPref(storage: PrefStorage | null | undefined): boolean {
    try {
        return storage?.getItem(PREVIEW_PREF) !== 'off';
    } catch {
        return true; // storage blocked
    }
}

/** Preview zoom, relative to fitting the panel's width (1). */
export const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2] as const;
export const ZOOM_PREF = 'redwire_block_preview_zoom';

export function readZoomPref(storage: PrefStorage | null | undefined): number {
    try {
        const z = Number(storage?.getItem(ZOOM_PREF));
        return (ZOOM_STEPS as readonly number[]).includes(z) ? z : 1;
    } catch {
        return 1;
    }
}

/** The next step in or out from `z` (stays put at either end). */
export function stepZoom(z: number, dir: 1 | -1): number {
    const i = ZOOM_STEPS.findIndex(s => s === z);
    const at = i < 0 ? ZOOM_STEPS.indexOf(1) : i;
    return ZOOM_STEPS[Math.min(ZOOM_STEPS.length - 1, Math.max(0, at + dir))];
}

export function writePreviewPref(storage: PrefStorage | null | undefined, shown: boolean) {
    try {
        storage?.setItem(PREVIEW_PREF, shown ? 'on' : 'off');
    } catch { /* private mode */ }
}

/** The minimised preview: a slim rail that brings it back. */
export function PreviewRail({ onShow }: { onShow: () => void }) {
    return (
        <button type="button" onClick={onShow} data-testid="block-preview-rail" title="Show the preview of the selected block"
            className="flex h-10 w-full items-center justify-center gap-2 rounded-lg border border-border bg-card/40 px-2 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring lg:sticky lg:top-24 lg:h-auto lg:min-h-[180px] lg:flex-col lg:justify-start lg:py-3">
            <PanelRightOpen className="h-4 w-4 shrink-0" />
            <span className="lg:[writing-mode:vertical-rl]">Show preview</span>
        </button>
    );
}

/** The preview request for a block: by id while it equals its saved copy,
 *  else its unsaved values. */
export function previewRequestFor(args: {
    engagementId: string;
    layoutId: string | null;
    section: LocalSection | null;
    saved: boolean;
    themeId?: string | null;
    markingProfileId?: string | null;
}): BlockPreviewRequest | null {
    const { engagementId, layoutId, section, saved, themeId, markingProfileId } = args;
    if (!layoutId || !section) return null;
    const base = {
        engagement_id: engagementId,
        layout_id: layoutId,
        ...(themeId ? { theme_id: themeId } : {}),
        ...(markingProfileId ? { marking_profile_id: markingProfileId } : {}),
    };
    if (section.id && saved) return { ...base, section_id: section.id };
    return {
        ...base,
        block: {
            block_type: section.block_type,
            title: section.title,
            content: section.content,
            options: section.options,
            content_ref_id: section.content_ref_id || null,
            classification_level: section.classification_level || null,
            classification_suffix: section.classification_suffix || null,
            page_break_before: !!section.page_break_before,
        },
    };
}

/** Kinds whose preview stops after `limit_items` entries. */
const ITEM_NEEDS: Record<string, string> = { findings: 'findings', testcases: 'test cases', cleanup: 'cleanup artifacts' };

/** Drag to pan a scrollable box (the zoomed preview). Mouse and pen only:
 *  touch already scrolls natively. */
export function useDragPan() {
    const ref = useRef<HTMLDivElement>(null);
    const drag = useRef<{ x: number; y: number; left: number; top: number; id: number } | null>(null);
    const [panning, setPanning] = useState(false);
    const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
        const el = ref.current;
        if (!el || e.button !== 0 || e.pointerType === 'touch') return;
        if (el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight) return;
        drag.current = { x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop, id: e.pointerId };
        el.setPointerCapture?.(e.pointerId);
        setPanning(true);
        e.preventDefault();
    };
    const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
        const d = drag.current, el = ref.current;
        if (!d || !el || e.pointerId !== d.id) return;
        el.scrollLeft = d.left - (e.clientX - d.x);
        el.scrollTop = d.top - (e.clientY - d.y);
    };
    const end = (e: ReactPointerEvent<HTMLDivElement>) => {
        if (!drag.current || e.pointerId !== drag.current.id) return;
        ref.current?.releasePointerCapture?.(e.pointerId);
        drag.current = null;
        setPanning(false);
    };
    return { ref, panning, handlers: { onPointerDown, onPointerMove, onPointerUp: end, onPointerCancel: end } };
}

export function BlockPreviewPanel({ request, block, onClose }: {
    request: BlockPreviewRequest | null;
    block?: ReportBlockKind;
    onClose: () => void;
}) {
    // Stable identity for an unchanged request, so the debounce only restarts on a real edit.
    const key = JSON.stringify(request);
    const stable = useMemo(() => (key === 'null' ? null : JSON.parse(key) as BlockPreviewRequest), [key]);
    const debounced = useDebounce(stable, PREVIEW_DEBOUNCE_MS);
    const settled = debounced === stable;
    const preview = useBlockPreview(debounced);
    const changedAt = useEngagementChangedSince(stable?.engagement_id);
    // Read after mount (no storage during the server render).
    const [zoom, setZoomState] = useState(1);
    const pan = useDragPan();
    useEffect(() => { setZoomState(readZoomPref(typeof window === 'undefined' ? null : window.localStorage)); }, []);
    const setZoom = (z: number) => {
        setZoomState(z);
        try { window.localStorage.setItem(ZOOM_PREF, String(z)); } catch { /* private mode */ }
    };
    const outOfDate = !!preview.data && !preview.isFetching && changedAt > preview.dataUpdatedAt;
    const busy = isBusy(preview.failureReason) && preview.isFetching;
    const failed = preview.isError && !isBusy(preview.error);
    const error = preview.isError
        ? (isBusy(preview.error) ? 'The renderer is busy with other previews. Try again in a moment.' : apiErrorMessage(preview.error, 'The preview could not be built.'))
        : null;
    const rendering = (preview.isFetching || !settled) && !!stable;
    const itemNoun = block?.needs.map(n => ITEM_NEEDS[n]).find(Boolean);

    return (
        <div className="rounded-lg border border-border bg-card/40 p-3 space-y-3 lg:sticky lg:top-24" data-testid="block-preview">
            <div className="flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
                    <Eye className="h-4 w-4 text-muted-foreground" /> Preview
                    {rendering && <Spinner className="text-muted-foreground" label="Rendering" />}
                </h3>
                <div className="flex items-center gap-1">
                    <div role="group" aria-label="Zoom" className="mr-1 flex items-center rounded-md border border-border">
                        <Button type="button" variant="ghost" size="icon" aria-label="Zoom out" title="Zoom out"
                            className="h-7 w-7 text-muted-foreground hover:text-foreground" disabled={zoom <= ZOOM_STEPS[0]}
                            onClick={() => setZoom(stepZoom(zoom, -1))}>
                            <ZoomOut className="h-3.5 w-3.5" />
                        </Button>
                        <button type="button" title="Fit the width" aria-label={`Zoom ${Math.round(zoom * 100)}%, fit the width`}
                            className="min-w-[2.75rem] px-1 text-[11px] tabular-nums text-muted-foreground hover:text-foreground"
                            onClick={() => setZoom(1)} aria-live="polite">
                            {zoom === 1 ? 'Fit' : `${Math.round(zoom * 100)}%`}
                        </button>
                        <Button type="button" variant="ghost" size="icon" aria-label="Zoom in" title="Zoom in"
                            className="h-7 w-7 text-muted-foreground hover:text-foreground" disabled={zoom >= ZOOM_STEPS[ZOOM_STEPS.length - 1]}
                            onClick={() => setZoom(stepZoom(zoom, 1))}>
                            <ZoomIn className="h-3.5 w-3.5" />
                        </Button>
                    </div>
                    <Button type="button" variant="ghost" size="icon" aria-label="Render again" title="Render again"
                        className="h-7 w-7 text-muted-foreground hover:text-foreground" disabled={!debounced || preview.isFetching}
                        onClick={() => { void preview.refetch(); }}>
                        <RefreshCw className="h-3.5 w-3.5" />
                    </Button>
                    <Button type="button" variant="ghost" size="icon" aria-label="Hide the preview" title="Hide the preview (the editor gets the width)"
                        className="h-7 w-7 text-muted-foreground hover:text-foreground" onClick={onClose}>
                        <PanelRightClose className="h-3.5 w-3.5" />
                    </Button>
                </div>
            </div>
            {!stable && <p className="text-xs text-muted-foreground">Select a block to see it with this engagement&apos;s data.</p>}
            {stable && (
                <p className="text-xs text-muted-foreground">
                    {stable.section_id ? 'The saved block' : 'Your unsaved changes'}, with this engagement&apos;s data, as the new PDF engine prints it.
                </p>
            )}
            {busy && (
                <p className="text-xs text-muted-foreground" role="status">Another preview is being built; this one follows in a moment…</p>
            )}
            {failed && error && <p className="text-xs text-destructive" role="alert">{error}</p>}
            {outOfDate && (
                <p className="flex items-center justify-between gap-2 rounded-md border border-border bg-muted/40 px-2 py-1.5 text-xs text-muted-foreground" role="status">
                    The engagement changed since this was rendered.
                    <button type="button" className="shrink-0 font-medium text-primary hover:underline"
                        onClick={() => { void preview.refetch(); }}>Render again</button>
                </p>
            )}
            {stable && (
                <div ref={pan.ref} {...pan.handlers} tabIndex={0}
                    aria-label="Preview pages: drag or use the arrow keys to move around when zoomed in"
                    className={cn('max-h-[calc(100vh-14rem)] overflow-auto rounded-lg bg-slate-800 p-2 space-y-2 transition-opacity select-none',
                        'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring',
                        zoom > 1 && (pan.panning ? 'cursor-grabbing' : 'cursor-grab'),
                        rendering && preview.data ? 'opacity-60' : '')}>
                    {!preview.data && !failed && (
                        <div className="flex flex-col items-center justify-center h-64 gap-2 text-slate-300">
                            <Spinner size="lg" />
                            <span className="text-sm">Rendering…</span>
                        </div>
                    )}
                    {preview.data?.pages.map(p => (
                        <img key={p.number} src={p.image} width={p.width} height={p.height}
                            alt={`Preview page ${p.number}`} style={{ width: `${zoom * 100}%` }} draggable={false}
                            className="mx-auto block h-auto max-w-none rounded-sm shadow-md bg-white" />
                    ))}
                    {preview.data && preview.data.pages.length === 0 && (
                        <p className="py-8 text-center text-sm text-slate-300">This block prints nothing with this engagement&apos;s data.</p>
                    )}
                </div>
            )}
            {stable && preview.data && (
                <p className="text-xs text-muted-foreground">
                    Showing {preview.data.pages.length} of {preview.data.page_count} {pluralize(preview.data.page_count, 'page')}
                    {' '}· rendered in {(preview.data.render_ms / 1000).toFixed(1)} s
                    {itemNoun && <> · at most the first {preview.data.limit_items} {itemNoun}</>}
                    {zoom > 1 && <> · drag to move around</>}
                </p>
            )}
        </div>
    );
}
