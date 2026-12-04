import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import type { RegistrationCode } from '@/lib/types';

export interface RegistrationCodeUser {
    id: string;
    username: string;
    email: string;
    full_name?: string;
    created_at: string;
}

export function useRegistrationCodes() {
    return useQuery({
        queryKey: ['registration-codes'],
        queryFn: async () => (await api.get<ListEnvelope<RegistrationCode>>('/admin/registration-codes')).data.items,
        staleTime: 30_000,
    });
}

export function useRegistrationCodeUsers(codeId: string | null) {
    return useQuery({
        queryKey: ['registration-codes', codeId, 'users'],
        staleTime: 30_000,
        queryFn: async () => (await api.get<RegistrationCodeUser[]>(`/admin/registration-codes/${codeId}/users`)).data,
        enabled: !!codeId,
    });
}

export function useCreateRegistrationCode() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (body: { label?: string; max_uses: number }) =>
            (await api.post<RegistrationCode>('/admin/registration-codes', body)).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: ['registration-codes'] }),
    });
}

export function useSetRegistrationCodeActive() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ id, is_active }: { id: string; is_active: boolean }) =>
            (await api.put<RegistrationCode>(`/admin/registration-codes/${id}`, { is_active })).data,
        onSuccess: () => qc.invalidateQueries({ queryKey: ['registration-codes'] }),
    });
}

export function useDeleteRegistrationCode() {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => { await api.delete(`/admin/registration-codes/${id}`); },
        onSuccess: () => qc.invalidateQueries({ queryKey: ['registration-codes'] }),
    });
}
