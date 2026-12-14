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

/** How many records carry a tag, counting only records in engagements the
 *  caller can view (GET /tags?with_usage=true). */
export interface TagUsage {
    findings: number;
    testcases: number;
    engagements: number;
    total: number;
}

export interface TagWithUsage extends Tag {
    usage: TagUsage;
}

/** Every tag with its usage counts (the Tags page). */
export function useTagsWithUsage() {
    return useQuery<TagWithUsage[]>({
        queryKey: ['tags', 'usage'],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<TagWithUsage>>('/tags', { params: { with_usage: true } });
            return data.items;
        },
    });
}

/** The case- and separator-insensitive form of a tag name, as the backend
 *  compares them (routers/tags.py tag_key): "SQLi" / "sqli" and
 *  "SQL Injection" / "sql-injection" / "SQL_INJECTION" are one name. */
export function tagKey(name: string): string {
    return name.trim().toUpperCase().replace(/[-_]/g, ' ').split(/\s+/).filter(Boolean).join('_');
}

/** POST /tags/{id}/merge: every record carrying ``id`` carries ``intoId``
 *  instead, and ``id`` is deleted. Records' tags change, so their lists
 *  refetch too. */
export function useMergeTag() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, intoId }: { id: string; intoId: string }) => {
            const { data } = await api.post<Tag>(`/tags/${id}/merge`, { into_tag_id: intoId });
            return data;
        },
        onSuccess: () => {
            for (const key of ['tags', 'findings', 'testcases', 'engagements']) {
                queryClient.invalidateQueries({ queryKey: [key] });
            }
        },
    });
}
