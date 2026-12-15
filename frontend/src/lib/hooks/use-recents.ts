/**
 * Record a visit to a record's detail page for the sidebar's Recent list
 * (per-browser, lib/sidebar.ts), and keep a pinned record's label current.
 */
import { useEffect } from 'react';
import { useAuthStore } from '@/stores/auth-store';
import { recordRecent, type RecordKind } from '@/lib/sidebar';
import { usePins } from '@/lib/hooks/use-ui-preferences';

export function useRecordVisit(kind: RecordKind, id: string | undefined, label: string | undefined) {
    const userId = useAuthStore((s) => s.user?.id);
    const { loaded, relabel } = usePins();
    useEffect(() => {
        if (!id || !label) return;
        recordRecent(userId, kind, id, label);
    }, [userId, kind, id, label]);
    useEffect(() => {
        if (loaded && id && label) relabel({ kind, key: id, label });
        // relabel changes identity with the pins; run on load / rename only.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [loaded, kind, id, label]);
}
