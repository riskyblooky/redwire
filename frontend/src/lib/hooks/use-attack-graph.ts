import { useQuery } from '@tanstack/react-query';
import api from '../api';

// ── Types ──
export interface GraphNodeData {
    label: string;
    subtitle?: string;
    severity?: string;
    status?: string;
    assetType?: string;
    inScope?: boolean;
    isPwned?: boolean;
    entityId?: string;
    [key: string]: unknown;
}

export interface GraphData {
    nodes: Array<{
        id: string;
        type: string;
        data: GraphNodeData;
    }>;
    edges: Array<{
        id: string;
        source: string;
        target: string;
        label?: string;
        kind?: string; // 'chain' causal | 'hierarchy' testcase parent→child | undefined factual association
    }>;
    pinned_positions?: Record<string, { x: number; y: number }> | null;
    pinned_by?: string | null;
    pinned_at?: string | null;
}

export interface SavedLayout {
    id: string;
    name: string;
    is_active: boolean;
    pinned_by: string;
    pinned_by_username: string | null;
    pinned_by_full_name: string | null;
    pinned_by_profile_photo: string | null;
    pinned_at: string;
}

type Positions = Record<string, { x: number; y: number }>;

export function useAttackGraph(engagementId: string) {
    return useQuery<GraphData>({
        queryKey: ['attack-graph', engagementId],
        queryFn: async () => (await api.get(`/engagements/${engagementId}/attack-graph`)).data,
    });
}

export function useGraphLayouts(engagementId: string) {
    return useQuery<SavedLayout[]>({
        queryKey: ['attack-graph-layouts', engagementId],
        queryFn: async () => (await api.get(`/engagements/${engagementId}/attack-graph/layouts`)).data,
        staleTime: 30_000,
    });
}

/**
 * Attack-graph writes. Plain calls rather than mutation hooks: the graph
 * snapshots node positions before each refetch so nothing jumps, so the
 * component orders the refresh itself.
 */
export function attackGraphApi(engagementId: string) {
    const base = `/engagements/${engagementId}/attack-graph`;
    return {
        saveLayout: (name: string, positions: Positions) =>
            api.post(`${base}/layouts`, { name, positions, make_active: true }),
        activateLayout: (layoutId: string) => api.post(`${base}/layouts/${layoutId}/activate`),
        renameLayout: (layoutId: string, name: string) => api.put(`${base}/layouts/${layoutId}`, { name }),
        deleteLayout: (layoutId: string) => api.delete(`${base}/layouts/${layoutId}`),
        /** Pin positions for every user, or unpin. */
        pin: (positions: Positions) => api.put(`${base}/layout`, { positions }),
        unpin: () => api.delete(`${base}/layout`),
        addAttacker: (name: string, point_of_presence: string) =>
            api.post(`${base}/attackers`, { name, point_of_presence }),
        deleteAttacker: (attackerId: string) => api.delete(`${base}/attackers/${attackerId}`),
        connect: (attackerId: string, target_node_id: string, target_node_type: string) =>
            api.post(`${base}/attackers/${attackerId}/edges`, { target_node_id, target_node_type }),
        disconnect: (attackerId: string, edgeId: string) => api.delete(`${base}/attackers/${attackerId}/edges/${edgeId}`),
    };
}
