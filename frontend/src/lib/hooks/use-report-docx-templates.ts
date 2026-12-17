import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { downloadBlob, filenameFromDisposition } from '../download';

/** A customer Word (.docx) report template (docxtpl / Jinja). */
export interface ReportDocxTemplate {
    id: string;
    name: string;
    description: string | null;
    client_id: string | null;
    client_name: string | null;
    /** Linked to a client the reader can't see: client_id and client_name are withheld. */
    client_hidden: boolean;
    original_filename: string;
    file_size: number;
    sha256: string;
    is_default: boolean;
    last_validated_at: string | null;
    /** The last sample render's problem and package warnings; null when clean. */
    validation_error: string | null;
    validation_status: 'ok' | 'warning' | 'unvalidated';
    /** Listed for an engagement: linked to that engagement's client. */
    client_linked: boolean;
    created_at: string;
    updated_at: string;
    created_by: string | null;
    created_by_username?: string | null;
    created_by_full_name?: string | null;
    updated_by: string | null;
    updated_by_username?: string | null;
    updated_by_full_name?: string | null;
}

export interface ReportDocxTemplateUpdate {
    name?: string;
    description?: string | null;
    client_id?: string | null;
    is_default?: boolean;
}

export interface DocxTemplateVariable {
    path: string;
    type: string;
    description: string;
    example: unknown;
    snippet: string;
}

export interface DocxTemplateVariables {
    variables: DocxTemplateVariable[];
    notes: string[];
}

const KEY = 'report-docx-templates';

/** The library. `engagement_id` lists it for that engagement's report: its
 *  client's templates first (newest first, `client_linked`), then the rest. */
export function useReportDocxTemplates(params?: { client_id?: string; engagement_id?: string }, enabled = true) {
    return useQuery({
        queryKey: [KEY, params ?? {}],
        queryFn: async () => (await api.get<ReportDocxTemplate[]>('/report-docx-templates', { params })).data,
        staleTime: 30_000,
        enabled,
    });
}

export function useDocxTemplateVariables(enabled = true) {
    return useQuery({
        queryKey: [KEY, 'variables'],
        queryFn: async () => (await api.get<DocxTemplateVariables>('/report-docx-templates/variables')).data,
        staleTime: 5 * 60_000,
        enabled,
    });
}

export function useUploadDocxTemplate() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (input: { file: File; name: string; description?: string; client_id?: string | null }) => {
            const form = new FormData();
            form.append('file', input.file, input.file.name);
            form.append('name', input.name);
            if (input.description) form.append('description', input.description);
            if (input.client_id) form.append('client_id', input.client_id);
            return (await api.post<ReportDocxTemplate>('/report-docx-templates', form, {
                headers: { 'Content-Type': 'multipart/form-data' },
            })).data;
        },
        onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    });
}

export function useReplaceDocxTemplateFile() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, file }: { id: string; file: File }) => {
            const form = new FormData();
            form.append('file', file, file.name);
            return (await api.put<ReportDocxTemplate>(`/report-docx-templates/${id}/file`, form, {
                headers: { 'Content-Type': 'multipart/form-data' },
            })).data;
        },
        onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    });
}

export function useUpdateDocxTemplate() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, data }: { id: string; data: ReportDocxTemplateUpdate }) =>
            (await api.put<ReportDocxTemplate>(`/report-docx-templates/${id}`, data)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    });
}

export function useDeleteDocxTemplate() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/report-docx-templates/${id}`); },
        onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    });
}

export function useValidateDocxTemplate() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) =>
            (await api.post<ReportDocxTemplate>(`/report-docx-templates/${id}/validate`)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    });
}

async function downloadFrom(path: string, fallback: string) {
    const res = await api.get(path, { responseType: 'blob' });
    const name = filenameFromDisposition(String(res.headers['content-disposition'] ?? ''), fallback);
    downloadBlob(res.data as Blob, name);
}

/** Download a template's file through the authenticated API. */
export function downloadDocxTemplate(t: Pick<ReportDocxTemplate, 'id' | 'original_filename'>) {
    return downloadFrom(`/report-docx-templates/${t.id}/download`, t.original_filename || 'template.docx');
}

/** Download the built-in starter template. */
export function downloadDocxStarterTemplate() {
    return downloadFrom('/report-docx-templates/starter', 'redwire-starter-template.docx');
}
