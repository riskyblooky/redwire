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
