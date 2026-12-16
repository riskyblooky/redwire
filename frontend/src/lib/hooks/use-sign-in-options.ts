import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

/** Public `GET /auth/sign-in-options`: whether the sign-in pages should offer
 *  "Forgot password?" (SMTP is set up) and "Register" (a registration code
 *  can still be redeemed). Cosmetic only: the reset and register endpoints
 *  keep their own checks. */
export interface SignInOptions {
    password_reset_available: boolean;
    registration_available: boolean;
}

export function useSignInOptions() {
    return useQuery<SignInOptions>({
        queryKey: ['sign-in-options'],
        staleTime: 30_000,
        retry: 1,
        queryFn: async () => {
            const { data } = await api.get<SignInOptions>('/auth/sign-in-options');
            return data;
        },
    });
}

/** Availability for the sign-in pages. While the flags load both read false
 *  (`loading` is true), so a link never flashes up and then disappears; if
 *  they can't be fetched both read true, the behaviour before the flags
 *  existed, since the real endpoints decide anyway. */
export function useSignInAvailability() {
    const q = useSignInOptions();
    return {
        loading: q.isPending,
        passwordReset: q.isError || !!q.data?.password_reset_available,
        registration: q.isError || !!q.data?.registration_available,
    };
}
