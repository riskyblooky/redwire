'use client';

import { useHealth } from '@/lib/hooks/use-admin';

/**
 * Branding line under the sign-in / registration window, with the live
 * version from GET /health (unauthenticated; same query the admin About
 * panel uses). It used to hard-code "v2.0".
 */
export function AuthFooter() {
    const { data } = useHealth();
    return (
        <p className="text-center text-[9px] font-mono text-white/10 mt-4 tracking-widest uppercase">
            RedWire Security Platform{data?.version ? ` — v${data.version}` : ''}
        </p>
    );
}
