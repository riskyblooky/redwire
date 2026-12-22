import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCollaboration } from '@/lib/hooks/use-collaboration';
import { isAxiosError } from 'axios';
import api from '../api';

/**
 * The report block registry (GET /report-blocks) and the block preview
 * (POST /reports/preview-block). docs/report-engine-weasyprint.md 9.2, 9.6.
 */

/** A JSON Schema node as the registry serves it (Pydantic's output). Only
 *  the parts the options form reads are typed. */
export interface JsonSchema {
    type?: string | string[];
    title?: string;
    description?: string;
    default?: unknown;
    enum?: (string | number | boolean | null)[];
    const?: unknown;
    anyOf?: JsonSchema[];
    oneOf?: JsonSchema[];
    items?: JsonSchema;
    properties?: Record<string, JsonSchema>;
    additionalProperties?: boolean | JsonSchema;
    patternProperties?: Record<string, JsonSchema>;
    propertyNames?: JsonSchema;
    required?: string[];
    pattern?: string;
    maxLength?: number;
    minItems?: number;
    maxItems?: number;
    maxProperties?: number;
    minimum?: number;
    maximum?: number;
    $ref?: string;
    $defs?: Record<string, JsonSchema>;
}

/** Outputs a block can print in: the new PDF engine, the Classic one, Word,
 *  HTML, Markdown. The spreadsheet and JSON exports lay out no blocks. */
export type DocumentFormat = 'pdf' | 'pdf_classic' | 'docx' | 'html' | 'markdown';

export interface ReportBlockKind {
    kind: string;
    label: string;
    description: string;
    /** Records it uses: findings, testcases, cleanup, chain, assets, team, reports. */
    needs: string[];
    formats: DocumentFormat[];
    options_schema: JsonSchema;
    default_options: Record<string, unknown>;
}

/** The registry is static per release: fetch it once per session. */
export function useReportBlocks() {
    return useQuery({
        queryKey: ['report-blocks'],
        queryFn: async () => (await api.get<ReportBlockKind[]>('/report-blocks')).data,
        staleTime: 60 * 60_000,
        gcTime: 2 * 60 * 60_000,
    });
}

// ── Block preview ──

/** An unsaved block, as the layout editor holds it. */
export interface BlockPreviewBlock {
    block_type: string;
    title: string;
    content?: string;
    options?: Record<string, unknown> | null;
    content_ref_id?: string | null;
    classification_level?: string | null;
    classification_suffix?: string | null;
    page_break_before?: boolean;
}

/** Either `section_id` (a saved block of the layout) or `block`, never both. */
export interface BlockPreviewRequest {
    engagement_id: string;
    layout_id: string;
    section_id?: string;
    block?: BlockPreviewBlock;
    theme_id?: string;
    marking_profile_id?: string;
}

export interface BlockPreviewPage {
    number: number;
    width: number;
    height: number;
    /** data:image/png;base64,... */
    image: string;
}

export interface BlockPreview {
    pages: BlockPreviewPage[];
    /** Pages the block's preview has (only the first few are returned). */
    page_count: number;
    render_ms: number;
    /** A preview prints at most this many findings / test cases / cleanup artifacts. */
    limit_items: number;
}

const PREVIEW_KEY = ['report-blocks', 'preview'] as const;
/** 503 = another preview is rendering on this worker: wait and ask again. */
const BUSY_RETRIES = 6;

/** Seconds from a 503's Retry-After header (default 3). */
export function retryAfterMs(error: unknown): number {
    const h = isAxiosError(error) ? error.response?.headers?.['retry-after'] : undefined;
    const s = Number(h);
    return Number.isFinite(s) && s > 0 ? Math.min(s, 30) * 1000 : 3000;
}

export function isBusy(error: unknown): boolean {
    return isAxiosError(error) && error.response?.status === 503;
}

/**
 * Real pages of one block with the engagement's data. Pass a debounced
 * request (null = nothing to preview). A newer key leaves the old request
 * without observers and TanStack aborts it through `signal`. A busy
 * renderer (503) is retried quietly after its Retry-After; any other error
 * is final. The previous pages stay on screen while the next ones load.
 */
export function useBlockPreview(request: BlockPreviewRequest | null) {
    return useQuery<BlockPreview>({
        queryKey: [...PREVIEW_KEY, request],
        queryFn: async ({ signal }) => (await api.post<BlockPreview>('/reports/preview-block', request, { signal })).data,
        enabled: !!request,
        // A render is ~1-2 s of server work: an unchanged block reuses its
        // pages for half an hour. A layout save invalidates (below); a change
        // to the engagement's data marks them out of date
        // (useEngagementChangedSince) and the panel offers "Render again".
        staleTime: 30 * 60_000,
        gcTime: 30 * 60_000,
        placeholderData: (prev) => prev,
        retry: (count, error) => isBusy(error) && count < BUSY_RETRIES,
        retryDelay: (_attempt, error) => retryAfterMs(error),
    });
}

/**
 * When the engagement's data last changed while this hook was mounted
 * (any audited change broadcast on its live channel: a finding, test case,
 * evidence, asset ...), or 0. Cached previews are marked stale without
 * re-rendering, so the next one shown renders fresh and the one on screen
 * can say it is out of date.
 */
export function useEngagementChangedSince(engagementId: string | null | undefined): number {
    const qc = useQueryClient();
    const [changedAt, setChangedAt] = useState(0);
    useCollaboration({
        resourceType: 'engagement', resourceId: engagementId ?? '', enabled: !!engagementId,
        onMessage: (data) => {
            if (data?.type !== 'activity_log' && data?.type !== 'record_updated') return;
            setChangedAt(Date.now());
            void qc.invalidateQueries({ queryKey: PREVIEW_KEY, refetchType: 'none' });
        },
    });
    return changedAt;
}

/** After a layout save: a saved section's preview may now print differently. */
export function useInvalidateBlockPreviews() {
    const qc = useQueryClient();
    return () => qc.invalidateQueries({ queryKey: PREVIEW_KEY });
}
