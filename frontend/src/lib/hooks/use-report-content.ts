/**
 * The report content library (GET/POST/PUT/DELETE /report-content):
 * reusable text a report layout's text block can link to — methodology,
 * severity definitions, legal paragraphs. A linked block prints the item's
 * current text. docs/report-engine-weasyprint.md 9.5.
 *
 * Any user can read the library; changing it needs the global
 * manage_report_layout_templates permission. System items (seeded by
 * RedWire) can be edited but not deleted. Deleting an item copies its text
 * into every block that linked it, so no report loses the text.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';

export interface ReportContentItem {
    id: string;
    name: string;
    description?: string | null;
    content: string;
    tags?: string[] | null;
    is_system: boolean;
    slug?: string | null;
    used_in_layouts: number;
    used_in_templates: number;
    created_at: string;
    updated_at: string;
    created_by?: string | null;
    updated_by?: string | null;
}

export interface ReportContentItemInput {
    name?: string;
    description?: string | null;
    content?: string;
    tags?: string[] | null;
}

const KEY = 'report-content';

export function useReportContentItems(q?: string) {
    return useQuery({
        queryKey: [KEY, 'list', q ?? ''],
        queryFn: async () => (await api.get<ReportContentItem[]>('/report-content', { params: q ? { q } : undefined })).data,
        staleTime: 30_000,
    });
}

export function useReportContentItem(id: string | null | undefined) {
    return useQuery({
        queryKey: [KEY, 'item', id],
        queryFn: async () => (await api.get<ReportContentItem>(`/report-content/${encodeURIComponent(id!)}`)).data,
        enabled: !!id,
        staleTime: 30_000,
    });
}

export function useCreateReportContentItem() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (data: ReportContentItemInput & { name: string }) =>
            (await api.post<ReportContentItem>('/report-content', data)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    });
}

export function useUpdateReportContentItem() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, data }: { id: string; data: ReportContentItemInput }) =>
            (await api.put<ReportContentItem>(`/report-content/${encodeURIComponent(id)}`, data)).data,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: [KEY] });
            qc.invalidateQueries({ queryKey: ['report-preflight'] });
        },
    });
}

export function useDeleteReportContentItem() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/report-content/${encodeURIComponent(id)}`); },
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: [KEY] });
            // Linked blocks now hold the text themselves.
            qc.invalidateQueries({ queryKey: ['report-layouts'] });
            qc.invalidateQueries({ queryKey: ['report-layout-templates'] });
        },
    });
}
