import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '@/lib/api';

// Types
export interface PermissionInfo {
    name: string;
    value: string;
    is_global: boolean;
    is_engagement: boolean;
}

export interface PermissionCategory {
    category: string;
    permissions: PermissionInfo[];
}

export interface Group {
    id: string;
    name: string;
    description?: string;
    permissions: string[];
    member_count?: number;
    is_system?: boolean;
    is_default?: boolean;
}

export interface EngagementRole {
    id: string;
    name: string;
    description?: string;
    permissions: string[];
}

// Permission Categories
export function usePermissionCategories() {
    return useQuery<PermissionCategory[]>({
        queryKey: ['admin', 'permissions', 'list'],
        queryFn: async () => {
            const response = await api.get('/admin/permissions');
            return response.data;
        },
    });
}

// Groups
export function useGroups() {
    return useQuery<Group[]>({
        queryKey: ['admin', 'groups'],
        staleTime: 30_000,
        queryFn: async () => {
            const response = await api.get('/admin/permissions/groups');
            return response.data;
        },
    });
}

export function useCreateGroup() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (data: { name: string; description?: string }) => {
            const response = await api.post<Group>('/admin/permissions/groups', data);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'groups'] });
        },
    });
}

export function useUpdateGroup() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ groupId, data }: { groupId: string; data: { name: string; description?: string } }) => {
            const response = await api.put<Group>(`/admin/permissions/groups/${groupId}`, data);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'groups'] });
        },
    });
}

export function useDeleteGroup() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (groupId: string) => {
            await api.delete(`/admin/permissions/groups/${groupId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'groups'] });
        },
    });
}

export function useUpdateGroupPermissions() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ groupId, permissions }: { groupId: string; permissions: string[] }) => {
            const response = await api.put<Group>(`/admin/permissions/groups/${groupId}/permissions`, { permissions });
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'groups'] });
        },
    });
}

// Engagement Roles
export function useEngagementRoles(enabled: boolean = true) {
    return useQuery<EngagementRole[]>({
        queryKey: ['admin', 'engagement-roles'],
        staleTime: 30_000,
        queryFn: async () => {
            const response = await api.get('/admin/permissions/engagement-roles');
            return response.data;
        },
        enabled,
    });
}

export function useCreateEngagementRole() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (data: { name: string; description?: string }) => {
            const response = await api.post<EngagementRole>('/admin/permissions/engagement-roles', data);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'engagement-roles'] });
        },
    });
}

export function useUpdateEngagementRole() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ roleId, data }: { roleId: string; data: { name: string; description?: string } }) => {
            const response = await api.put<EngagementRole>(`/admin/permissions/engagement-roles/${roleId}`, data);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'engagement-roles'] });
        },
    });
}

export function useDeleteEngagementRole() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (roleId: string) => {
            await api.delete(`/admin/permissions/engagement-roles/${roleId}`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'engagement-roles'] });
        },
    });
}

export function useUpdateEngagementRolePermissions() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ roleId, permissions }: { roleId: string; permissions: string[] }) => {
            const response = await api.put<EngagementRole>(`/admin/permissions/engagement-roles/${roleId}/permissions`, { permissions });
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin', 'engagement-roles'] });
        },
    });
}
