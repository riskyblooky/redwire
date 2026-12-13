import { useQuery } from '@tanstack/react-query';
import api from '../api';

/** One entry of a My-queue group (backend schemas/work_queue.py MyQueueItem). */
export interface MyQueueItem {
    id: string;
    title: string;
    link: string | null;
    subtitle: string | null;
    severity: string | null;
    status_label: string | null;
    /** Template library: finding / testcase / runbook. */
    library: string | null;
    /** When it started waiting (an instant: parseUTCDate). */
    at: string | null;
    /** An engagement's end date (wall-clock: parseDateOnly). */
    due: string | null;
}

export interface MyQueueGroup {
    total: number;
    /** The first five. */
    items: MyQueueItem[];
}

export interface MyQueue {
    reviews: MyQueueGroup;
    mentions: MyQueueGroup;
    ending_soon: MyQueueGroup;
    /** null when the user curates no template library. */
    template_reviews: MyQueueGroup | null;
}

/** What is waiting on the current user: reviews, unread mentions,
 *  engagements ending within seven days, template submissions to review. */
export function useMyQueue() {
    return useQuery({
        queryKey: ['my-queue'],
        queryFn: async () => (await api.get<MyQueue>('/users/me/queue')).data,
        staleTime: 30_000,
    });
}
