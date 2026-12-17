import { useQuery } from '@tanstack/react-query';
import api from '../api';

/** Another engagement where the same host / domain appeared
 *  (GET /assets/{id}/seen-before, backend schemas/work_queue.py). */
export interface AssetSeenBeforeRow {
    /** The matching asset in that engagement. */
    asset_id: string;
    asset_name: string;
    identifier: string;
    is_pwned: boolean;
    engagement_id: string;
    engagement_name: string;
    client_name: string | null;
    engagement_status: string;
    /** Wall-clock (no zone): parse with parseDateOnly. */
    start_date: string | null;
    end_date: string | null;
    /** Findings on the asset there; null without finding_view on that engagement. */
    finding_count: number | null;
}

export interface AssetSeenBefore {
    /** The trimmed, lowercased identifier every engagement was matched on. */
    match_key: string;
    /** The newest matches (at most backend utils/work_queue.py SEEN_BEFORE_MAX). */
    items: AssetSeenBeforeRow[];
    /** Matching engagements in all: more than items.length when the list was cut. */
    total: number;
}

/** Other engagements (that the viewer can see) with an asset of the same
 *  identifier, newest first. */
export function useAssetSeenBefore(assetId: string | undefined) {
    return useQuery({
        queryKey: ['assets', assetId, 'seen-before'],
        queryFn: async () => (await api.get<AssetSeenBefore>(`/assets/${assetId}/seen-before`)).data,
        enabled: !!assetId,
        staleTime: 30_000,
    });
}
