import { useQuery } from '@tanstack/react-query';
import api from '../api';

export interface AiStatus {
    enabled: boolean;
    model: string;
    chatbot_enabled: boolean;
    mcp_enabled: boolean;
    mcp_url: string;
}

/** Whether AI features are switched on (admin setting); shared by every AI surface. */
export function useAiStatus(enabled = true) {
    return useQuery<AiStatus>({
        queryKey: ['ai', 'status'],
        queryFn: async () => (await api.get<AiStatus>('/ai/settings/status')).data,
        staleTime: 60_000,
        retry: false,
        enabled,
    });
}

/** MCP server health, proxied through the backend (avoids CORS / network
 *  issues reaching the MCP container). Polled every 30s while enabled. */
export function useMcpHealth(enabled = true) {
    return useQuery<{ status: string }>({
        queryKey: ['mcp', 'health'],
        queryFn: async () => (await api.get<{ status: string }>('/ai/mcp/health')).data,
        staleTime: 30_000,
        refetchInterval: 30_000,
        retry: false,
        enabled,
    });
}
