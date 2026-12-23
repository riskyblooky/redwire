'use client';

/**
 * The create-finding hint (docs/finding-history.md): while a finding is
 * being written, earlier findings of the client that look like it (same
 * template, similar title, shared assets). Linking happens on the finding's
 * "Seen before" panel once it exists; the matches open in a new tab.
 */

import { History } from 'lucide-react';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useDraftFindingSuggestions } from '@/lib/hooks/use-finding-links';
import { monthYear } from '@/lib/finding-history';

export function SeenBeforeHint({ engagementId, title, templateId, assetIds }: {
    engagementId: string | undefined; title: string; templateId?: string | null; assetIds: string[];
}) {
    const debouncedTitle = useDebounce(title, 500);
    const { data } = useDraftFindingSuggestions(engagementId || undefined, { title: debouncedTitle, templateId, assetIds });
    if (!engagementId || !data || data.length === 0) return null;
    return (
        <div className="rounded-lg border border-slate-800 bg-slate-900/40 px-4 py-3 text-sm">
            <div className="flex items-center gap-2 text-slate-300 font-medium">
                <History className="h-4 w-4 text-primary" />
                This client may have had this finding before
            </div>
            <ul className="mt-2 space-y-1">
                {data.map((s) => {
                    const when = monthYear(s.engagement_start);
                    return (
                        <li key={s.previous_finding_id} className="text-xs text-muted-foreground">
                            <a href={`/findings/${s.previous_finding_id}`} target="_blank" rel="noreferrer"
                                className="text-slate-200 hover:underline">
                                {s.report_number ? `${s.report_number} · ` : ''}{s.title}
                            </a>
                            {' '}in {s.engagement_name}{when ? ` (${when})` : ''} · {s.status_label}
                        </li>
                    );
                })}
            </ul>
            <p className="mt-2 text-[11px] text-muted-foreground">
                Once created, link it from the finding&apos;s Seen before panel so reports say it was reported before.
            </p>
        </div>
    );
}
