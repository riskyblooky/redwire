'use client';

import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query';
import api from '../api';

/** One sign-in attempt on the caller's own account (GET /auth/me/sign-ins). */
export interface MySignIn {
    id: string;
    created_at: string | null;
    /** "login" (password / SSO) or "mfa_challenge" (a failed 2FA step). */
    event_type: string;
    outcome: 'success' | 'failure' | string;
    ip: string | null;
    user_agent: string | null;
    /** local | ldap | saml (recorded on success). */
    provider: string | null;
    /** totp | recovery_code, when a second factor was used. */
    mfa: string | null;
    /** Why a failure failed (invalid_credentials, mfa_invalid, ...). */
    reason: string | null;
}

export interface MySignInPage {
    items: MySignIn[];
    total: number;
}

export interface MySignInFilters {
    skip: number;
    limit: number;
    outcome?: 'success' | 'failure';
}

/** The caller's own sign-in history, newest first, paged. */
export function useMySignIns(filters: MySignInFilters) {
    return useQuery<MySignInPage>({
        queryKey: ['my-sign-ins', filters],
        queryFn: async () => (await api.get<MySignInPage>('/auth/me/sign-ins', { params: filters })).data,
        staleTime: 30_000,
        placeholderData: keepPreviousData,
    });
}

/** Sign out everywhere: revokes every access/refresh token issued to the
 *  caller, this session's included. The caller then signs in again. */
export function useRevokeMySessions() {
    return useMutation({
        mutationFn: async () => { await api.post('/auth/me/revoke-sessions'); },
    });
}
