import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { useEngagementAccess } from './use-permissions';

export type ResourceType = 'engagement' | 'finding' | 'asset' | 'testcase' | 'evidence' | 'vault_item' | 'note' | 'cleanup_artifact' | 'finding_remediation' | 'report_section';

// Anchored peer-review comment: points a thread at a span of text inside one
// field of the resource. See docs/anchored-comments-peer-review.md.
export interface ThreadAnchor {
    field: string;
    quote: string;
    prefix?: string | null;
    suffix?: string | null;
    occurrence?: number;
}

export interface ThreadAnchorOut extends ThreadAnchor {
    status?: 'active' | 'orphaned' | null;
}

export interface Thread {
    id: string;
    engagement_id: string;
    resource_type: ResourceType;
    resource_id: string | null;
    title: string;
    created_by: string;
    created_at: string;
    is_resolved: boolean;
    comment_count: number;
    anchor?: ThreadAnchorOut | null;
}

export interface ThreadCreate {
    engagement_id: string;
    resource_type: ResourceType;
    resource_id?: string | null;
    title: string;
    anchor?: ThreadAnchor | null;
}

// - [ ] Implement sorting for resource lists
//     - [ ] Sorting for Findings (Severity, Status, Created)
//     - [ ] Sorting for Assets (Type, Identifier, Name)
//     - [ ] Sorting for TestCases (Category, Status, Title)
//   - [ ] Fix real-time update issues on back navigation
//   - [ ] Create "Log" tab in Engagement dashboard
export interface Comment {
    id: string;
    thread_id: string;
    content: string;
    created_at: string;
    is_resolvable: boolean;
    is_resolved: boolean;
    resolved_at: string | null;
    created_by: string | null;
    created_by_username: string | null;
    created_by_full_name: string | null;
    created_by_profile_photo: string | null;
    resolved_by: string | null;
    resolved_by_username: string | null;
    resolved_by_full_name: string | null;
    resolved_by_profile_photo: string | null;
}

export interface CommentCreate {
    thread_id: string;
    content: string;
    is_resolvable?: boolean;
}

export interface ActivityLog {
    id: string;
    engagement_id: string;
    action: string;
    resource_type: ResourceType;
    resource_id: string;
    resource_name: string | null;
    details: string | null;
    created_at: string;
    actor: string | null;
    actor_username: string | null;
    actor_full_name: string | null;
    actor_profile_photo: string | null;
}

export interface ActivityFeedChange { field: string; label: string; old: string | null; new: string | null }
export interface ActivityFeedItem {
    id: string;
    created_at: string;
    actor: string | null;
    actor_username: string | null;
    actor_full_name: string | null;
    actor_profile_photo: string | null;
    action: string;
    action_category: string;
    resource_type: string;
    resource_id: string;
    resource_name?: string | null;
    details?: string | null;
    content_kind: 'text' | 'diff' | 'none';
    content?: string | null;
    changes: ActivityFeedChange[];
}

type ActivityParams = Record<string, string | number | boolean | undefined>;
const dropEmpty = (p: ActivityParams) => Object.fromEntries(Object.entries(p).filter(([, v]) => v !== undefined && v !== ''));

// Activity for one engagement lives under ['activity', engagementId], so one
// invalidation (a live activity_log event) refreshes the log, the feed and
// the overview's recent list together.

/** The Logs tab: a page of raw activity entries. */
export function useActivityLog(engagementId: string, params: ActivityParams) {
    return useQuery({
        queryKey: ['activity', engagementId, 'log', params],
        staleTime: 30_000,
        // Rows stay up while the next page (or infinite window) loads.
        placeholderData: (prev) => prev,
        queryFn: async () => (await api.get<ListEnvelope<ActivityLog>>('/discussions/activity',
            { params: dropEmpty({ engagement_id: engagementId, ...params }) })).data,
        enabled: !!engagementId,
        refetchOnMount: 'always',
    });
}

/** The Activity tab: a page of feed items (changes and content). */
export function useActivityFeed(engagementId: string, params: ActivityParams) {
    return useQuery({
        queryKey: ['activity', engagementId, 'feed', params],
        staleTime: 30_000,
        // Rows stay up while the next page (or infinite window) loads.
        placeholderData: (prev) => prev,
        queryFn: async () => (await api.get<ListEnvelope<ActivityFeedItem>>('/discussions/activity/feed',
            { params: dropEmpty({ engagement_id: engagementId, ...params }) })).data,
        enabled: !!engagementId,
        refetchOnMount: 'always',
    });
}

/** The latest few entries (engagement overview). */
export function useRecentActivity(engagementId: string, limit = 5) {
    return useQuery({
        queryKey: ['activity', engagementId, 'recent', limit],
        queryFn: async () => (await api.get<ListEnvelope<ActivityLog>>('/discussions/activity',
            { params: { engagement_id: engagementId, limit } })).data.items,
        enabled: !!engagementId,
        staleTime: 30_000,
    });
}

/** One thread, for deep-linking from a log entry (null if it's gone). */
export async function fetchThread(threadId: string): Promise<Thread | null> {
    try {
        return (await api.get<Thread>(`/discussions/threads/${threadId}`)).data;
    } catch {
        return null;
    }
}

// Threads
export function useThreads(params?: { engagement_id?: string; resource_type?: ResourceType; resource_id?: string }) {
    // An engagement's threads need discussion_view there (the API's check):
    // don't send a request that can only 403.
    const { can, ready } = useEngagementAccess(params?.engagement_id);
    return useQuery({
        queryKey: ['threads', params],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<Thread>>('/discussions/threads', { params });
            return data.items;
        },
        enabled: !params?.engagement_id || (ready && can('discussion_view')),
        // Driven by WS discussion_updated events, no polling needed
    });
}

export function useCreateThread() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (thread: ThreadCreate) => {
            const { data } = await api.post<Thread>('/discussions/threads', thread);
            return data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['threads'] });
            // Invalidate findings/assets/testcases to update unresolved_thread_count
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
        },
    });
}

export function useUpdateThread() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, ...updates }: { id: string; title?: string; is_resolved?: boolean; anchor?: ThreadAnchor }) => {
            const { data } = await api.put<Thread>(`/discussions/threads/${id}`, updates);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['threads'] });
            queryClient.invalidateQueries({ queryKey: ['threads', data.id] });
            // unresolved_thread_count lives on findings/assets/testcases. Refetch
            // only what's on screen; the rest is marked stale and refetches when
            // next shown (refetchType 'all' refetched every cached list at once).
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
        },
    });
}

export function useResolveThread() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ threadId, resolved }: { threadId: string; resolved: boolean }) => {
            const { data } = await api.post<Thread>(`/discussions/threads/${threadId}/${resolved ? 'resolve' : 'reopen'}`);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['threads'] });
            queryClient.invalidateQueries({ queryKey: ['threads', data.id] });
            // unresolved_thread_count lives on findings/assets/testcases. Refetch
            // only what's on screen; the rest is marked stale and refetches when
            // next shown (refetchType 'all' refetched every cached list at once).
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
        },
    });
}

export function useDeleteThread() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (id: string) => {
            await api.delete(`/discussions/threads/${id}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['threads'] });
            // Invalidate findings/assets/testcases to update unresolved_thread_count
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['assets'] });
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
        },
    });
}

// Comments
export function useComments(thread_id: string) {
    return useQuery({
        queryKey: ['comments', thread_id],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<Comment>>('/discussions/comments', { params: { thread_id } });
            return data.items;
        },
        enabled: !!thread_id,
        // Driven by WS discussion_updated events, no polling needed
    });
}

export function useCreateComment() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (comment: CommentCreate) => {
            const { data } = await api.post<Comment>('/discussions/comments', comment);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['comments', data.thread_id] });
            queryClient.invalidateQueries({ queryKey: ['threads'] });
        },
    });
}

export function useResolveComment() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (id: string) => {
            const { data } = await api.post<Comment>(`/discussions/comments/${id}/resolve`);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['comments', data.thread_id] });
        },
    });
}

export function useUpdateComment() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, content }: { id: string; content: string }) => {
            const { data } = await api.put<Comment>(`/discussions/comments/${id}`, { content });
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['comments', data.thread_id] });
        },
    });
}

export function useDeleteComment() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, thread_id }: { id: string; thread_id: string }) => {
            await api.delete(`/discussions/comments/${id}`);
            return { thread_id };
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['comments', data.thread_id] });
            queryClient.invalidateQueries({ queryKey: ['threads'] });
        },
    });
}
