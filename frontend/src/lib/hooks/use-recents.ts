/**
 * Record a visit to a record's detail page for the sidebar's Recent list
 * (per-browser, lib/sidebar.ts), and keep a pinned record's label current.
 */
import { useEffect } from 'react';
import { useAuthStore } from '@/stores/auth-store';
import { canLinkRecord, recordRecent, type RecordContext, type RecordKind } from '@/lib/sidebar';
import { usePins } from '@/lib/hooks/use-ui-preferences';

/** ``ctx``: the record's engagement (needed for notes, vault items and evidence;
 *  its name is the pin's second line). Pass it once loaded; until then a
 *  scoped record isn't recorded and the engagement line is left as is. */
export function useRecordVisit(kind: RecordKind, id: string | undefined, label: string | undefined, ctx: RecordContext = {}) {
    const userId = useAuthStore((s) => s.user?.id);
    const { loaded, relabel } = usePins();
    const { engagementId, engagementName } = ctx;
    useEffect(() => {
        if (!id || !label) return;
        recordRecent(userId, kind, id, label, { engagementId, engagementName });
    }, [userId, kind, id, label, engagementId, engagementName]);
    useEffect(() => {
        if (!loaded || !id || !label || !canLinkRecord(kind, id, engagementId)) return;
        relabel({ kind, key: id, label, ...(engagementName ? { engagement_name: engagementName } : {}) });
        // relabel changes identity with the pins; run on load / rename only.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [loaded, kind, id, label, engagementName]);
}
