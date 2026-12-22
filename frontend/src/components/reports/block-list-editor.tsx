'use client';

/**
 * The block list editor shared by the Reporting tab's layout builder and the
 * layout template editor: an ordered list of blocks (drag to reorder, add
 * from the picker, duplicate, remove) beside the selected block's editor
 * (title, marking, page break, text, options form generated from the kind's
 * schema). Callers supply what differs: the marking control, the text editor,
 * extras under a block (item pickers, review threads) and an optional preview
 * column.
 */
import { useState, type ReactNode } from 'react';
import type { Editor } from '@tiptap/core';
import {
    DndContext, closestCenter, KeyboardSensor, PointerSensor, useSensor, useSensors, type DragEndEvent,
} from '@dnd-kit/core';
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { AlertCircle, Copy, GripVertical, LayoutTemplate, Library, Plus, SeparatorHorizontal, ShieldAlert, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import { summariseOptions, type OptionsContext } from '@/lib/report-blocks';
import {
    detachFromLibrary, duplicateBlock, insertBlock, linkToLibrary, moveBlock, newBlock, removeBlock, type LocalSection,
} from '@/lib/report-sections';
import { LinkedLibraryItem, TextBlockToolbar, type MentionScope } from './text-block-tools';
import { BlockOptionsForm } from './block-options-form';
import { BlockFormatBadges } from './block-format-badges';
import { BlockPicker } from './block-picker';

export type SectionsUpdater = (fn: (prev: LocalSection[]) => LocalSection[], meta?: { silent?: boolean }) => void;

export interface BlockListEditorProps {
    sections: LocalSection[];
    /** Functional update; `silent` = not an unsaved change (a live text
     *  section that saved itself). */
    onChange: SectionsUpdater;
    registry: ReportBlockKind[];
    selectedId: string | null;
    onSelect: (localId: string | null) => void;
    canEdit: boolean;
    /** Errors from the last save, by localId (422 messages). */
    errors?: Record<string, string>;
    ctx?: OptionsContext;
    /** Asked before a block is removed; resolve false to keep it. */
    confirmRemove?: (s: LocalSection) => Promise<boolean>;
    renderMarking?: (s: LocalSection, set: (level: string | null, suffix: string | null) => void) => ReactNode;
    /** The text block's editor; pass `onEditorReady` to it so the toolbar
     *  (variables, mentions, library) can insert at the cursor. */
    renderText: (s: LocalSection, setContent: (content: string, meta?: { silent?: boolean }) => void,
        onEditorReady: (editor: Editor) => void) => ReactNode;
    /** Finding / figure mentions: the engagement (and saved layout) they
     *  point into. Absent in the template editor. */
    mentions?: MentionScope;
    /** Below the block's fields: item pickers, review threads. */
    renderExtras?: (s: LocalSection, block?: ReportBlockKind) => ReactNode;
    /** Extra badges on a row (open review threads). */
    rowBadges?: (s: LocalSection) => ReactNode;
    /** Buttons beside "Add block" (the preview toggle). */
    headerActions?: ReactNode;
    /** A third column (the block preview). */
    preview?: ReactNode;
}

function markingText(s: LocalSection) {
    if (!s.classification_level) return null;
    return s.classification_suffix ? `${s.classification_level}//${s.classification_suffix}` : s.classification_level;
}

function BlockRow({ section, block, selected, summary, error, canEdit, badges, onSelect, onDuplicate, onRemove }: {
    section: LocalSection;
    block?: ReportBlockKind;
    selected: boolean;
    summary: string;
    error?: string;
    canEdit: boolean;
    badges?: ReactNode;
    onSelect: () => void;
    onDuplicate: () => void;
    onRemove: () => void;
}) {
    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: section.localId });
    const style = { transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.5 : 1 };
    const marking = markingText(section);
    return (
        <div ref={setNodeRef} style={style} data-block-row={section.block_type}
            className={cn(
                'group flex items-start gap-1.5 rounded-lg border p-2 transition-colors cursor-pointer',
                selected ? 'border-primary/50 bg-primary/10' : 'border-border bg-card/60 hover:bg-accent/50',
                error && 'border-destructive/60',
            )}
            onClick={onSelect}>
            <button type="button" aria-label="Drag to reorder" {...attributes} {...listeners} disabled={!canEdit}
                onClick={e => e.stopPropagation()}
                className="mt-0.5 p-1 rounded text-muted-foreground hover:text-foreground hover:bg-accent cursor-grab active:cursor-grabbing touch-none disabled:cursor-default disabled:opacity-40">
                <GripVertical className="h-4 w-4" />
            </button>
            <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5 min-w-0">
                    <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wide text-primary">{block?.label ?? section.block_type}</span>
                    {block && <BlockFormatBadges block={block} compact />}
                </div>
                <p className={cn('text-sm font-medium truncate', section.title ? 'text-foreground' : 'text-muted-foreground italic')}>
                    {section.title || 'Untitled'}
                </p>
                {summary && <p className="text-[11px] text-muted-foreground truncate" title={summary}>{summary}</p>}
                {error && <p className="text-[11px] text-destructive line-clamp-2">{error}</p>}
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1">
                <div className="flex items-center gap-1">
                    {error && <AlertCircle className="h-3.5 w-3.5 text-destructive" aria-label="Has an error" />}
                    {badges}
                    {marking && (
                        <span className="flex items-center gap-0.5 rounded border border-border px-1 text-[10px] text-muted-foreground" title={`Title marked ${marking}`}>
                            <ShieldAlert className="h-3 w-3 text-red-400" />{marking}
                        </span>
                    )}
                    {section.page_break_before && (
                        <span title="Starts on a new page" aria-label="Starts on a new page" className="text-muted-foreground">
                            <SeparatorHorizontal className="h-3.5 w-3.5" />
                        </span>
                    )}
                    {section.content_ref_id && (
                        <span title="Prints a library item" aria-label="Prints a library item" className="text-muted-foreground">
                            <Library className="h-3.5 w-3.5" />
                        </span>
                    )}
                </div>
                {canEdit && (
                    <div className={cn('flex items-center transition-opacity', selected ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100')}>
                        <Button type="button" variant="ghost" size="icon" aria-label="Duplicate block" title="Duplicate"
                            className="h-6 w-6 text-muted-foreground hover:text-foreground"
                            onClick={e => { e.stopPropagation(); onDuplicate(); }}>
                            <Copy className="h-3 w-3" />
                        </Button>
                        <Button type="button" variant="ghost" size="icon" aria-label="Remove block" title="Remove"
                            className="h-6 w-6 text-muted-foreground hover:text-destructive"
                            onClick={e => { e.stopPropagation(); onRemove(); }}>
                            <Trash2 className="h-3 w-3" />
                        </Button>
                    </div>
                )}
            </div>
        </div>
    );
}

export function BlockListEditor({
    sections, onChange, registry, selectedId, onSelect, canEdit, errors = {}, ctx = {}, confirmRemove,
    renderMarking, renderText, renderExtras, rowBadges, headerActions, preview, mentions,
}: BlockListEditorProps) {
    const [pickerOpen, setPickerOpen] = useState(false);
    // The selected text block's editor (for the toolbar), by block.
    const [textEditor, setTextEditor] = useState<{ localId: string; editor: Editor } | null>(null);
    const sensors = useSensors(
        useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
        useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
    );
    const byKind = new Map(registry.map(b => [b.kind, b]));
    const selected = sections.find(s => s.localId === selectedId) ?? null;
    const selectedBlock = selected ? byKind.get(selected.block_type) : undefined;

    const patch = (localId: string, p: Partial<LocalSection>, meta?: { silent?: boolean }) =>
        onChange(prev => prev.map(s => (s.localId === localId ? { ...s, ...p } : s)), meta);

    const handleDragEnd = (e: DragEndEvent) => {
        if (e.over && e.active.id !== e.over.id) onChange(prev => moveBlock(prev, String(e.active.id), String(e.over!.id)));
    };
    const add = (kind: string) => {
        const b = newBlock(kind, registry);
        // After the selected block, else at the end.
        const at = selected ? sections.findIndex(s => s.localId === selected.localId) + 1 : null;
        onChange(prev => insertBlock(prev, b, at));
        onSelect(b.localId);
    };
    const duplicate = (localId: string) => {
        const { list, copy } = duplicateBlock(sections, localId);
        if (!copy) return;
        onChange(() => list);
        onSelect(copy.localId);
    };
    const remove = async (s: LocalSection) => {
        if (confirmRemove && !(await confirmRemove(s))) return;
        onChange(prev => removeBlock(prev, s.localId));
        if (selectedId === s.localId) onSelect(null);
    };

    const cols = preview
        ? { list: 'xl:col-span-3 lg:col-span-5', editor: 'xl:col-span-5 lg:col-span-7', preview: 'xl:col-span-4 lg:col-span-12' }
        : { list: 'lg:col-span-5', editor: 'lg:col-span-7', preview: '' };

    return (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4" data-testid="block-list-editor">
            {/* Block list */}
            <div className={cn('space-y-3 min-w-0', cols.list)}>
                <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">Blocks</h3>
                    <div className="flex items-center gap-2">
                        {headerActions}
                        <Button type="button" size="sm" variant="outline" className="h-8 gap-1.5 border-border" disabled={!canEdit || registry.length === 0}
                            onClick={() => setPickerOpen(true)}>
                            <Plus className="h-3.5 w-3.5" /> Add block
                        </Button>
                    </div>
                </div>
                {sections.length === 0 ? (
                    <div className="text-center py-12 border border-dashed border-border rounded-lg">
                        <LayoutTemplate className="h-10 w-10 mx-auto text-muted-foreground/50 mb-3" />
                        <p className="text-sm text-muted-foreground">No blocks yet</p>
                        <p className="text-xs text-muted-foreground mt-1">Use &ldquo;Add block&rdquo; to build the report.</p>
                    </div>
                ) : (
                    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
                        <SortableContext items={sections.map(s => s.localId)} strategy={verticalListSortingStrategy}>
                            <div className="space-y-1.5">
                                {sections.map(s => {
                                    const b = byKind.get(s.block_type);
                                    return (
                                        <BlockRow key={s.localId} section={s} block={b} canEdit={canEdit}
                                            selected={s.localId === selectedId}
                                            summary={b ? summariseOptions(b, s.options, ctx) : ''}
                                            error={errors[s.localId]}
                                            badges={rowBadges?.(s)}
                                            onSelect={() => onSelect(s.localId)}
                                            onDuplicate={() => duplicate(s.localId)}
                                            onRemove={() => { void remove(s); }} />
                                    );
                                })}
                            </div>
                        </SortableContext>
                    </DndContext>
                )}
            </div>

            {/* Selected block */}
            <div className={cn('min-w-0', cols.editor)}>
                {selected ? (
                    <div className="space-y-4 p-4 rounded-lg border border-border bg-card/40" data-testid="block-editor">
                        <div className="space-y-1">
                            <div className="flex items-center gap-2 flex-wrap">
                                <span className="text-xs font-semibold uppercase tracking-wide text-primary">{selectedBlock?.label ?? selected.block_type}</span>
                                {selectedBlock && <BlockFormatBadges block={selectedBlock} />}
                            </div>
                            {selectedBlock?.description && <p className="text-xs text-muted-foreground">{selectedBlock.description}</p>}
                            {!selectedBlock && registry.length > 0 && (
                                <p className="text-xs text-amber-500">This block type isn&apos;t known to this version, so its options can&apos;t be edited here.</p>
                            )}
                        </div>
                        {errors[selected.localId] && (
                            <p role="alert" className="rounded-md border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                                {errors[selected.localId]}
                            </p>
                        )}

                        <div className="space-y-1.5">
                            <Label htmlFor="block-title" className="text-xs text-muted-foreground uppercase tracking-wide">Title</Label>
                            <Input id="block-title" value={selected.title} maxLength={500} disabled={!canEdit}
                                onChange={e => patch(selected.localId, { title: e.target.value })}
                                className="h-9 bg-background border-input text-foreground" />
                        </div>

                        {renderMarking?.(selected, (level, suffix) => patch(selected.localId, { classification_level: level, classification_suffix: suffix }))}
                        {renderMarking && (
                            <p className="text-xs text-muted-foreground -mt-2">
                                Marks the <span className="text-foreground">block title</span> only.
                                {selected.block_type === 'text'
                                    ? ' Body paragraphs are not auto-marked: prefix each portion in the content yourself (e.g. “(U) …”).'
                                    : ' Findings, test cases and cleanup entries are marked by the profile’s table rules.'}
                            </p>
                        )}

                        <div className="flex items-center gap-3">
                            <Switch id="block-page-break" checked={!!selected.page_break_before} disabled={!canEdit}
                                onCheckedChange={v => patch(selected.localId, { page_break_before: v })} />
                            <Label htmlFor="block-page-break" className="text-xs text-muted-foreground uppercase tracking-wide cursor-pointer">Start on a new page</Label>
                        </div>

                        {selected.block_type === 'text' && (
                            <div className="space-y-1.5">
                                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Content</Label>
                                {selected.content_ref_id ? (
                                    <LinkedLibraryItem itemId={selected.content_ref_id} canEdit={canEdit}
                                        onDetach={content => onChange(prev => prev.map(s => (s.localId === selected.localId ? detachFromLibrary(s, content) : s)))} />
                                ) : (
                                    <>
                                        <TextBlockToolbar canEdit={canEdit} mentions={mentions} hasOwnText={!!selected.content.trim()}
                                            editor={textEditor?.localId === selected.localId ? textEditor.editor : null}
                                            onLinkLibrary={item => onChange(prev => prev.map(s => (s.localId === selected.localId ? linkToLibrary(s, item.id) : s)))} />
                                        {renderText(selected, (content, meta) => patch(selected.localId, { content }, meta),
                                            (editor) => setTextEditor(cur => (cur?.localId === selected.localId && cur.editor === editor ? cur : { localId: selected.localId, editor })))}
                                    </>
                                )}
                            </div>
                        )}

                        {renderExtras?.(selected, selectedBlock)}

                        {selectedBlock && (
                            <div className="border-t border-border pt-4">
                                <BlockOptionsForm block={selectedBlock} options={selected.options} disabled={!canEdit} ctx={ctx}
                                    onChange={options => patch(selected.localId, { options })} />
                            </div>
                        )}
                    </div>
                ) : (
                    <div className="flex items-center justify-center h-full min-h-[300px] rounded-lg border border-dashed border-border">
                        <div className="text-center px-4">
                            <LayoutTemplate className="h-10 w-10 mx-auto text-muted-foreground/50 mb-3" />
                            <p className="text-sm text-muted-foreground">Select a block to edit it</p>
                        </div>
                    </div>
                )}
            </div>

            {preview && <div className={cn('min-w-0', cols.preview)}>{preview}</div>}

            <BlockPicker open={pickerOpen} onOpenChange={setPickerOpen} registry={registry} onPick={add} />
        </div>
    );
}
