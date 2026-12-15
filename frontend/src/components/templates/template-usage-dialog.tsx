'use client';

/**
 * "Where used": the findings / test cases made from a template, opened from
 * the library's Used column. Lists only records in engagements the viewer
 * can see; the count in the header is the same set. Rows made from an older
 * revision than the template's current one are marked.
 */

import { useState } from 'react';
import Link from 'next/link';
import { History, Search } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { ListPagination } from '@/components/ui/list-pagination';
import { Spinner } from '@/components/ui/spinner';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useTemplateRevisions, useTemplateUsage } from '@/lib/hooks/use-template-history';
import { formatDate } from '@/lib/dates';
import { SEVERITY_BADGE } from '@/lib/severity';
import { parseUTCDate, pluralize } from '@/lib/utils';

export function TemplateUsageDialog({
    kind, templateId, templateName, usageCount, open, onOpenChange,
}: {
    kind: 'finding' | 'testcase';
    templateId: string | null;
    templateName?: string;
    /** The library's Used counter (times applied, across all engagements). */
    usageCount?: number | null;
    open: boolean;
    onOpenChange: (open: boolean) => void;
}) {
    const [search, setSearch] = useState('');
    const q = useDebounce(search, 300);
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(25);
    const usage = useTemplateUsage(kind, open ? templateId : null, { q, page, pageSize });
    const current = useTemplateRevisions(kind, templateId, open).data?.items?.[0]?.revision ?? null;
    const items = usage.data?.items ?? [];
    const total = usage.data?.total ?? 0;
    const noun = kind === 'finding' ? 'finding' : 'test case';
    const href = (r: (typeof items)[number]) => kind === 'finding'
        ? `/findings/${r.id}${r.engagement_id ? `?engagementId=${r.engagement_id}` : ''}`
        : `/testcases/${r.id}${r.engagement_id ? `?engagementId=${r.engagement_id}` : ''}`;

    return (
        <Dialog open={open} onOpenChange={o => { onOpenChange(o); if (!o) { setSearch(''); setPage(1); } }}>
            <DialogContent className="max-w-3xl max-h-[85vh] flex flex-col">
                <DialogHeader>
                    <DialogTitle>Where used</DialogTitle>
                    <DialogDescription>
                        {templateName ? <>&ldquo;{templateName}&rdquo;: </> : null}
                        {usage.isLoading ? 'loading…' : (
                            <>{total} {pluralize(total, noun)} you can see {total === 1 ? 'was' : 'were'} made from it</>
                        )}
                        {typeof usageCount === 'number' && <> · applied {usageCount} {pluralize(usageCount, 'time')} in all</>}.
                    </DialogDescription>
                </DialogHeader>
                <div className="relative">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                    <Input value={search} onChange={e => { setSearch(e.target.value); setPage(1); }}
                        placeholder={`Search ${noun} titles…`} aria-label={`Search ${noun}s`}
                        className="pl-9 bg-slate-800/50 border-slate-700" />
                </div>
                <div className="overflow-y-auto min-h-0 flex-1">
                    {usage.isLoading ? (
                        <div className="flex justify-center py-10"><Spinner size="lg" className="text-primary" /></div>
                    ) : items.length === 0 ? (
                        <p className="text-sm text-muted-foreground text-center py-10">
                            {q ? `No ${noun}s match.` : `No ${noun}s you can see were made from this template.`}
                        </p>
                    ) : (
                        <ul className="divide-y divide-slate-800 rounded-lg border border-slate-800">
                            {items.map(r => {
                                const outdated = current != null && (r.source_template_revision == null || r.source_template_revision < current);
                                return (
                                    <li key={r.id} className="px-3 py-2 flex items-center gap-3 hover:bg-accent">
                                        <div className="min-w-0 flex-1">
                                            <Link href={href(r)} className="text-sm font-medium text-white hover:underline truncate block">
                                                {r.title}
                                            </Link>
                                            <div className="text-xs text-muted-foreground truncate">
                                                {[r.client_name, r.engagement_name].filter(Boolean).join(' · ') || '—'}
                                                {' · '}{formatDate(parseUTCDate(r.created_at))}
                                                {r.created_by_username ? ` · ${r.created_by_full_name || r.created_by_username}` : ''}
                                            </div>
                                        </div>
                                        {outdated && (
                                            <Badge variant="outline" className="gap-1 text-[10px] border-amber-500/30 text-amber-400 bg-amber-500/10"
                                                title="The template has changed since this was made">
                                                <History className="h-3 w-3" /> older revision
                                            </Badge>
                                        )}
                                        {r.severity && (
                                            <Badge variant="outline" className={SEVERITY_BADGE[r.severity]}>{r.severity}</Badge>
                                        )}
                                    </li>
                                );
                            })}
                        </ul>
                    )}
                </div>
                <ListPagination page={page} pageSize={pageSize} total={total} isFetching={usage.isFetching}
                    onPageChange={setPage} onPageSizeChange={n => { setPageSize(n); setPage(1); }} />
            </DialogContent>
        </Dialog>
    );
}
