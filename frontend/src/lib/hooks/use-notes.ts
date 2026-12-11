'use client';

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { TAB_ID } from '@/lib/tab-id';

export interface LinkedResourceRef {
    id: string;
    title: string;
}

export interface LinkedVaultRef {
    id: string;
    name: string;
    item_type: string;
}

export interface LinkedCleanupRef {
    id: string;
    title: string;
    artifact_type: string;
}

export interface Note {
    id: string;
    engagement_id: string;
    parent_id?: string | null;
    title: string;
    content: string;
    created_by: string;
    created_by_username?: string;
    created_by_profile_photo?: string;
    updated_by?: string;
    updated_by_username?: string | null;
    updated_by_full_name?: string | null;
    updated_by_profile_photo?: string | null;
    created_at: string;
    updated_at: string;
    linked_findings: LinkedResourceRef[];
    linked_testcases: LinkedResourceRef[];
    linked_assets: LinkedResourceRef[];
    linked_vault_items: LinkedVaultRef[];
    linked_cleanup_artifacts: LinkedCleanupRef[];
}

export function useNotes(engagementId: string, enabled: boolean = true) {
    return useQuery({
        queryKey: ['notes', engagementId],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<Note>>(`/engagements/${engagementId}/notes`);
            return data.items;
        },
        enabled: !!engagementId && enabled,
    });
}

export interface NoteLinkRef {
    id: string;
    title: string;
}

/** Reverse map of note links per resource id, per resource type. */
export interface EngagementNoteLinks {
    finding: Record<string, NoteLinkRef[]>;
    testcase: Record<string, NoteLinkRef[]>;
    asset: Record<string, NoteLinkRef[]>;
    vault_item: Record<string, NoteLinkRef[]>;
    cleanup_artifact: Record<string, NoteLinkRef[]>;
}

/**
 * Lightweight linked-notes map for the engagement tables (findings, test
 * cases, assets, vault, cleanup). Returns only {id, title} per linked note so
 * a tab can render its "linked notes" tooltips without downloading every note
 * body. Keyed under ['notes', id, ...] so note mutations invalidate it too.
 */
export function useEngagementNoteLinks(engagementId: string, enabled: boolean = true) {
    return useQuery<EngagementNoteLinks>({
        queryKey: ['notes', engagementId, 'links'],
        queryFn: async () => {
            const { data } = await api.get<EngagementNoteLinks>(`/engagements/${engagementId}/note-links`);
            return data;
        },
        enabled: enabled && !!engagementId,
        staleTime: 30_000,
    });
}

export function useCreateNote() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ engagementId, title, content, parentId }: { engagementId: string; title: string; content?: string; parentId?: string | null }) => {
            const { data } = await api.post<Note>(`/engagements/${engagementId}/notes`, { title, content, parent_id: parentId || null });
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['notes', data.engagement_id] });
            queryClient.invalidateQueries({ queryKey: ['engagements', data.engagement_id, 'counts'] });
        },
    });
}

export function useUpdateNote() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, ...updates }: { id: string; title?: string; content?: string }) => {
            const { data } = await api.put<Note>(`/notes/${id}`, updates);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['notes', data.engagement_id] });
        },
    });
}

export function useDeleteNote() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, engagementId }: { id: string; engagementId: string }) => {
            await api.delete(`/notes/${id}`);
            return { id, engagementId };
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['notes', data.engagementId] });
            queryClient.invalidateQueries({ queryKey: ['engagements', data.engagementId, 'counts'] });
        },
    });
}

// ─── Version history ──────────────────────────────────────────────────

/** A saved version of a note (its state before an edit). `size` is the
 *  content's length in characters; the list carries no content. */
export interface NoteVersionSummary {
    id: string;
    version: number;
    changed_fields: string[];
    changed_by: string | null;
    changed_by_username: string | null;
    changed_by_full_name: string | null;
    changed_by_profile_photo: string | null;
    created_at: string;
    size: number;
}

export interface NoteVersionDetail extends NoteVersionSummary {
    title: string | null;
    content: string;
    snapshot: Record<string, unknown>;
}

/** Keyed under ['notes', ...] so note mutations' broad invalidation covers it. */
const noteVersionsKey = (noteId: string) => ['notes', 'versions', noteId] as const;

export function useNoteVersions(noteId: string, enabled: boolean = true) {
    return useQuery<NoteVersionSummary[]>({
        queryKey: noteVersionsKey(noteId),
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<NoteVersionSummary[]>(`/notes/${noteId}/versions`);
            return data;
        },
        enabled: !!noteId && enabled,
    });
}

export function useNoteVersion(noteId: string, versionId: string | null) {
    return useQuery<NoteVersionDetail>({
        queryKey: [...noteVersionsKey(noteId), versionId],
        // A saved version never changes.
        staleTime: Infinity,
        queryFn: async () => {
            const { data } = await api.get<NoteVersionDetail>(`/notes/${noteId}/versions/${versionId}`);
            return data;
        },
        enabled: !!noteId && !!versionId,
    });
}

/** Restore a note's title and content to a saved version. The server
 *  snapshots the current state first (so it can be undone) and answers 409
 *  while another editor has the note open live. X-Tab-Id: this tab's own
 *  editor doesn't count (the caller closes and reopens it around the call). */
export function useRestoreNoteVersion() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ noteId, versionId }: { noteId: string; versionId: string; engagementId: string }) => {
            const { data } = await api.post<{ restored_version: number }>(
                `/notes/${noteId}/versions/${versionId}/restore`, undefined,
                { headers: { 'X-Tab-Id': TAB_ID } },
            );
            return data;
        },
        onSuccess: (_data, { noteId, engagementId }) => {
            queryClient.invalidateQueries({ queryKey: ['notes', engagementId] });
            queryClient.invalidateQueries({ queryKey: noteVersionsKey(noteId) });
        },
    });
}

// ─── Link / Unlink hooks ──────────────────────────────────────────────

function createNoteLinkHook(resourcePath: string) {
    return function useLinkNoteToResource() {
        const queryClient = useQueryClient();
        return useMutation({
            mutationFn: async ({ noteId, resourceId }: { noteId: string; resourceId: string }) => {
                await api.post(`/notes/${noteId}/${resourcePath}/${resourceId}`);
            },
            onSuccess: () => {
                queryClient.invalidateQueries({ queryKey: ['notes'] });
            },
        });
    };
}

function createNoteUnlinkHook(resourcePath: string) {
    return function useUnlinkNoteFromResource() {
        const queryClient = useQueryClient();
        return useMutation({
            mutationFn: async ({ noteId, resourceId }: { noteId: string; resourceId: string }) => {
                await api.delete(`/notes/${noteId}/${resourcePath}/${resourceId}`);
            },
            onSuccess: () => {
                queryClient.invalidateQueries({ queryKey: ['notes'] });
            },
        });
    };
}

export const useLinkNoteToFinding = createNoteLinkHook('findings');
export const useUnlinkNoteFromFinding = createNoteUnlinkHook('findings');

export const useLinkNoteToTestCase = createNoteLinkHook('testcases');
export const useUnlinkNoteFromTestCase = createNoteUnlinkHook('testcases');

export const useLinkNoteToAsset = createNoteLinkHook('assets');
export const useUnlinkNoteFromAsset = createNoteUnlinkHook('assets');

export const useLinkNoteToVaultItem = createNoteLinkHook('vault-items');
export const useUnlinkNoteFromVaultItem = createNoteUnlinkHook('vault-items');

export const useLinkNoteToCleanupArtifact = createNoteLinkHook('cleanup-artifacts');
export const useUnlinkNoteFromCleanupArtifact = createNoteUnlinkHook('cleanup-artifacts');
