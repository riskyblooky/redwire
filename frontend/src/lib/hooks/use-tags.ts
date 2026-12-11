import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import type { ListEnvelope } from '@/lib/fetch-page';

export type TagEntityType = 'finding' | 'testcase' | 'engagement';

export interface Tag {
    id: string;
    name: string;
    color: string | null;
    entity_type: TagEntityType;
    created_at: string;
}

export function useTags(entityType?: TagEntityType) {
    return useQuery<Tag[]>({
        queryKey: ['tags', entityType ?? 'all'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<Tag>>('/tags', {
                params: entityType ? { entity_type: entityType } : undefined,
            });
            return data.items;
        },
    });
}

export function useCreateTag() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (tagData: { name: string; color?: string; entity_type?: TagEntityType }) => {
            const { data } = await api.post<Tag>('/tags', tagData);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['tags'] });
        },
    });
}

export function useUpdateTag() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...tagData }: { id: string; name?: string; color?: string }) => {
            const { data } = await api.put<Tag>(`/tags/${id}`, tagData);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['tags'] });
        },
    });
}

export function useDeleteTag() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/tags/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['tags'] });
        },
    });
}
