import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';

/** Admin → Email → Templates (backend utils/email_templates.py). */
export interface EmailField {
    name: string;
    label: string;
    help: string;
    multiline: boolean;
    required: boolean;
    max_length: number;
    default: string;
    /** The site's text, or null while the default is in use. */
    override: string | null;
}

export interface EmailType {
    key: string;
    label: string;
    description: string;
    security: boolean;
    /** What the email always holds, whatever the text says. */
    locked: string[];
    fields: EmailField[];
    variables: { name: string; description: string }[];
    /** Saved fields that no longer pass the rules; the default is sent. */
    ignored_fields: string[];
    updated_at: string | null;
    updated_by_username: string | null;
}

export interface EmailBranding {
    product_name: string;
    tagline: string;
    footer: string;
    accent: string;
    logo: 'default' | 'custom' | 'none';
    content_level: 'full' | 'minimal';
}

export interface EmailTemplates {
    types: EmailType[];
    branding: EmailBranding;
    branding_defaults: EmailBranding;
    has_custom_logo: boolean;
}

export interface EmailDraft {
    fields: Record<string, string | null>;
    branding: Partial<EmailBranding>;
}

export interface EmailPreview {
    subject: string;
    html: string;
    text: string;
    /** Draft values that can't be saved, by field (`branding.<name>` for branding). */
    errors: Record<string, string>;
}

const BASE = '/admin/email-templates';
const KEY = ['admin', 'email-templates'];

export function useEmailTemplates() {
    return useQuery<EmailTemplates>({
        queryKey: KEY,
        queryFn: async () => (await api.get<EmailTemplates>(BASE)).data,
        staleTime: 30_000,
    });
}

/** The email with example values and the unsaved draft. The last one stays up while the next loads. */
export function useEmailPreview(key: string, draft: EmailDraft, enabled: boolean) {
    return useQuery<EmailPreview>({
        queryKey: [...KEY, 'preview', key, draft],
        queryFn: async () => (await api.post<EmailPreview>(`${BASE}/preview`, { key, ...draft })).data,
        placeholderData: keepPreviousData,
        staleTime: 0,
        gcTime: 0,
        enabled,
    });
}

/** Saves refetch the list and the preview before they resolve, so the form never flashes old values. */
function useTemplateMutation<T>(send: (arg: T) => Promise<unknown>) {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (arg: T) => { await send(arg); },
        onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
    });
}

export const useSaveEmailText = () =>
    useTemplateMutation(({ key, fields }: { key: string; fields: EmailDraft['fields'] }) =>
        api.put(`${BASE}/types/${encodeURIComponent(key)}`, { fields }));

export const useResetEmailText = () =>
    useTemplateMutation((key: string) => api.delete(`${BASE}/types/${encodeURIComponent(key)}`));

export const useSaveEmailBranding = () =>
    useTemplateMutation((branding: Partial<EmailBranding>) => api.put(`${BASE}/branding`, branding));

export const useUploadEmailLogo = () =>
    useTemplateMutation((file: File) => {
        const form = new FormData();
        form.append('file', file);
        return api.post(`${BASE}/logo`, form, { headers: { 'Content-Type': 'multipart/form-data' } });
    });

export const useDeleteEmailLogo = () => useTemplateMutation<void>(() => api.delete(`${BASE}/logo`));

/** Sends the previewed draft to the signed-in admin's own address. */
export function useSendEmailSample() {
    return useMutation({
        mutationFn: async ({ key, draft }: { key: string; draft: EmailDraft }) =>
            (await api.post<{ success: boolean; message: string }>(`${BASE}/types/${encodeURIComponent(key)}/test`, draft)).data,
    });
}
