import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import {
    DEFAULT_TEMPLATE_WORKFLOW,
    type TemplateLibrary, type TemplateStatusDisplay, type TemplateWorkflow,
} from '../template-status';
import type { TemplateStatus } from '../types';

export type { TemplateLibrary, TemplateWorkflow };

const KEY = ['template-workflow'];

function useTemplateWorkflowQuery() {
    return useQuery({
        queryKey: KEY,
        queryFn: async () => (await api.get<TemplateWorkflow>('/template-workflow')).data,
        staleTime: 60_000,
    });
}

/** Template status labels / colours and the per-library review policy
 *  (the built-in defaults until loaded, or when the load failed: the
 *  settings form checks ``isError`` so it never saves those defaults). */
export function useTemplateWorkflow(): TemplateWorkflow & {
    isLoading: boolean; isError: boolean; error: unknown; refetch: () => unknown;
} {
    const { data, isLoading, isError, error, refetch } = useTemplateWorkflowQuery();
    return { ...(data ?? DEFAULT_TEMPLATE_WORKFLOW), isLoading, isError, error, refetch };
}

export function useUpdateTemplateWorkflow() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: {
            statuses?: Partial<Record<TemplateStatus, Partial<TemplateStatusDisplay>>>;
            require_review?: Partial<Record<TemplateLibrary, boolean>>;
        }) => (await api.put<TemplateWorkflow>('/template-workflow', body)).data,
        onSuccess: (data) => qc.setQueryData(KEY, data),
    });
}
