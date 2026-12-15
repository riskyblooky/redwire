'use client';

import { keepPreviousData, useQuery } from '@tanstack/react-query';
import api from '@/lib/api';
import type { HelpSection } from '@/lib/help';

export type { HelpSection };

export interface HelpDocMeta {
    slug: string;
    title: string;
    description: string;
    admin_only: boolean;
}

export interface HelpDoc {
    slug: string;
    title: string;
    content: string;
    /** Headings (levels 1-3) with the anchors to stamp on them. */
    sections: HelpSection[];
}

export interface HelpSearchHit {
    doc: string;
    doc_title: string;
    heading: string;
    anchor: string;
    level: number;
    snippet: string;
}

/** Guides the current user may read (admin guides are hidden server-side). */
export function useHelpDocs() {
    return useQuery<HelpDocMeta[]>({
        queryKey: ['help', 'docs'],
        queryFn: async () => (await api.get<HelpDocMeta[]>('/help/docs')).data,
        staleTime: 5 * 60_000,
    });
}

/** One guide's rendered Markdown content. */
export function useHelpDoc(slug: string | null | undefined) {
    return useQuery<HelpDoc>({
        queryKey: ['help', 'doc', slug],
        queryFn: async () => (await api.get<HelpDoc>(`/help/docs/${encodeURIComponent(slug ?? '')}`)).data,
        enabled: !!slug,
        staleTime: 5 * 60_000,
    });
}

/** Sections matching `q` across every guide the user may read (2+ characters). */
export function useHelpSearch(q: string) {
    const term = q.trim();
    return useQuery<HelpSearchHit[]>({
        queryKey: ['help', 'search', term],
        queryFn: async () => (await api.get<HelpSearchHit[]>('/help/search', { params: { q: term, limit: 30 } })).data,
        enabled: term.length >= 2,
        staleTime: 5 * 60_000,
        placeholderData: keepPreviousData,
    });
}
