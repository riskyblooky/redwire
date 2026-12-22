'use client';

/**
 * Tools above a report text block's editor (docs/report-engine-weasyprint.md
 * 7.3, 9.4, 9.5): Insert variable, mention a finding or a figure, insert from
 * the content library; and the panel a library-linked block shows instead of
 * its editor (Edit in library / Detach and edit here).
 *
 * Mentions need an engagement (they point at its findings and evidence): the
 * template editor has none, so there the buttons explain that instead.
 */
import { Fragment, useMemo, useState } from 'react';
import Link from 'next/link';
import type { Editor } from '@tiptap/core';
import { AtSign, Braces, ExternalLink, Image as ImageIcon, Library, Search, Unlink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Spinner } from '@/components/ui/spinner';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn } from '@/lib/utils';
import { groupReportVariables, useReportVariables } from '@/lib/hooks/use-report-variables';
import { useMentionTargets } from '@/lib/hooks/use-reports';
import { useReportContentItem, useReportContentItems, type ReportContentItem } from '@/lib/hooks/use-report-content';
import { findingMentionLabel, insertMention, insertVariable } from '@/lib/report-mentions';

export interface MentionScope {
    engagementId: string;
    /** The saved layout: numbers follow its finding blocks. */
    layoutId?: string | null;
}

/** Where "Edit in library" goes. */
export const libraryItemHref = (id: string) => `/templates?tab=report-content&item=${encodeURIComponent(id)}`;

function VariableMenu({ editor }: { editor: Editor | null }) {
    const { data: variables = [] } = useReportVariables();
    const groups = useMemo(() => groupReportVariables(variables), [variables]);
    return (
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <Button type="button" variant="outline" size="sm" className="h-7 gap-1.5 border-border text-xs" disabled={!editor || !variables.length}>
                    <Braces className="h-3.5 w-3.5" /> Insert variable
                </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" onCloseAutoFocus={(e) => e.preventDefault()}
                className="w-96 max-h-[min(60vh,var(--radix-dropdown-menu-content-available-height))] overflow-y-auto">
                {groups.map(([g, vars], gi) => (
                    <Fragment key={g}>
                        {gi > 0 && <DropdownMenuSeparator />}
                        <DropdownMenuLabel className="text-xs text-muted-foreground">{g}</DropdownMenuLabel>
                        {vars.map(v => (
                            <DropdownMenuItem key={v.name} onSelect={() => { if (editor) insertVariable(editor, v.name); }}
                                className="flex flex-col items-start gap-0.5" data-testid={`report-var-${v.name}`}>
                                <span className="font-mono text-xs text-primary">{`{{ ${v.name} }}`}</span>
                                <span className="text-xs text-muted-foreground">{v.description} e.g. {v.example}</span>
                            </DropdownMenuItem>
                        ))}
                    </Fragment>
                ))}
            </DropdownMenuContent>
        </DropdownMenu>
    );
}

function MentionPickers({ editor, scope }: { editor: Editor | null; scope: MentionScope }) {
    const [open, setOpen] = useState<'finding' | 'figure' | null>(null);
    const { data, isLoading, isError } = useMentionTargets(scope.engagementId, scope.layoutId, open !== null);
    const empty = (what: string) => (isLoading ? <div className="flex justify-center py-4"><Spinner /></div>
        : isError ? <p className="py-4 text-center text-xs text-red-400">Couldn&apos;t load the {what}.</p>
            : null);
    const pick = (kind: 'finding' | 'figure', id: string, label: string) => {
        setOpen(null);
        if (editor) insertMention(editor, kind, id, label);
    };
    return (
        <>
            <Popover open={open === 'finding'} onOpenChange={o => setOpen(o ? 'finding' : null)}>
                <PopoverTrigger asChild>
                    <Button type="button" variant="outline" size="sm" className="h-7 gap-1.5 border-border text-xs" disabled={!editor}
                        title="Link to a finding: the report prints its current number (F03) as a link to it">
                        <AtSign className="h-3.5 w-3.5" /> Mention finding
                    </Button>
                </PopoverTrigger>
                <PopoverContent align="start" className="w-[26rem] p-0" onCloseAutoFocus={(e) => e.preventDefault()}>
                    <Command>
                        <CommandInput placeholder="Search findings…" />
                        <CommandList className="max-h-72">
                            {empty('findings') ?? <CommandEmpty>No findings.</CommandEmpty>}
                            <CommandGroup>
                                {(data?.findings ?? []).map(f => (
                                    <CommandItem key={f.id} value={`${f.ref ?? ''} ${f.title} ${f.id}`}
                                        onSelect={() => pick('finding', f.id, findingMentionLabel(f.ref))}
                                        className="flex items-center gap-2">
                                        <span className={cn('font-mono text-xs w-10 shrink-0', f.ref ? 'text-foreground' : 'text-muted-foreground')}>
                                            {f.ref ?? '—'}
                                        </span>
                                        <span className="truncate flex-1">{f.title}</span>
                                        <Badge variant="outline" className={cn('text-[10px] shrink-0', SEVERITY_BADGE[f.severity])}>{f.severity}</Badge>
                                    </CommandItem>
                                ))}
                            </CommandGroup>
                        </CommandList>
                        <p className="border-t border-border px-3 py-2 text-[11px] text-muted-foreground">
                            Numbers are this layout&apos;s; “—” means the report leaves the finding out (it prints “[finding not in this report]”).
                        </p>
                    </Command>
                </PopoverContent>
            </Popover>
            <Popover open={open === 'figure'} onOpenChange={o => setOpen(o ? 'figure' : null)}>
                <PopoverTrigger asChild>
                    <Button type="button" variant="outline" size="sm" className="h-7 gap-1.5 border-border text-xs" disabled={!editor}
                        title="Link to an evidence image the report prints: the PDF prints “Figure N”">
                        <ImageIcon className="h-3.5 w-3.5" /> Mention figure
                    </Button>
                </PopoverTrigger>
                <PopoverContent align="start" className="w-[26rem] p-0" onCloseAutoFocus={(e) => e.preventDefault()}>
                    <Command>
                        <CommandInput placeholder="Search figures…" />
                        <CommandList className="max-h-72">
                            {empty('figures') ?? <CommandEmpty>No evidence images in this report.</CommandEmpty>}
                            <CommandGroup>
                                {(data?.figures ?? []).map(g => (
                                    <CommandItem key={g.id} value={`${g.finding_ref} ${g.caption} ${g.filename} ${g.id}`}
                                        onSelect={() => pick('figure', g.id, g.caption ? `“${g.caption}” (${g.finding_ref})` : `Figure (${g.finding_ref})`)}
                                        className="flex items-center gap-2">
                                        <span className="font-mono text-xs w-10 shrink-0">{g.finding_ref}</span>
                                        <span className="truncate flex-1">{g.caption || g.filename}</span>
                                    </CommandItem>
                                ))}
                            </CommandGroup>
                        </CommandList>
                    </Command>
                </PopoverContent>
            </Popover>
        </>
    );
}

/** Pick a library item to link the block to. */
export function LibraryPickerDialog({ open, onOpenChange, onPick, hasOwnText }: {
    open: boolean; onOpenChange: (o: boolean) => void; onPick: (item: ReportContentItem) => void; hasOwnText: boolean;
}) {
    const [q, setQ] = useState('');
    const { data: items = [], isLoading, isError } = useReportContentItems();
    const needle = q.trim().toLowerCase();
    const shown = needle
        ? items.filter(i => `${i.name} ${i.description ?? ''} ${(i.tags ?? []).join(' ')} ${i.content}`.toLowerCase().includes(needle))
        : items;
    return (
        <Dialog open={open} onOpenChange={o => { onOpenChange(o); if (!o) setQ(''); }}>
            <DialogContent className="max-w-2xl max-h-[80vh] flex flex-col">
                <DialogHeader>
                    <DialogTitle>Insert from library</DialogTitle>
                    <DialogDescription>
                        The block prints the item&apos;s current text, so a change in the library shows in every report that uses it.
                        {hasOwnText && <span className="block mt-1 text-amber-500">This block&apos;s own text will be replaced.</span>}
                    </DialogDescription>
                </DialogHeader>
                <div className="relative">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                    <Input autoFocus value={q} onChange={e => setQ(e.target.value)} placeholder="Search the library…" className="pl-9" />
                </div>
                <div className="overflow-y-auto space-y-1.5 min-h-0">
                    {isLoading && <div className="flex justify-center py-6"><Spinner /></div>}
                    {isError && <p className="text-sm text-red-400 py-6 text-center">Couldn&apos;t load the library.</p>}
                    {!isLoading && !isError && shown.length === 0 && <p className="text-sm text-muted-foreground py-6 text-center">No library items.</p>}
                    {shown.map(i => (
                        <button key={i.id} type="button" onClick={() => { onPick(i); onOpenChange(false); setQ(''); }}
                            className="w-full text-left rounded-md border border-border p-3 hover:bg-accent">
                            <div className="flex items-center gap-2">
                                <span className="font-medium text-foreground">{i.name}</span>
                                {i.is_system && <Badge variant="secondary" className="text-[10px]">System</Badge>}
                            </div>
                            {i.description && <p className="text-xs text-muted-foreground mt-0.5">{i.description}</p>}
                            <p className="text-xs text-muted-foreground mt-1 line-clamp-2 whitespace-pre-line">{i.content}</p>
                        </button>
                    ))}
                </div>
            </DialogContent>
        </Dialog>
    );
}

/** The toolbar above a text block's own editor. */
export function TextBlockToolbar({ editor, mentions, canEdit, onLinkLibrary, hasOwnText }: {
    editor: Editor | null;
    /** Absent in the template editor (no engagement). */
    mentions?: MentionScope;
    canEdit: boolean;
    onLinkLibrary: (item: ReportContentItem) => void;
    hasOwnText: boolean;
}) {
    const [libraryOpen, setLibraryOpen] = useState(false);
    if (!canEdit) return null;
    return (
        <div className="flex flex-wrap items-center gap-1.5" data-testid="text-block-toolbar">
            <VariableMenu editor={editor} />
            {mentions ? <MentionPickers editor={editor} scope={mentions} /> : (
                <span className="text-[11px] text-muted-foreground px-1"
                    title="A mention points at one engagement's finding or evidence. Add mentions in the layout on the engagement's Reporting tab.">
                    Finding and figure mentions: in an engagement&apos;s layout.
                </span>
            )}
            <Button type="button" variant="outline" size="sm" className="h-7 gap-1.5 border-border text-xs" onClick={() => setLibraryOpen(true)}>
                <Library className="h-3.5 w-3.5" /> Insert from library
            </Button>
            <LibraryPickerDialog open={libraryOpen} onOpenChange={setLibraryOpen} onPick={onLinkLibrary} hasOwnText={hasOwnText} />
        </div>
    );
}

/** A block linked to a library item: what it prints, and the ways out. */
export function LinkedLibraryItem({ itemId, canEdit, onDetach }: {
    itemId: string; canEdit: boolean; onDetach: (content: string) => void;
}) {
    const { data: item, isLoading, isError } = useReportContentItem(itemId);
    return (
        <div className="rounded-lg border border-border bg-secondary/40 p-3 text-sm text-muted-foreground space-y-2" data-testid="linked-library-item">
            <div className="flex items-start gap-2">
                <Library className="h-4 w-4 mt-0.5 shrink-0" />
                <div className="min-w-0 flex-1">
                    <p className="text-foreground">
                        Uses library item{' '}
                        {isLoading ? <span className="font-mono text-xs">…</span>
                            : item ? <span className="font-medium">{item.name}</span>
                                : <span className="font-mono text-xs">{itemId}</span>}
                        {item?.is_system && <Badge variant="secondary" className="ml-2 text-[10px]">System</Badge>}
                    </p>
                    <p className="text-xs mt-0.5">The report prints the library item&apos;s current text, so it can&apos;t be edited here.</p>
                    {isError && <p className="text-xs text-red-400 mt-1">The item could not be loaded (deleted?).</p>}
                </div>
            </div>
            {item && (
                <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded border border-border bg-background/50 p-2 font-sans text-xs text-foreground/80">
                    {item.content || '(empty)'}
                </pre>
            )}
            <div className="flex flex-wrap gap-2">
                <Button asChild type="button" variant="outline" size="sm" className="h-7 gap-1.5 border-border text-xs">
                    <Link href={libraryItemHref(itemId)} target="_blank" rel="noopener">
                        <ExternalLink className="h-3.5 w-3.5" /> Edit in library
                    </Link>
                </Button>
                {canEdit && (
                    <Button type="button" variant="outline" size="sm" className="h-7 gap-1.5 border-border text-xs" disabled={!item}
                        onClick={() => item && onDetach(item.content)}
                        title="Copy the item's text into this block and stop following the library">
                        <Unlink className="h-3.5 w-3.5" /> Detach and edit here
                    </Button>
                )}
            </div>
        </div>
    );
}
