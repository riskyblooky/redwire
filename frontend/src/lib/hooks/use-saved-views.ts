import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '../fetch-page';
import type { ListResource } from '../list-filters';

/** A personal named filter set for one of the global lists. ``query`` is
 *  the list's URL query string (see ``savedViewQuery``); opening the view
 *  is navigating to ``/<resource>?<query>``. */
export interface SavedView {
    id: string;
    resource: ListResource;
    name: string;
    query: string;
    pinned: boolean;
    sort_order: number;
    created_at: string;
    updated_at: string;
}

export interface SavedViewCreate {
    resource: ListResource;
    name: string;
    query: string;
    pinned?: boolean;
}

export interface SavedViewUpdate {
    id: string;
    name?: string;
    query?: string;
    pinned?: boolean;
    sort_order?: number;
}

const KEY = ['saved-views'];

/** The caller's saved views (all lists, or one), in their order. */
export function useSavedViews(resource?: ListResource, enabled: boolean = true) {
    return useQuery({
        enabled,
        queryKey: [...KEY, resource ?? 'all'],
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<SavedView>>('/saved-views', {
                params: resource ? { resource } : undefined,
            });
            return data.items;
        },
        staleTime: 30_000,
    });
}

/** The href that opens a view. */
export function savedViewHref(view: Pick<SavedView, 'resource' | 'query'>): string {
    return view.query ? `/${view.resource}?${view.query}` : `/${view.resource}`;
}

export function useCreateSavedView() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: SavedViewCreate) => (await api.post<SavedView>('/saved-views', body)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
    });
}

export function useUpdateSavedView() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...body }: SavedViewUpdate) => (await api.put<SavedView>(`/saved-views/${id}`, body)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
    });
}

export function useDeleteSavedView() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/saved-views/${id}`); },
        onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
    });
}
