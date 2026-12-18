'use client';

/**
 * "Link to…" from an intel item: pick an engagement, then a finding, test
 * case or note in it (the intel link model's three targets). Lists only
 * what the caller can view there; the API re-checks (intel_edit plus the
 * record's own view permission).
 */

import { useMemo, useState } from 'react';
import {
    Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Bug, Link2, Search, StickyNote, Target, type LucideIcon } from 'lucide-react';
import { toast } from 'sonner';
import { useEngagements } from '@/lib/hooks/use-engagements';
import { useFindings } from '@/lib/hooks/use-findings';
import { useTestCases } from '@/lib/hooks/use-testcases';
import { useNotes } from '@/lib/hooks/use-notes';
import { useLinkIntel } from '@/lib/hooks/use-intel';
import { useEngagementAccess } from '@/lib/hooks/use-permissions';
import { apiErrorMessage } from '@/lib/api';
import { Spinner } from '@/components/ui/spinner';
import { cn } from '@/lib/utils';
import { QueryError } from '@/components/ui/query-error';
import { TruncatedText } from '@/components/ui/record-label';

type Target = 'finding' | 'testcase' | 'note';

const TARGETS: { key: Target; label: string; icon: LucideIcon; perm: string }[] = [
    { key: 'finding', label: 'Finding', icon: Bug, perm: 'finding_view' },
    { key: 'testcase', label: 'Test case', icon: Target, perm: 'testcase_view' },
    { key: 'note', label: 'Note', icon: StickyNote, perm: 'note_view' },
];

interface Props {
    itemId: string;
    /** Ids already linked, per type: shown as linked, not offered again. */
    linked: Record<Target, string[]>;
    onClose: () => void;
}

export function IntelLinkDialog({ itemId, linked, onClose }: Props) {
    const { data: engagements = [], isLoading: engagementsLoading } = useEngagements();
    const [engagementId, setEngagementId] = useState('');
    const [target, setTarget] = useState<Target>('finding');
    const [search, setSearch] = useState('');
    const access = useEngagementAccess(engagementId || undefined);
    const canList = (perm: string) => !!engagementId && access.ready && access.can(perm);

    const findings = useFindings({ engagement_id: engagementId }, target === 'finding' && canList('finding_view'));
    const testcases = useTestCases(engagementId, target === 'testcase' && canList('testcase_view'));
    const notes = useNotes(engagementId, target === 'note' && canList('note_view'));
    const linkIntel = useLinkIntel();

    const active = target === 'finding' ? findings : target === 'testcase' ? testcases : notes;
    const rows = useMemo(() => {
        const all: { id: string; title: string }[] =
            target === 'finding' ? (findings.data ?? []).map(f => ({ id: f.id, title: f.title }))
            : target === 'testcase' ? (testcases.data ?? []).map(t => ({ id: t.id, title: t.title }))
            : (notes.data ?? []).map(n => ({ id: n.id, title: n.title || 'Untitled note' }));
        const q = search.trim().toLowerCase();
        return q ? all.filter(r => r.title.toLowerCase().includes(q)) : all;
    }, [target, findings.data, testcases.data, notes.data, search]);

    const permFor = TARGETS.find(t => t.key === target)!.perm;
    const denied = !!engagementId && access.ready && !access.can(permFor);

    const link = async (entityId: string) => {
        try {
            await linkIntel.mutateAsync({ itemId, entityType: target, entityId });
            toast.success('Linked');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to link'));
        }
    };

    return (
        <Dialog open onOpenChange={() => onClose()}>
            <DialogContent className="bg-card border-border sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2">
                        <Link2 className="h-4 w-4 text-primary" /> Link to…
                    </DialogTitle>
                    <DialogDescription>Link this intel item to a finding, test case or note in an engagement.</DialogDescription>
                </DialogHeader>
                <div className="space-y-3">
                    <div className="space-y-1.5">
                        <Label className="text-sm text-muted-foreground">Engagement</Label>
                        <Select value={engagementId} onValueChange={v => { setEngagementId(v); setSearch(''); }}>
                            <SelectTrigger className="bg-slate-800/50 border-slate-700">
                                <SelectValue placeholder={engagementsLoading ? 'Loading…' : 'Choose an engagement'} />
                            </SelectTrigger>
                            <SelectContent>
                                {engagements.map(e => <SelectItem key={e.id} value={e.id}>{e.name}</SelectItem>)}
                            </SelectContent>
                        </Select>
                    </div>
                    <div className="flex gap-1.5" role="tablist" aria-label="Link target">
                        {TARGETS.map(t => (
                            <Button key={t.key} type="button" size="sm" role="tab" aria-selected={target === t.key}
                                variant={target === t.key ? 'default' : 'outline'}
                                className={cn('gap-1.5', target !== t.key && 'border-slate-700 text-slate-300 hover:bg-accent')}
                                onClick={() => setTarget(t.key)}>
                                <t.icon className="h-3.5 w-3.5" /> {t.label}
                            </Button>
                        ))}
                    </div>
                    <div className="relative">
                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                        <Input value={search} onChange={e => setSearch(e.target.value)} placeholder="Filter by title…"
                            className="pl-9 bg-slate-800/50 border-slate-700" disabled={!engagementId} />
                    </div>
                    <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-800 divide-y divide-slate-800">
                        {!engagementId ? (
                            <p className="p-4 text-sm text-muted-foreground">Choose an engagement first.</p>
                        ) : denied ? (
                            <p className="p-4 text-sm text-muted-foreground">You can&apos;t view these in this engagement.</p>
                        ) : active.isError ? (
                            <QueryError compact title="Couldn't load these" error={active.error} onRetry={() => { void active.refetch(); }} />
                        ) : active.isLoading ? (
                            <div className="flex justify-center p-6"><Spinner /></div>
                        ) : rows.length === 0 ? (
                            <p className="p-4 text-sm text-muted-foreground">Nothing to link here.</p>
                        ) : rows.map(r => {
                            const isLinked = linked[target].includes(r.id);
                            return (
                                <div key={r.id} className="flex items-center justify-between gap-2 px-3 py-2">
                                    <TruncatedText text={r.title} className="text-sm text-slate-200" />
                                    {isLinked ? (
                                        <span className="text-xs text-muted-foreground shrink-0">Linked</span>
                                    ) : (
                                        <Button size="sm" variant="outline" className="h-7 shrink-0 border-slate-700 hover:bg-accent"
                                            disabled={linkIntel.isPending} onClick={() => link(r.id)}>
                                            Link
                                        </Button>
                                    )}
                                </div>
                            );
                        })}
                    </div>
                </div>
            </DialogContent>
        </Dialog>
    );
}
