import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';

/** One admin-customisable AI prompt (backend utils/ai_prompts.py). */
export interface AiPrompt {
    key: string;
    group: string;
    label: string;
    description: string;
    /** The shipped default text. */
    default: string;
    /** The admin's override, or null while the default is in use. */
    override: string | null;
    updated_at: string | null;
    updated_by_username: string | null;
}

export interface AiPromptPlaceholder {
    name: string;
    description: string;
}

export interface AiPromptCatalog {
    prompts: AiPrompt[];
    placeholders: AiPromptPlaceholder[];
    max_length: number;
}

export function useAiPrompts(enabled = true) {
    return useQuery<AiPromptCatalog>({
        queryKey: ['ai-prompts'],
        queryFn: async () => (await api.get<AiPromptCatalog>('/ai/prompts')).data,
        staleTime: 30_000,
        enabled,
    });
}

export function useUpdateAiPrompt() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ key, text }: { key: string; text: string }) =>
            (await api.put<AiPrompt>(`/ai/prompts/${encodeURIComponent(key)}`, { text })).data,
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['ai-prompts'] }),
    });
}

/** Remove the override so the shipped default is used again. */
export function useResetAiPrompt() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (key: string) => {
            await api.delete(`/ai/prompts/${encodeURIComponent(key)}`);
        },
        onSuccess: () => queryClient.invalidateQueries({ queryKey: ['ai-prompts'] }),
    });
}
