'use client';

/**
 * One block's editor fields (title, marking, page break, text, extras,
 * options form), shared by the block list editor's single-block pane and
 * every card of its expanded view; and the pieces both show about a block's
 * title mark (the badge, and the note offering to clear a mark the marking
 * profile in force no longer uses).
 */
import type { ReactNode } from 'react';
import type { Editor } from '@tiptap/core';
import { ShieldAlert, ShieldOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import type { OptionsContext } from '@/lib/report-blocks';
import {
    clearMarking, detachFromLibrary, linkToLibrary, type BlockMarkState, type LocalSection,
} from '@/lib/report-sections';
import { LinkedLibraryItem, TextBlockToolbar, type MentionScope } from './text-block-tools';
import { BlockOptionsForm } from './block-options-form';
import { BlockFormatBadges } from './block-format-badges';

/** Whose marking profile a block's mark is checked against: the
 *  engagement's (Report Builder) or the default one (template editor). */
export type MarkingOwner = 'engagement' | 'template';

/** The badge's tooltip for a block's title mark. */
export function markTooltip(state: BlockMarkState, owner: MarkingOwner = 'engagement'): string {
    if (state.kind === 'none') return '';
    if (state.kind === 'valid') return state.label ? `Block marked ${state.text} (${state.label})` : `Block marked ${state.text}`;
    if (state.reason === 'no-profile') {
        return owner === 'engagement'
            ? `Marked ${state.text}, but this engagement has no marking profile, so the mark isn't printed`
            : `Marked ${state.text}, but there is no default marking profile, so the mark has no level to check against`;
    }
    return owner === 'engagement'
        ? `Marked ${state.text}, but ${state.level} isn't a level of this engagement's profile (it still prints, ranked above the profile's levels)`
        : `Marked ${state.text}, but ${state.level} isn't a level of the default marking profile`;
}

/** The mark on a block row / card header: greyed when the profile in force
 *  doesn't use it. */
export function MarkBadge({ state, owner }: { state: BlockMarkState; owner?: MarkingOwner }) {
    if (state.kind === 'none') return null;
    const unused = state.kind === 'unused';
    return (
        <span data-mark-state={state.kind} title={markTooltip(state, owner)}
            className={cn('flex items-center gap-0.5 whitespace-nowrap rounded border px-1 text-[10px]',
                unused ? 'border-dashed border-border text-muted-foreground/70' : 'border-border text-muted-foreground')}>
            {unused ? <ShieldOff className="h-3 w-3" /> : <ShieldAlert className="h-3 w-3 text-red-400" />}
            {state.text}
            {unused && <span>· {state.reason === 'no-profile' ? 'not in use' : 'not in profile'}</span>}
        </span>
    );
}

/** In the block's editor: why its mark isn't used, and a way to clear it. */
export function UnusedMarkNote({ state, owner, canEdit, onClear }: {
    state: BlockMarkState;
    owner?: MarkingOwner;
    canEdit: boolean;
    onClear: () => void;
}) {
    if (state.kind !== 'unused') return null;
    return (
        <div data-testid="unused-mark-note"
            className="flex flex-wrap items-center gap-2 rounded-md border border-dashed border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            <ShieldOff className="h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0 flex-1">{markTooltip(state, owner)}.</span>
            {canEdit && (
                <Button type="button" size="sm" variant="outline" className="h-7 border-border text-xs" onClick={onClear}>
                    Clear marking
                </Button>
            )}
        </div>
    );
}

export interface BlockFieldsProps {
    section: LocalSection;
    block?: ReportBlockKind;
    /** The registry has loaded (an unknown kind is only flagged then). */
    registryLoaded: boolean;
    canEdit: boolean;
    error?: string;
    ctx: OptionsContext;
    markState: BlockMarkState;
    markingOwner?: MarkingOwner;
    mentions?: MentionScope;
    /** The kind's label and description above the fields (the single-block pane). */
    showHeader?: boolean;
    patch: (p: Partial<LocalSection>, meta?: { silent?: boolean }) => void;
    /** Replace the block (library link / detach, clear marking). */
    update: (fn: (s: LocalSection) => LocalSection) => void;
    renderMarking?: (s: LocalSection, set: (level: string | null, suffix: string | null) => void) => ReactNode;
    renderText: (s: LocalSection, setContent: (content: string, meta?: { silent?: boolean }) => void,
        onEditorReady: (editor: Editor) => void) => ReactNode;
    renderExtras?: (s: LocalSection, block?: ReportBlockKind) => ReactNode;
    /** This block's text editor, once ready (for the toolbar). */
    textEditor: Editor | null;
    onEditorReady: (editor: Editor) => void;
    /** Which fields: all of them (the single-block pane), or the expanded
     *  view's split: the card body (title, content, extras) and its
     *  settings panel (marking, new page, options). */
    part?: 'all' | 'content' | 'settings';
}

export function BlockFields({
    section, block, registryLoaded, canEdit, error, ctx, markState, markingOwner, mentions, showHeader,
    patch, update, renderMarking, renderText, renderExtras, textEditor, onEditorReady, part = 'all',
}: BlockFieldsProps) {
    const s = section;
    const content = part !== 'settings', settings = part !== 'content';
    const titleId = `block-title-${s.localId}`;
    const breakId = `block-page-break-${s.localId}`;
    return (
        <div className="space-y-4">
            {showHeader && (
                <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-semibold uppercase tracking-wide text-primary">{block?.label ?? s.block_type}</span>
                        {block && <BlockFormatBadges block={block} />}
                    </div>
                    {block?.description && <p className="text-xs text-muted-foreground">{block.description}</p>}
                </div>
            )}
            {content && !block && registryLoaded && (
                <p className="text-xs text-amber-500">This block type isn&apos;t known to this version, so its options can&apos;t be edited here.</p>
            )}
            {content && error && (
                <p role="alert" className="rounded-md border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                    {error}
                </p>
            )}

            {content && <div className="space-y-1.5">
                <Label htmlFor={titleId} className="text-xs text-muted-foreground uppercase tracking-wide">Title</Label>
                <Input id={titleId} value={s.title} maxLength={500} disabled={!canEdit}
                    onChange={e => patch({ title: e.target.value })}
                    className="h-9 bg-background border-input text-foreground" />
            </div>}

            {settings && renderMarking?.(s, (level, suffix) => patch({ classification_level: level, classification_suffix: suffix }))}
            {settings && renderMarking && (
                <p className="text-xs text-muted-foreground -mt-2">
                    Marks the <span className="text-foreground">block title</span> only.
                    {s.block_type === 'text'
                        ? ' Body paragraphs are not auto-marked: prefix each portion in the content yourself (e.g. “(U) …”).'
                        : ' Findings, test cases and cleanup entries are marked by the profile’s table rules.'}
                </p>
            )}
            {settings && <UnusedMarkNote state={markState} owner={markingOwner} canEdit={canEdit} onClear={() => update(clearMarking)} />}

            {settings && <div className="flex items-center gap-3">
                <Switch id={breakId} checked={!!s.page_break_before} disabled={!canEdit}
                    onCheckedChange={v => patch({ page_break_before: v })} />
                <Label htmlFor={breakId} className="text-xs text-muted-foreground uppercase tracking-wide cursor-pointer">Start on a new page</Label>
            </div>}

            {content && s.block_type === 'text' && (
                <div className="space-y-1.5">
                    <Label className="text-xs text-muted-foreground uppercase tracking-wide">Content</Label>
                    {s.content_ref_id ? (
                        <LinkedLibraryItem itemId={s.content_ref_id} canEdit={canEdit}
                            onDetach={content => update(x => detachFromLibrary(x, content))} />
                    ) : (
                        <>
                            <TextBlockToolbar canEdit={canEdit} mentions={mentions} hasOwnText={!!s.content.trim()}
                                editor={textEditor}
                                onLinkLibrary={item => update(x => linkToLibrary(x, item.id))} />
                            {renderText(s, (content, meta) => patch({ content }, meta), onEditorReady)}
                        </>
                    )}
                </div>
            )}

            {content && renderExtras?.(s, block)}

            {settings && block && (
                <div className={cn(part === 'all' && 'border-t border-border pt-4')}>
                    <BlockOptionsForm block={block} options={s.options} disabled={!canEdit} ctx={ctx}
                        onChange={options => patch({ options })} />
                </div>
            )}
        </div>
    );
}
