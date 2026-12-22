'use client';

/**
 * The selected block, rendered with the engagement's real data by the new
 * PDF engine (POST /reports/preview-block). A block that still equals its
 * saved copy is asked for by id; one with unsaved edits is sent as it is.
 * Requests wait PREVIEW_DEBOUNCE_MS after the last edit; a busy renderer
 * (503) is retried quietly (use-report-blocks.ts). Only for report_generate
 * holders: the caller doesn't render it otherwise.
 */
import { useMemo } from 'react';
import { Eye, RefreshCw, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { apiErrorMessage } from '@/lib/api';
import { cn, pluralize } from '@/lib/utils';
import { useDebounce } from '@/lib/hooks/use-debounce';
import {
    isBusy, useBlockPreview, type BlockPreviewRequest, type ReportBlockKind,
} from '@/lib/hooks/use-report-blocks';
import type { LocalSection } from '@/lib/report-sections';

export const PREVIEW_DEBOUNCE_MS = 800;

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
                    <Button type="button" variant="ghost" size="icon" aria-label="Render again" title="Render again"
                        className="h-7 w-7 text-muted-foreground hover:text-foreground" disabled={!debounced || preview.isFetching}
                        onClick={() => { void preview.refetch(); }}>
                        <RefreshCw className="h-3.5 w-3.5" />
                    </Button>
                    <Button type="button" variant="ghost" size="icon" aria-label="Close the preview" title="Close"
                        className="h-7 w-7 text-muted-foreground hover:text-foreground" onClick={onClose}>
                        <X className="h-3.5 w-3.5" />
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
            {stable && (
                <div className={cn('max-h-[calc(100vh-14rem)] overflow-y-auto rounded-lg bg-slate-800 p-2 space-y-2 transition-opacity',
                    rendering && preview.data ? 'opacity-60' : '')}>
                    {!preview.data && !failed && (
                        <div className="flex flex-col items-center justify-center h-64 gap-2 text-slate-300">
                            <Spinner size="lg" />
                            <span className="text-sm">Rendering…</span>
                        </div>
                    )}
                    {preview.data?.pages.map(p => (
                        <img key={p.number} src={p.image} width={p.width} height={p.height}
                            alt={`Preview page ${p.number}`} className="w-full h-auto rounded-sm shadow-md bg-white" />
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
                </p>
            )}
        </div>
    );
}
