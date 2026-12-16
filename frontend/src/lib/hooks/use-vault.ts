import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { linkMutationHook } from './use-entity-links';
import type { ListEnvelope } from '@/lib/fetch-page';
import { fetchPage } from '../fetch-page';

// GHSA-fp69-w2mg-4pqp follow-up: the list / get / create / update
// endpoints return only metadata + has_* + password_looks_like_hash —
// never the decrypted username / password / note. The plaintext fields
// live on ``VaultItemReveal`` and are only populated by the dedicated
// reveal endpoint, which writes an ``accessed_vault_secret``
// activity-log row before returning.
export interface VaultItem {
    id: string;
    engagement_id: string;
    name: string;
    item_type: 'CREDENTIAL' | 'KEY' | 'FILE' | 'NOTE';
    has_username: boolean;
    has_password: boolean;
    has_note: boolean;
    // Server-side classification of the encrypted password value —
    // lets the UI surface a "Crack this hash" affordance without
    // forcing a reveal call first.
    password_looks_like_hash: boolean;
    filename?: string;
    file_path?: string;
    description?: string;
    created_at: string;
    updated_at?: string;
    created_by: string;
    created_by_username?: string;
    created_by_profile_photo?: string;
    findings?: { id: string; title: string; severity: string }[];
    testcases?: { id: string; title: string }[];
    assets?: { id: string; name: string; asset_type: string; identifier?: string }[];
}

// Returned by ``GET /vault/{id}/reveal``. Same shape as VaultItem plus
// the three decrypted plaintext fields. Don't cache forever — the
// audit log dedups per (user, item) over 5 minutes, so a stale-cache
// reveal beyond that window won't re-log.
export interface VaultItemReveal extends VaultItem {
    username?: string;
    password?: string;
    note?: string;
}

/** Query parameters of ``GET /vault`` for one server page. */
export interface VaultPageParams {
    engagement_id: string;
    q?: string;
    item_type?: string[];
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    skip: number;
    limit: number;
}

/** One page of vault items (metadata only) and the total matching. Under
 *  ['vault-items', 'engagement', id], so the vault mutations refresh it. */
export function useVaultItemsPage(params: VaultPageParams) {
    return useQuery({
        queryKey: ['vault-items', 'engagement', params.engagement_id, 'page', params],
        queryFn: () => fetchPage<VaultItem>('/vault', { ...params }),
        enabled: !!params.engagement_id,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

/** The engagement's vault count, in all and by type. */
export function useVaultFacets(engagementId: string) {
    return useQuery({
        queryKey: ['vault-items', 'engagement', engagementId, 'facets'],
        queryFn: async () => {
            const { data } = await api.get<{ total: number; types: Record<string, number> }>('/vault/facets', {
                params: { engagement_id: engagementId },
            });
            return data;
        },
        enabled: !!engagementId,
        staleTime: 30_000,
    });
}

/** One vault item (masked, like the list): the vault tab's ?vaultItemId= view
 *  (sidebar pins and recents). Keyed under the engagement's list so its
 *  mutations refresh it too. */
export function useVaultItem(engagementId: string, id: string | null | undefined) {
    return useQuery({
        queryKey: ['vault-items', 'engagement', engagementId, 'item', id],
        queryFn: async () => (await api.get<VaultItem>(`/vault/${encodeURIComponent(id!)}`)).data,
        enabled: !!engagementId && !!id,
        staleTime: 30_000,
        retry: false,
    });
}

export function useVaultItems(engagementId: string, enabled: boolean = true) {
    return useQuery({
        queryKey: ['vault-items', 'engagement', engagementId],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<VaultItem>>(`/vault?engagement_id=${engagementId}`);
            return data.items;
        },
        enabled: !!engagementId && enabled,
    });
}

export const useLinkVaultToFinding = linkMutationHook<{ vaultItemId: string; findingId: string }>('post', p => `/vault/${p.vaultItemId}/findings/${p.findingId}`);

export const useUnlinkVaultFromFinding = linkMutationHook<{ vaultItemId: string; findingId: string }>('delete', p => `/vault/${p.vaultItemId}/findings/${p.findingId}`);

export const useLinkVaultToTestCase = linkMutationHook<{ vaultItemId: string; testcaseId: string }>('post', p => `/vault/${p.vaultItemId}/testcases/${p.testcaseId}`);

export const useUnlinkVaultFromTestCase = linkMutationHook<{ vaultItemId: string; testcaseId: string }>('delete', p => `/vault/${p.vaultItemId}/testcases/${p.testcaseId}`);

export const useLinkVaultToAsset = linkMutationHook<{ vaultItemId: string; assetId: string }>('post', p => `/vault/${p.vaultItemId}/assets/${p.assetId}`);

export const useUnlinkVaultFromAsset = linkMutationHook<{ vaultItemId: string; assetId: string }>('delete', p => `/vault/${p.vaultItemId}/assets/${p.assetId}`);


export interface VaultItemCreate {
    name: string;
    item_type: 'CREDENTIAL' | 'KEY' | 'FILE' | 'NOTE';
    username?: string;
    password?: string;
    note?: string;
    description?: string;
}

export interface VaultItemUpdate {
    name?: string;
    username?: string;
    password?: string;
    note?: string;
    description?: string;
}

function useInvalidateVault(engagementId: string) {
    const queryClient = useQueryClient();
    return () => {
        queryClient.invalidateQueries({ queryKey: ['vault-items', 'engagement', engagementId] });
        queryClient.invalidateQueries({ queryKey: ['engagements', engagementId, 'counts'] });
    };
}

/** Create a vault item; a FILE item goes up as multipart with `file`. */
export function useCreateVaultItem(engagementId: string) {
    const invalidate = useInvalidateVault(engagementId);
    return useMutation({
        mutationFn: async ({ item, file }: { item: VaultItemCreate; file?: File | null }) => {
            if (item.item_type === 'FILE' && file) {
                const form = new FormData();
                form.append('engagement_id', engagementId);
                form.append('name', item.name);
                if (item.description?.trim()) form.append('description', item.description);
                form.append('file', file);
                const { data } = await api.post<VaultItem>('/vault/upload', form, {
                    headers: { 'Content-Type': 'multipart/form-data' },
                });
                return data;
            }
            const { data } = await api.post<VaultItem>('/vault', { ...item, engagement_id: engagementId });
            return data;
        },
        onSuccess: invalidate,
    });
}

export function useUpdateVaultItem(engagementId: string) {
    const invalidate = useInvalidateVault(engagementId);
    return useMutation({
        mutationFn: async ({ id, ...patch }: VaultItemUpdate & { id: string }) => {
            const { data } = await api.put<VaultItem>(`/vault/${id}`, patch);
            return data;
        },
        onSuccess: invalidate,
    });
}

export function useDeleteVaultItem(engagementId: string) {
    const invalidate = useInvalidateVault(engagementId);
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/vault/${id}`); },
        onSuccess: invalidate,
    });
}

/** Decrypted fields for one item. Deliberately not a cached query: every
 *  reveal is an audited read (`accessed_vault_secret`), made on demand. */
export async function revealVaultItem(id: string): Promise<VaultItemReveal> {
    const { data } = await api.get<VaultItemReveal>(`/vault/${id}/reveal`);
    return data;
}

/** A FILE item's bytes, for a save-only download. */
export async function downloadVaultFile(id: string): Promise<Blob> {
    const { data } = await api.get<Blob>(`/vault/${id}/download`, { responseType: 'blob' });
    return data;
}
