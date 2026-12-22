import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { LayoutSettings, ReportLayoutTemplate } from '../types';
import type { ReportSectionCreate } from './use-report-layouts';

/** A template block: as a layout's, without an id (an unknown field is a 422). */
export type ReportLayoutTemplateSectionCreate = Omit<ReportSectionCreate, 'id'>;

export interface ReportLayoutTemplateCreate {
    name: string;
    description?: string;
    settings?: LayoutSettings | null;
    engagement_types?: string[] | null;
    sections: ReportLayoutTemplateSectionCreate[];
}

export interface ReportLayoutTemplateUpdate {
    name?: string;
    description?: string;
    settings?: LayoutSettings | null;
    engagement_types?: string[] | null;
    sections?: ReportLayoutTemplateSectionCreate[];
}

export function useReportLayoutTemplates() {
    return useQuery({
        queryKey: ['report-layout-templates'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ReportLayoutTemplate[]>('/report-layout-templates');
            return data;
        },
    });
}

export function useReportLayoutTemplate(id?: string) {
    return useQuery({
        queryKey: ['report-layout-templates', 'detail', id],
        queryFn: async () => {
            const { data } = await api.get<ReportLayoutTemplate>(`/report-layout-templates/${id}`);
            return data;
        },
        enabled: !!id,
    });
}

export function useCreateReportLayoutTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (template: ReportLayoutTemplateCreate) => {
            const { data } = await api.post<ReportLayoutTemplate>('/report-layout-templates', template);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['report-layout-templates'] });
        },
    });
}

/** Save an engagement's saved layout as a template, server side: every block
 *  with its options, marking and page break, and the layout's settings. The
 *  template takes the layout's name. Needs manage_report_layout_templates. */
export function useSaveLayoutAsTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (layoutId: string) => {
            const { data } = await api.post<ReportLayoutTemplate>(`/report-layout-templates/from-layout/${layoutId}`);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['report-layout-templates'] });
        },
    });
}

export function useUpdateReportLayoutTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...template }: { id: string } & ReportLayoutTemplateUpdate) => {
            const { data } = await api.put<ReportLayoutTemplate>(`/report-layout-templates/${id}`, template);
            return data;
        },
        onSuccess: (_data, variables) => {
            queryClient.invalidateQueries({ queryKey: ['report-layout-templates'] });
            queryClient.invalidateQueries({ queryKey: ['report-layout-templates', 'detail', variables.id] });
        },
    });
}

export function useDeleteReportLayoutTemplate() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/report-layout-templates/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['report-layout-templates'] });
        },
    });
}
