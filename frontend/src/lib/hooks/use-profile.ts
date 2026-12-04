import { useMutation, useQueryClient } from '@tanstack/react-query';
import api, { establishSession } from '../api';
import { useAuthStore } from '@/stores/auth-store';

import type { ThemePreference, ThemePalette } from '@/lib/types';

export interface ProfileUpdate {
    full_name?: string;
    email?: string;
    theme_preference?: ThemePreference;
    theme_palette?: ThemePalette;
    theme_accent_custom?: string | null;
    // Step-up auth — only required when changing `email`
    // (GHSA-hc9w-hggj-r52w).
    current_password?: string;
    totp_code?: string;
}

export interface PasswordUpdate {
    old_password: string;
    new_password: string;
    totp_code?: string;
}

export function useUpdateProfile() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (data: ProfileUpdate) => {
            const { data: response } = await api.put('/users/me', data);
            return response;
        },
        onSuccess: (data) => {
            useAuthStore.getState().setUser(data);
        }
    });
}

export function useUpdatePassword() {
    return useMutation({
        mutationFn: async (data: PasswordUpdate) => {
            const { data: response } = await api.put('/users/me/password', data);
            return response;
        }
    });
}

export function useUploadProfilePhoto() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (file: File) => {
            const formData = new FormData();
            formData.append('file', file);
            const { data: response } = await api.post('/users/me/photo', formData, {
                headers: {
                    'Content-Type': 'multipart/form-data',
                },
            });
            return response;
        },
        onSuccess: (data) => {
            useAuthStore.getState().setUser(data);
        }
    });
}

// ── Two-factor authentication and forced password change ──
// Enabling / disabling 2FA and a forced password change revoke every
// session, this one included: the response carries a fresh access token,
// which is adopted here (establishSession), then the user is re-read.

export interface TotpSetup { secret: string; qr_code: string; otpauth_uri: string }
interface TotpResult { access_token?: string; recovery_codes?: string[] }

async function adopt(result: TotpResult) {
    if (result?.access_token) establishSession(result.access_token);
    await useAuthStore.getState().reloadUser();
    return result;
}

export function useTotpSetup() {
    return useMutation({
        mutationFn: async (password: string) => (await api.post<TotpSetup>('/auth/totp/setup', { password })).data,
    });
}

export function useTotpVerifySetup() {
    return useMutation({
        mutationFn: async (code: string) => adopt((await api.post<TotpResult>('/auth/totp/verify-setup', { code })).data),
    });
}

export function useTotpDisable() {
    return useMutation({
        mutationFn: async (body: { password: string; code: string }) =>
            adopt((await api.post<TotpResult>('/auth/totp/disable', body)).data),
    });
}

export function useRegenerateRecoveryCodes() {
    return useMutation({
        mutationFn: async (body: { password: string; code: string }) =>
            adopt((await api.post<TotpResult>('/auth/totp/recovery-codes/regenerate', body)).data),
    });
}

export function useForceChangePassword() {
    return useMutation({
        mutationFn: async (body: { current_password: string; new_password: string }) =>
            adopt((await api.post<TotpResult>('/auth/force-change-password', body)).data),
    });
}
