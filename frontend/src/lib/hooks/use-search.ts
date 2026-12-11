import { useQuery } from '@tanstack/react-query';
import api from '../api';

export interface SearchResultItem {
    id: string;
    title: string;
    subtitle: string;
    status?: string;
    description?: string;
    extra?: Record<string, string>;
    fields?: Record<string, string>;
    engagement_name?: string;
    /** Where the hit opens (built by the backend, matching lib/resource-link). */
    url: string;
    match_count?: number;
}

export interface SearchResultCategory {
    /** engagements, findings, assets, testcases, clients, vault, notes,
     *  comments, cleanup, evidence, intel, infra, runbooks,
     *  finding_templates, testcase_templates (empty ones are left out). */
    category: string;
    items: SearchResultItem[];
}

export interface SearchResponse {
    query: string;
    parsed_terms: string[];
    results: SearchResultCategory[];
    total: number;
}

export function useGlobalSearch(query: string, sort: string = 'relevance', limit = 10) {
    return useQuery({
        queryKey: ['global-search', query, sort, limit],
        queryFn: async () => {
            const { data } = await api.get<SearchResponse>('/search', {
                params: { q: query, limit, sort },
            });
            return data;
        },
        enabled: query.trim().length > 0,
        staleTime: 30_000,
    });
}
