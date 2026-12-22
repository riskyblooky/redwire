import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { LayoutSettings, ReportLayout, SectionType } from '../types';

/** A block as a layout save sends it. Options are validated against the
 *  kind's schema (422 naming the block and the option). */
export interface ReportSectionCreate {
    /** Existing section id — updated in place so its review threads stay attached. */
    id?: string;
    /** Required in practice; only a copy of a pre-block section omits it
     *  and sends `section_type` (the server expands it). */
    block_type?: string;
    section_type?: SectionType;
    title: string;
    content?: string;
    sort_order: number;
    /** Only the options that differ from the defaults (null: none). */
    options?: Record<string, unknown> | null;
    content_ref_id?: string | null;
    classification_level?: string | null;
    classification_suffix?: string | null;
    page_break_before?: boolean | null;
}

export interface ReportLayoutCreate {
    name: string;
    is_default?: boolean;
    settings?: LayoutSettings | null;
    sections: ReportSectionCreate[];
}

export interface ReportLayoutUpdate {
    name?: string;
    is_default?: boolean;
    settings?: LayoutSettings | null;
    sections?: ReportSectionCreate[];
    /** updated_at as loaded; required with `sections` (409 if it moved). */
    expected_updated_at?: string;
}

export function useReportLayouts(engagementId?: string) {
    return useQuery({
        queryKey: ['report-layouts', engagementId],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ReportLayout[]>(`/engagements/${engagementId}/report-layouts`);
            return data;
        },
        enabled: !!engagementId,
    });
}

export function useCreateReportLayout() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ engagementId, ...layout }: { engagementId: string } & ReportLayoutCreate) => {
            const { data } = await api.post<ReportLayout>(`/engagements/${engagementId}/report-layouts`, layout);
            return data;
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['report-layouts', variables.engagementId] });
            queryClient.invalidateQueries({ queryKey: ['report-preflight', variables.engagementId] });
        },
    });
}

export function useUpdateReportLayout() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ engagementId, layoutId, ...layout }: { engagementId: string; layoutId: string } & ReportLayoutUpdate) => {
            const { data } = await api.put<ReportLayout>(`/engagements/${engagementId}/report-layouts/${layoutId}`, layout);
            return data;
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['report-layouts', variables.engagementId] });
            queryClient.invalidateQueries({ queryKey: ['report-preflight', variables.engagementId] });
        },
    });
}

export function useDeleteReportLayout() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ engagementId, layoutId }: { engagementId: string; layoutId: string }) => {
            await api.delete(`/engagements/${engagementId}/report-layouts/${layoutId}`);
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['report-layouts', variables.engagementId] });
            queryClient.invalidateQueries({ queryKey: ['report-preflight', variables.engagementId] });
        },
    });
}

export function useImportLayoutFromTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ engagementId, templateId }: { engagementId: string; templateId: string }) => {
            const { data } = await api.post<ReportLayout>(`/engagements/${engagementId}/report-layouts/from-template/${templateId}`);
            return data;
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['report-layouts', variables.engagementId] });
            queryClient.invalidateQueries({ queryKey: ['report-preflight', variables.engagementId] });
        },
    });
}
