'use client';

import { useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { groupBlocks } from '@/lib/report-blocks';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import { BlockFormatBadges } from './block-format-badges';

/** "Add block": the registry's kinds in groups, with what each prints and
 *  the formats that leave it out. */
export function BlockPicker({ open, onOpenChange, registry, onPick }: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    registry: ReportBlockKind[];
    onPick: (kind: string) => void;
}) {
    const [q, setQ] = useState('');
    const groups = useMemo(() => {
        const needle = q.trim().toLowerCase();
        const shown = needle
            ? registry.filter(b => `${b.label} ${b.description} ${b.kind}`.toLowerCase().includes(needle))
            : registry;
        return groupBlocks(shown);
    }, [registry, q]);

    return (
        <Dialog open={open} onOpenChange={o => { onOpenChange(o); if (!o) setQ(''); }}>
            <DialogContent className="max-w-2xl max-h-[85vh]">
                <DialogHeader>
                    <DialogTitle className="text-foreground">Add a block</DialogTitle>
                    <DialogDescription className="text-muted-foreground">
                        Each block is one part of the report, printed in the layout&apos;s order.
                    </DialogDescription>
                </DialogHeader>
                <div className="relative">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                    <Input autoFocus value={q} onChange={e => setQ(e.target.value)} placeholder="Search blocks…"
                        aria-label="Search blocks" className="pl-9 bg-background border-input text-foreground" />
                </div>
                <div className="min-h-0 flex-1 overflow-y-auto space-y-4 pr-1">
                    {groups.length === 0 && <p className="py-8 text-center text-sm text-muted-foreground">No block matches.</p>}
                    {groups.map(g => (
                        <section key={g.label} className="space-y-1.5">
                            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{g.label}</h3>
                            <div className="grid gap-1.5 sm:grid-cols-2">
                                {g.blocks.map(b => (
                                    <button key={b.kind} type="button" data-kind={b.kind}
                                        onClick={() => { onPick(b.kind); onOpenChange(false); setQ(''); }}
                                        className="rounded-lg border border-border bg-card p-3 text-left transition-colors hover:border-primary/50 hover:bg-accent focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring">
                                        <span className="flex items-center gap-2">
                                            <span className="text-sm font-medium text-foreground">{b.label}</span>
                                            <BlockFormatBadges block={b} />
                                        </span>
                                        <span className="mt-1 block text-xs text-muted-foreground line-clamp-3">{b.description}</span>
                                    </button>
                                ))}
                            </div>
                        </section>
                    ))}
                </div>
            </DialogContent>
        </Dialog>
    );
}
