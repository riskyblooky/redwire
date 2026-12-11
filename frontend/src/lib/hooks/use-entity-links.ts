'use client';

import { useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

/**
 * Refresh the per-engagement lists that embed other records' links or titles
 * (vault items, cleanup artifacts, evidence, the intel/infra link map). They
 * live under their own roots, so a finding / test case / asset change that
 * shows up in them has to name them. Scoped to one engagement when known.
 */
export function invalidateLinkedLists(queryClient: QueryClient, engagementId?: string) {
    for (const root of ['vault-items', 'cleanup-artifacts', 'evidence', 'intel-infra-links']) {
        queryClient.invalidateQueries({ queryKey: engagementId ? [root, 'engagement', engagementId] : [root] });
    }
}

// ─── Generic factory ────────────────────────────────────────────────────────

/**
 * A link / unlink mutation for `path(params)`. Every link touches two
 * records' embedded link lists (findings, test cases, assets, vault items,
 * cleanup artifacts) and the attack graph, so those refresh. Links don't
 * move the engagement's counts, so the ['engagements'] tree is left alone.
 */
export function linkMutationHook<P>(method: 'post' | 'delete', path: (p: P) => string) {
    return function useLinkMutation() {
        const queryClient = useQueryClient();
        return useMutation({
            mutationFn: async (params: P) => {
                await api[method](path(params));
            },
            onSuccess: () => {
                for (const queryKey of [['findings'], ['testcases'], ['assets'], ['vault-items'], ['cleanup-artifacts'], ['attack-graph']]) {
                    queryClient.invalidateQueries({ queryKey });
                }
            },
        });
    };
}

type EntityLink = { entityId: string; resourceId: string };
const createLinkHook = (entityPath: string, resourcePath: string) =>
    linkMutationHook<EntityLink>('post', p => `${entityPath}/${p.entityId}/${resourcePath}/${p.resourceId}`);
const createUnlinkHook = (entityPath: string, resourcePath: string) =>
    linkMutationHook<EntityLink>('delete', p => `${entityPath}/${p.entityId}/${resourcePath}/${p.resourceId}`);

// ─── Finding links ───────────────────────────────────────────────────────────

export const useLinkFindingToTestCase   = createLinkHook('/findings', 'testcases');
export const useUnlinkFindingFromTestCase = createUnlinkHook('/findings', 'testcases');

export const useLinkFindingToVaultItem   = createLinkHook('/findings', 'vault-items');
export const useUnlinkFindingFromVaultItem = createUnlinkHook('/findings', 'vault-items');

export const useLinkFindingToCleanup   = createLinkHook('/findings', 'cleanup-artifacts');
export const useUnlinkFindingFromCleanup = createUnlinkHook('/findings', 'cleanup-artifacts');

// ─── TestCase links ──────────────────────────────────────────────────────────

export const useLinkTestCaseToFinding   = createLinkHook('/testcases', 'findings');
export const useUnlinkTestCaseFromFinding = createUnlinkHook('/testcases', 'findings');

export const useLinkTestCaseToAsset   = createLinkHook('/testcases', 'assets');
export const useUnlinkTestCaseFromAsset = createUnlinkHook('/testcases', 'assets');

export const useLinkTestCaseToVaultItem   = createLinkHook('/testcases', 'vault-items');
export const useUnlinkTestCaseFromVaultItem = createUnlinkHook('/testcases', 'vault-items');

export const useLinkTestCaseToCleanup   = createLinkHook('/testcases', 'cleanup-artifacts');
export const useUnlinkTestCaseFromCleanup = createUnlinkHook('/testcases', 'cleanup-artifacts');

// ─── Asset links ─────────────────────────────────────────────────────────────

export const useLinkAssetToFinding   = createLinkHook('/assets', 'findings');
export const useUnlinkAssetFromFinding = createUnlinkHook('/assets', 'findings');

export const useLinkAssetToTestCase   = createLinkHook('/assets', 'testcases');
export const useUnlinkAssetFromTestCase = createUnlinkHook('/assets', 'testcases');

export const useLinkAssetToVaultItem   = createLinkHook('/assets', 'vault-items');
export const useUnlinkAssetFromVaultItem = createUnlinkHook('/assets', 'vault-items');

export const useLinkAssetToCleanup   = createLinkHook('/assets', 'cleanup-artifacts');
export const useUnlinkAssetFromCleanup = createUnlinkHook('/assets', 'cleanup-artifacts');
