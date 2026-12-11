import { TAB_ID } from '../tab-id';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

export type VersionedEntity = 'finding' | 'testcase' | 'asset';

const BASE_PATHS: Record<VersionedEntity, string> = {
    finding: 'findings',
    testcase: 'testcases',
    asset: 'assets',
};

export interface VersionSummary {
    id: string;
    version: number;
    changed_fields: string[];
    changed_by: string | null;
    changed_by_username: string | null;
    changed_by_full_name: string | null;
    changed_by_profile_photo: string | null;
    created_at: string;
}

export interface VersionSnapshot extends VersionSummary {
    snapshot: Record<string, unknown>;
}

/**
 * Fetch list of all versions for an entity.
 */
export function useVersionHistory(entityType: VersionedEntity, entityId: string) {
    const basePath = BASE_PATHS[entityType];
    return useQuery<VersionSummary[]>({
        queryKey: ['versions', entityType, entityId],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get(`/${basePath}/${entityId}/versions`);
            return data;
        },
        enabled: !!entityId,
    });
}

/**
 * Fetch the full snapshot of a specific version.
 */
export function useVersionSnapshot(
    entityType: VersionedEntity,
    entityId: string,
    versionId: string | null,
) {
    const basePath = BASE_PATHS[entityType];
    return useQuery<VersionSnapshot>({
        queryKey: ['version-snapshot', entityType, entityId, versionId],
        queryFn: async () => {
            const { data } = await api.get(`/${basePath}/${entityId}/versions/${versionId}`);
            return data;
        },
        enabled: !!entityId && !!versionId,
    });
}

/** Restore an entity to a prior version. The backend snapshots the current
 *  state first, so this is reversible. */
export function useRestoreVersion(entityType: VersionedEntity, entityId: string) {
    const qc = useQueryClient();
    const basePath = BASE_PATHS[entityType];
    return useMutation({
        mutationFn: async (versionId: string) => {
            // X-Tab-Id: this tab's own live editors don't block the restore
            // (the panel reloads them); the same user's other tabs do.
            const { data } = await api.post<{ restored_version: number }>(`/${basePath}/${entityId}/versions/${versionId}/restore`, undefined,
                { headers: { 'X-Tab-Id': TAB_ID } });
            return data;
        },
        onSuccess: () => {
            // Refresh the entity (list + detail via partial match) and its history.
            qc.invalidateQueries({ queryKey: [basePath] });
            qc.invalidateQueries({ queryKey: ['versions', entityType, entityId] });
        },
    });
}
