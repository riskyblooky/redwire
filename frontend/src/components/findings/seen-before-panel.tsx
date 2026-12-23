'use client';

/**
 * "Seen before" on the finding page (docs/finding-history.md): the links
 * from this finding to the same finding in the client's earlier
 * engagements, ranked suggestions with one-click linking, and a search for
 * linking by hand. An older finding in an engagement the viewer can't open
 * shows as such, never by name.
 */

import { useState } from 'react';
import Link from 'next/link';
import { History, Link2, Search, Trash2, X } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { QueryError } from '@/components/ui/query-error';
import { Spinner } from '@/components/ui/spinner';
import { getErrorMessage, useConfirmDialog } from '@/components/ui/confirm-dialog';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn } from '@/lib/utils';
import { useDebounce } from '@/lib/hooks/use-debounce';
import {
    useCreateFindingLink,
    useDeleteFindingLink,
    useFindingLinks,
    useFindingSuggestions,
    useSearchEarlierFindings,
    useUpdateFindingLink,
    type FindingLink,
    type FindingLinkRelation,
    type FindingSuggestion,
} from '@/lib/hooks/use-finding-links';
import { monthYear, outcomeTone, previousLabel, REASON_LABEL, RELATION_LABEL, RELATIONS } from '@/lib/finding-history';

function RelationSelect({ value, onChange, disabled, className }: {
    value: FindingLinkRelation; onChange: (v: FindingLinkRelation) => void; disabled?: boolean; className?: string;
}) {
    return (
        <Select value={value} onValueChange={(v) => onChange(v as FindingLinkRelation)} disabled={disabled}>
            <SelectTrigger aria-label="Relation" className={cn('h-7 w-[9.5rem] text-xs', className)}>
                <SelectValue>{RELATION_LABEL[value]}</SelectValue>
            </SelectTrigger>
            <SelectContent>
                {RELATIONS.map((r) => (
                    <SelectItem key={r.value} value={r.value} className="text-xs">
                        <div>{r.label}</div>
                        <div className="text-[10px] text-muted-foreground">{r.hint}</div>
                    </SelectItem>
                ))}
            </SelectContent>
        </Select>
    );
}

function EarlierMeta({ engagement, start, severity, statusLabel }: {
    engagement: string | null; start: string | null; severity: string | null; statusLabel: string | null;
}) {
    const when = monthYear(start);
    return (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
            {engagement && <span className="truncate max-w-[16rem]">{engagement}{when ? ` · ${when}` : ''}</span>}
            {severity && (
                <Badge variant="outline" className={cn('text-[9px] px-1.5 py-0', SEVERITY_BADGE[severity] ?? '')}>{severity}</Badge>
            )}
            {statusLabel && <span>{statusLabel} there</span>}
        </div>
    );
}

function LinkRow({ link, canEdit }: { link: FindingLink; canEdit: boolean }) {
    const update = useUpdateFindingLink();
    const remove = useDeleteFindingLink();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const p = link.previous;
    const label = previousLabel(p);
    const href = p.visible && !p.snapshot_only && p.finding_id ? `/findings/${p.finding_id}` : null;

    const onRelation = (relation: FindingLinkRelation) => {
        update.mutate({ id: link.id, relation }, {
            onError: (e) => toast.error(getErrorMessage(e, "Couldn't change the link")),
        });
    };
    const onRemove = async () => {
        const ok = await confirm({ title: 'Remove this link?', description: 'Reports stop printing its line.', confirmLabel: 'Remove' });
        if (!ok) return;
        remove.mutate(link.id, {
            onSuccess: () => toast.success('Link removed'),
            onError: (e) => toast.error(getErrorMessage(e, "Couldn't remove the link")),
        });
    };

    return (
        <li className="group rounded-lg border border-slate-800 bg-slate-950/30 px-3 py-2.5 space-y-1.5">
            <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 space-y-1">
                    {href ? (
                        <Link href={href} className="block truncate text-sm font-medium text-white hover:underline">{label}</Link>
                    ) : (
                        <span className={cn('block truncate text-sm', p.visible ? 'text-white font-medium' : 'text-muted-foreground italic')}>{label}</span>
                    )}
                    {p.visible && (
                        <EarlierMeta engagement={p.engagement_name} start={p.engagement_start} severity={p.severity}
                            statusLabel={p.snapshot_only ? null : p.status_label} />
                    )}
                    {p.snapshot_only && p.visible && (
                        <div className="text-[10px] text-muted-foreground">The earlier finding is no longer on this server; its details are kept here.</div>
                    )}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                    {canEdit ? (
                        <RelationSelect value={link.relation} onChange={onRelation} disabled={update.isPending} />
                    ) : (
                        <Badge variant="outline" className={cn('text-[10px]', outcomeTone(link.relation))}>{link.relation_label}</Badge>
                    )}
                    {canEdit && (
                        <Button aria-label="Remove link" variant="ghost" size="icon"
                            className="h-7 w-7 text-slate-500 hover:text-red-400" onClick={onRemove} disabled={remove.isPending}>
                            <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                    )}
                </div>
            </div>
            <p className="text-[11px] italic text-muted-foreground" title="The line reports print under this finding">{link.report_line}</p>
            {link.note && <p className="text-xs text-slate-300 whitespace-pre-wrap">{link.note}</p>}
            <ConfirmDialog />
        </li>
    );
}

function CandidateRow({ s, findingId, showReasons }: { s: FindingSuggestion; findingId: string; showReasons: boolean }) {
    const [relation, setRelation] = useState<FindingLinkRelation>(s.suggested_relation);
    const create = useCreateFindingLink();
    const label = s.report_number ? `${s.report_number} · ${s.title}` : s.title;
    const onLink = () => {
        create.mutate({ finding_id: findingId, previous_finding_id: s.previous_finding_id, relation }, {
            onSuccess: () => toast.success(`Linked to ${s.report_number || s.title}`),
            onError: (e) => toast.error(getErrorMessage(e, "Couldn't link the finding")),
        });
    };
    return (
        <li className="flex items-center justify-between gap-3 rounded-lg px-3 py-2 hover:bg-accent/40">
            <div className="min-w-0 space-y-1">
                <Link href={`/findings/${s.previous_finding_id}`} className="block truncate text-sm text-slate-200 hover:underline">{label}</Link>
                <div className="flex flex-wrap items-center gap-1.5">
                    <EarlierMeta engagement={s.engagement_name} start={s.engagement_start} severity={s.severity} statusLabel={s.status_label} />
                    {showReasons && s.reasons.map((r) => (
                        <span key={r} className="rounded border border-slate-700 px-1.5 text-[10px] text-slate-400">{REASON_LABEL[r] ?? r}</span>
                    ))}
                </div>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
                <RelationSelect value={relation} onChange={setRelation} />
                <Button size="sm" variant="outline" className="h-7 text-xs" onClick={onLink} disabled={create.isPending}>
                    {create.isPending ? <Spinner size="sm" /> : <Link2 className="h-3.5 w-3.5 mr-1" />}
                    Link
                </Button>
            </div>
        </li>
    );
}

export function SeenBeforePanel({ findingId }: { findingId: string }) {
    const links = useFindingLinks(findingId);
    const canEdit = !!links.data?.can_edit;
    const hasClient = !!links.data?.has_client;
    const suggestions = useFindingSuggestions(findingId, canEdit && hasClient);
    const [searchOpen, setSearchOpen] = useState(false);
    const [q, setQ] = useState('');
    const debounced = useDebounce(q, 300);
    const search = useSearchEarlierFindings(searchOpen ? findingId : undefined, debounced);

    if (links.isError) {
        return <QueryError compact title="Couldn't load the finding's history" error={links.error} onRetry={() => { void links.refetch(); }} />;
    }
    if (links.isLoading || !links.data) {
        return <div className="flex items-center gap-2 text-xs text-muted-foreground"><Spinner size="sm" /> Loading…</div>;
    }
    if (!hasClient) {
        return (
            <p className="text-sm text-muted-foreground">
                This engagement has no client, so there is no earlier engagement to compare with.
            </p>
        );
    }

    const items = links.data.items;
    // While a search has a term, its results take the suggestions' place.
    const searching = searchOpen && debounced.trim().length >= 2;
    const sugg = suggestions.data ?? [];
    return (
        <div className="space-y-4">
            {items.length > 0 ? (
                <ul className="space-y-2">
                    {items.map((l) => <LinkRow key={l.id} link={l} canEdit={canEdit} />)}
                </ul>
            ) : (
                <p className="text-sm text-muted-foreground">
                    Not linked to a finding from this client&apos;s earlier engagements.
                </p>
            )}

            {canEdit && (
                <div className="space-y-2">
                    <div className="flex items-center justify-between">
                        <h4 className="text-[10px] font-black uppercase tracking-widest text-slate-500">Possible matches</h4>
                        <Button variant="ghost" size="sm" className="h-7 text-xs text-slate-400 hover:text-white"
                            onClick={() => { setSearchOpen((o) => !o); setQ(''); }}>
                            {searchOpen ? <X className="h-3.5 w-3.5 mr-1" /> : <Search className="h-3.5 w-3.5 mr-1" />}
                            {searchOpen ? 'Close search' : 'Find another'}
                        </Button>
                    </div>
                    {searchOpen && (
                        <div className="space-y-1">
                            <Input autoFocus value={q} onChange={(e) => setQ(e.target.value)} className="h-8 text-xs"
                                placeholder="Search earlier findings by title or number (F04)…" />
                            {debounced.trim().length >= 2 && (
                                search.isError ? (
                                    <QueryError compact title="Search failed" error={search.error} onRetry={() => { void search.refetch(); }} />
                                ) : search.data && search.data.length === 0 ? (
                                    <p className="px-1 py-2 text-xs text-muted-foreground">No earlier finding matches.</p>
                                ) : (
                                    <ul className="max-h-72 overflow-y-auto">
                                        {(search.data ?? []).map((s) => (
                                            <CandidateRow key={s.previous_finding_id} s={s} findingId={findingId} showReasons={false} />
                                        ))}
                                    </ul>
                                )
                            )}
                        </div>
                    )}
                    {searching ? null : suggestions.isError ? (
                        <QueryError compact title="Couldn't load suggestions" error={suggestions.error} onRetry={() => { void suggestions.refetch(); }} />
                    ) : suggestions.isLoading ? (
                        <div className="flex items-center gap-2 text-xs text-muted-foreground"><Spinner size="sm" /> Looking for matches…</div>
                    ) : sugg.length === 0 ? (
                        !searchOpen && <p className="text-xs text-muted-foreground">Nothing in the client&apos;s earlier engagements looks like this finding.</p>
                    ) : (
                        <ul className="-mx-1">
                            {sugg.map((s) => <CandidateRow key={s.previous_finding_id} s={s} findingId={findingId} showReasons />)}
                        </ul>
                    )}
                </div>
            )}
        </div>
    );
}

/** Count badge for the card header. */
export function SeenBeforeCount({ findingId }: { findingId: string }) {
    const { data } = useFindingLinks(findingId);
    if (!data?.total) return null;
    return (
        <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-300 gap-1">
            <History className="h-3 w-3" />{data.total}
        </Badge>
    );
}
