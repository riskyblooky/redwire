'use client';

import { ClipboardList, Search, Sparkles } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { cn } from '@/lib/utils';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cleanupStatusStyle } from '@/lib/cleanup-status';

/** A finding, test case or cleanup artifact as the report's item pickers read it. */
export interface ReportPickItem {
    id: string;
    title: string;
    category?: string | null;
    severity?: string;
    status?: string;
}

export type ReportItemKind = 'findings' | 'testcases' | 'cleanup';

/** The records a block lists, for its item picker (null: none). In a layout
 *  with no findings block (`countOnly`) key facts and the risk overview count
 *  the findings picked, so they get the findings picker. */
export function itemKindForBlock(blockType: string, countOnly = false): ReportItemKind | null {
    if (blockType === 'findings_summary' || blockType === 'finding_details') return 'findings';
    if (countOnly && (blockType === 'key_facts' || blockType === 'risk_overview')) return 'findings';
    if (blockType === 'test_cases') return 'testcases';
    if (blockType === 'cleanup') return 'cleanup';
    return null;
}

const META: Record<ReportItemKind, { label: string; icon: typeof Search; iconCls: string; badge: string }> = {
    findings: { label: 'Findings', icon: Search, iconCls: 'text-amber-400/70', badge: 'border-amber-500/30 text-amber-400' },
    testcases: { label: 'Test Cases', icon: ClipboardList, iconCls: 'text-emerald-400/70', badge: 'border-emerald-500/30 text-emerald-400' },
    cleanup: { label: 'Cleanup Artifacts', icon: Sparkles, iconCls: 'text-lime-400/70', badge: 'border-lime-500/30 text-lime-400' },
};

/** Which records this report includes (not saved with the layout; null =
 *  all). Shared by every block of the kind: picking a finding here picks it
 *  for the whole report. */
export function ReportItemPicker({ kind, items, selectedIds, onChange }: {
    kind: ReportItemKind;
    items: ReportPickItem[];
    selectedIds: Set<string> | null;
    onChange: (next: Set<string> | null) => void;
}) {
    const meta = META[kind];
    const Icon = meta.icon;
    const allSelected = selectedIds === null;
    const selectedCount = allSelected ? items.length : selectedIds.size;
    const isOn = (id: string) => allSelected || selectedIds.has(id);
    const toggle = (id: string) => {
        const next = new Set(allSelected ? items.map(i => i.id) : selectedIds);
        if (next.has(id)) next.delete(id); else next.add(id);
        onChange(next.size === items.length ? null : next);
    };
    return (
        <div className="rounded-lg border border-border bg-card/50 overflow-hidden">
            <div className="flex items-center justify-between px-4 py-2.5 border-b border-border bg-card/80">
                <div className="flex items-center gap-2">
                    <Icon className={cn('h-4 w-4', meta.iconCls)} />
                    <span className="text-xs font-semibold text-foreground">{meta.label} to include in this report</span>
                    <Badge variant="outline" className={cn('text-[10px] h-5 px-1.5', meta.badge)}>{selectedCount}/{items.length}</Badge>
                </div>
                <Button size="sm" variant="ghost" className="h-6 px-2 text-[10px] text-muted-foreground hover:text-foreground"
                    onClick={() => onChange(allSelected ? new Set() : null)}>
                    {allSelected ? 'Deselect All' : 'Select All'}
                </Button>
            </div>
            <p className="px-4 pt-2 text-[11px] text-muted-foreground">Not saved with the layout; applies to every block that lists {meta.label.toLowerCase()}.</p>
            <div className="max-h-[300px] overflow-y-auto">
                {items.length === 0 ? (
                    <div className="p-6 text-center"><p className="text-xs text-muted-foreground">No {meta.label.toLowerCase()} found for this engagement</p></div>
                ) : (
                    <div className="divide-y divide-border/50">
                        {items.map(item => (
                            <label key={item.id} className="flex items-center gap-3 px-4 py-2 hover:bg-accent/40 cursor-pointer transition-colors">
                                <Checkbox checked={isOn(item.id)} onCheckedChange={() => toggle(item.id)}
                                    className="border-slate-600 data-[state=checked]:bg-primary data-[state=checked]:border-primary" />
                                <div className="flex-1 min-w-0">
                                    <p className="text-xs font-medium text-foreground truncate">{item.title}</p>
                                    {kind === 'findings' && item.category && <p className="text-[10px] text-muted-foreground truncate">{item.category}</p>}
                                </div>
                                {kind === 'findings' && item.severity && (
                                    <Badge className={cn('text-[9px] h-4 px-1.5 border-none', SEVERITY_BADGE[item.severity] || SEVERITY_BADGE.INFO)}>{item.severity}</Badge>
                                )}
                                {kind === 'cleanup' && item.status && (
                                    <Badge className={cn('text-[9px] h-4 px-1.5 border', cleanupStatusStyle(item.status).badge)}>{cleanupStatusStyle(item.status).label}</Badge>
                                )}
                                {kind === 'testcases' && item.category && <span className="text-[10px] text-muted-foreground shrink-0">{item.category}</span>}
                            </label>
                        ))}
                    </div>
                )}
            </div>
        </div>
    );
}
