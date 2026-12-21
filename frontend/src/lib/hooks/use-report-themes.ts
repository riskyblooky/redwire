import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';

export type FontPair = 'classic' | 'formal' | 'modern';
export type CoverStyle = 'dark' | 'light' | 'band' | 'image';
export type Density = 'compact' | 'normal' | 'spacious';

/** A contrast check that failed (saved anyway: a brand guide may insist). */
export interface ThemeWarning {
    token: string;
    foreground: string;
    background: string;
    ratio: number;
    minimum: number;
    message: string;
}

/** Unsaved theme values sent to /report-themes/derive and /preview. */
export interface ThemePreviewValues {
    brand_color?: string | null;
    font_pair?: FontPair | null;
    cover_style?: CoverStyle | null;
    density?: Density | null;
    advanced?: Record<string, string | number> | null;
    logo_base64?: string | null;
    logo_scale?: number | null;
    cover_background_base64?: string | null;
    cover_title?: string | null;
    cover_subtitle?: string | null;
    page_size?: 'letter' | 'a4' | null;
    show_cover_page?: boolean | null;
    show_page_numbers?: boolean | null;
    show_page_x_of_y?: boolean | null;
    footer_text?: string | null;
    header_left?: string | null;
    header_center?: string | null;
    header_right?: string | null;
    footer_left?: string | null;
    footer_center?: string | null;
    footer_right?: string | null;
    marking_profile_id?: string | null;
}

export interface ThemeDerived {
    /** Token name (no leading --) → CSS value, after overrides. */
    tokens: Record<string, string>;
    warnings: ThemeWarning[];
    choices: Record<string, string>;
}

export interface ThemePreviewPage {
    number: number;
    width: number;
    height: number;
    /** data:image/webp;base64,... */
    image: string;
}

export interface ThemePreview {
    pages: ThemePreviewPage[];
    page_count: number;
    warnings: ThemeWarning[];
    render_ms: number;
}

export interface ReportTheme {
    id: string;
    name: string;
    description?: string;
    primary_color: string;
    secondary_color: string;
    header_text_color: string;
    body_text_color: string;
    table_header_bg: string;
    table_header_text: string;
    font_family: string;
    font_size_body: number;
    font_size_heading: number;
    logo_base64?: string | null;
    logo_scale?: number | null;
    show_page_numbers: boolean;
    show_cover_page: boolean;
    cover_title: string;
    header_text?: string;
    footer_text?: string;
    page_size: string;
    is_default: boolean;
    /** The built-in fallback theme: it can't be deleted. */
    is_system?: boolean;
    // Deepened appearance controls (nullable; generator falls back to defaults)
    severity_critical_color?: string | null;
    severity_high_color?: string | null;
    severity_medium_color?: string | null;
    severity_low_color?: string | null;
    severity_info_color?: string | null;
    table_zebra_enabled?: boolean | null;
    table_alt_row_bg?: string | null;
    table_grid_color?: string | null;
    header_left?: string | null;
    header_center?: string | null;
    header_right?: string | null;
    footer_left?: string | null;
    footer_center?: string | null;
    footer_right?: string | null;
    show_page_x_of_y?: boolean | null;
    cover_template?: string | null;
    cover_background_base64?: string | null;
    cover_subtitle?: string | null;
    report_reference?: string | null;
    report_version?: string | null;
    show_evidence_filenames?: boolean | null;
    show_finding_severity_bar?: boolean | null;
    /** Risk-overview charts page (PDF) / overview charts (HTML); null = on. */
    show_risk_overview?: boolean | null;
    /** Attack graph page and per-finding attack paths; null = on. */
    show_attack_graph?: boolean | null;
    show_section_title_background?: boolean | null;
    // ── v2: the new PDF engine's theme (five choices + token overrides)
    brand_color?: string | null;
    font_pair?: FontPair | null;
    cover_style?: CoverStyle | null;
    density?: Density | null;
    /** Token name (no leading --) → value; validated by the API. */
    advanced?: Record<string, string | number> | null;
    /** 1 = old columns only; 2 = the v2 fields are set. */
    schema_version?: number;
    /** Contrast warnings for the v2 look (filled on get / save). */
    warnings?: ThemeWarning[];
    created_at: string;
    updated_at: string;
}

export interface ReportThemeCreate {
    name: string;
    description?: string | null;  // null clears on update
    primary_color?: string;
    secondary_color?: string;
    header_text_color?: string;
    body_text_color?: string;
    table_header_bg?: string;
    table_header_text?: string;
    font_family?: string;
    font_size_body?: number;
    font_size_heading?: number;
    logo_base64?: string | null;
    logo_scale?: number | null;
    show_page_numbers?: boolean;
    show_cover_page?: boolean;
    cover_title?: string;
    header_text?: string;
    footer_text?: string;
    page_size?: string;
    is_default?: boolean;
    severity_critical_color?: string | null;
    severity_high_color?: string | null;
    severity_medium_color?: string | null;
    severity_low_color?: string | null;
    severity_info_color?: string | null;
    table_zebra_enabled?: boolean | null;
    table_alt_row_bg?: string | null;
    table_grid_color?: string | null;
    header_left?: string | null;
    header_center?: string | null;
    header_right?: string | null;
    footer_left?: string | null;
    footer_center?: string | null;
    footer_right?: string | null;
    show_page_x_of_y?: boolean | null;
    cover_template?: string | null;
    cover_background_base64?: string | null;
    cover_subtitle?: string | null;
    report_reference?: string | null;
    report_version?: string | null;
    show_evidence_filenames?: boolean | null;
    show_finding_severity_bar?: boolean | null;
    /** Risk-overview charts page (PDF) / overview charts (HTML); null = on. */
    show_risk_overview?: boolean | null;
    /** Attack graph page and per-finding attack paths; null = on. */
    show_attack_graph?: boolean | null;
    show_section_title_background?: boolean | null;
    brand_color?: string | null;
    font_pair?: FontPair | null;
    cover_style?: CoverStyle | null;
    density?: Density | null;
    advanced?: Record<string, string | number> | null;
}

export interface ReportThemeUpdate extends Partial<ReportThemeCreate> { }

export function useReportThemes() {
    return useQuery<ReportTheme[]>({
        queryKey: ['report-themes'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get('/report-themes');
            return data;
        },
    });
}

export function useReportTheme(id: string | null) {
    return useQuery<ReportTheme>({
        queryKey: ['report-themes', id],
        queryFn: async () => {
            const { data } = await api.get(`/report-themes/${id}`);
            return data;
        },
        enabled: !!id,
    });
}

export function useCreateReportTheme() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (data: ReportThemeCreate) => {
            const { data: res } = await api.post('/report-themes', data);
            return res as ReportTheme;
        },
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['report-themes'] }),
    });
}

export function useUpdateReportTheme() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...data }: ReportThemeUpdate & { id: string }) => {
            const { data: res } = await api.put(`/report-themes/${id}`, data);
            return res as ReportTheme;
        },
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['report-themes'] }),
    });
}

export function useDeleteReportTheme() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/report-themes/${id}`);
        },
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['report-themes'] }),
    });
}

/** A query-key stand-in for an image data URI: hashing a 2 MB string on
 *  every render would be wasteful; length plus tail is unique enough. */
function imageKey(uri?: string | null) {
    return uri ? `${uri.length}:${uri.slice(-48)}` : null;
}

function previewKey(values: ThemePreviewValues | null) {
    if (!values) return null;
    return { ...values, logo_base64: imageKey(values.logo_base64),
        cover_background_base64: imageKey(values.cover_background_base64) };
}

/** Tokens + contrast warnings for unsaved values (the backend derives them,
 *  so there is one implementation). Pass already-debounced values. */
export function useThemeDerive(values: ThemePreviewValues | null) {
    return useQuery<ThemeDerived>({
        queryKey: ['report-themes', 'derive', previewKey(values)],
        queryFn: async ({ signal }) => {
            const { data } = await api.post('/report-themes/derive', values, { signal });
            return data;
        },
        enabled: !!values,
        staleTime: Infinity,
        placeholderData: (prev) => prev,
        retry: false,
    });
}

/** Real pages of the built-in sample, rendered by the new PDF engine with
 *  unsaved values. Pass debounced values (the editor waits 800 ms): a new
 *  key leaves the old request without observers and TanStack aborts it
 *  through `signal`, so an overtaken preview is cancelled. The previous
 *  pages stay on screen while the next ones load. */
export function useThemePreview(values: ThemePreviewValues | null) {
    return useQuery<ThemePreview>({
        queryKey: ['report-themes', 'preview', previewKey(values)],
        queryFn: async ({ signal }) => {
            const { data } = await api.post('/report-themes/preview', values, { signal });
            return data;
        },
        enabled: !!values,
        staleTime: Infinity,
        gcTime: 60_000,
        placeholderData: (prev) => prev,
        retry: false,
    });
}
