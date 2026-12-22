'use client';

/**
 * The block list editor's expanded view ("Expand all"): every block's editor
 * stacked in document order, full screen, each in a card with a header
 * (kind, title, badges, duplicate / remove, drag handle) and a collapsible
 * body holding the same BlockFields as the single-block pane. An insert line
 * with a + sits between cards. The preview, when the caller has one, follows
 * the card last clicked or focused (the selected block).
 *
 * Drawn in a portal on <body> at z-50, like the attack graph's fullscreen:
 * dialogs opened from it (block picker, confirms) portal later and stack
 * above. Esc closes it (unless a text field or a menu has the key).
 */
import { Fragment, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { DndContext, closestCenter, type DragEndEvent, type SensorDescriptor, type SensorOptions } from '@dnd-kit/core';
import { SortableContext, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import {
    AlertCircle, ChevronDown, Copy, GripVertical, LayoutTemplate, Library, Minimize2, Plus, SeparatorHorizontal, Settings2, Trash2,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { cn } from '@/lib/utils';
import { useEscToExit } from '@/lib/hooks/use-esc-to-exit';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import type { BlockMarkState, LocalSection } from '@/lib/report-sections';
import { BlockFormatBadges } from './block-format-badges';
import { MarkBadge, type MarkingOwner } from './block-fields';
import { InsertZone } from './block-insert-zone';

function ExpandedBlockCard({
    section, block, selected, collapsed, error, canEdit, markState, markingOwner, badges,
    onSelect, onToggle, onDuplicate, onRemove, settings, children,
}: {
    section: LocalSection;
    block?: ReportBlockKind;
    selected: boolean;
    collapsed: boolean;
    error?: string;
    canEdit: boolean;
    markState: BlockMarkState;
    markingOwner?: MarkingOwner;
    badges?: ReactNode;
    onSelect: () => void;
    onToggle: () => void;
    onDuplicate: () => void;
    onRemove: () => void;
    /** The block's settings (new page, marking, options), behind the cog. */
    settings: ReactNode;
    children: ReactNode;
}) {
    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: section.localId });
    const style = { transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.5 : 1 };
    const bodyId = `expanded-block-body-${section.localId}`;
    return (
        <div ref={setNodeRef} style={style} data-expanded-block={section.localId} data-block-card={section.block_type}
            onFocusCapture={selected ? undefined : onSelect} onMouseDown={selected ? undefined : onSelect}
            className={cn('scroll-mt-20 rounded-lg border bg-card/60 transition-colors',
                selected ? 'border-primary/50 ring-1 ring-primary/30' : 'border-border',
                error && 'border-destructive/60')}>
            <div className={cn('flex items-center gap-2 p-2.5', !collapsed && 'border-b border-border')}>
                <button type="button" aria-label="Drag to reorder" {...attributes} {...listeners} disabled={!canEdit}
                    className="p-1 rounded text-muted-foreground hover:text-foreground hover:bg-accent cursor-grab active:cursor-grabbing touch-none disabled:cursor-default disabled:opacity-40">
                    <GripVertical className="h-4 w-4" />
                </button>
                <button type="button" aria-expanded={!collapsed} aria-controls={bodyId} onClick={onToggle}
                    aria-label={collapsed ? 'Expand block' : 'Collapse block'} title={collapsed ? 'Expand block' : 'Collapse block'}
                    className="p-1 rounded text-muted-foreground hover:text-foreground hover:bg-accent">
                    <ChevronDown className={cn('h-4 w-4 transition-transform', collapsed && '-rotate-90')} />
                </button>
                <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wide text-primary">{block?.label ?? section.block_type}</span>
                <p className={cn('min-w-0 flex-1 truncate text-sm font-medium cursor-pointer', section.title ? 'text-foreground' : 'text-muted-foreground italic')}
                    onClick={onToggle}>
                    {section.title || 'Untitled'}
                </p>
                {block && <BlockFormatBadges block={block} compact className="max-w-[12rem]" />}
                {error && <AlertCircle className="h-3.5 w-3.5 shrink-0 text-destructive" aria-label="Has an error" />}
                {badges}
                <MarkBadge state={markState} owner={markingOwner} />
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
                <Popover>
                    <PopoverTrigger asChild>
                        <Button type="button" variant="ghost" size="icon" aria-label="Block settings"
                            title="Settings: new page, marking and options"
                            className="h-7 w-7 shrink-0 text-muted-foreground hover:text-foreground data-[state=open]:bg-accent data-[state=open]:text-foreground">
                            <Settings2 className="h-3.5 w-3.5" />
                        </Button>
                    </PopoverTrigger>
                    <PopoverContent align="end" collisionPadding={12} data-testid="block-settings"
                        onOpenAutoFocus={e => e.preventDefault()}
                        className="w-[30rem] max-w-[calc(100vw-2rem)] max-h-[min(80vh,var(--radix-popover-content-available-height))] overflow-y-auto p-4">
                        <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                            {block?.label ?? section.block_type} settings
                        </p>
                        {settings}
                    </PopoverContent>
                </Popover>
                {canEdit && (
                    <>
                        <Button type="button" variant="ghost" size="icon" aria-label="Duplicate block" title="Duplicate"
                            className="h-7 w-7 shrink-0 text-muted-foreground hover:text-foreground" onClick={onDuplicate}>
                            <Copy className="h-3.5 w-3.5" />
                        </Button>
                        <Button type="button" variant="ghost" size="icon" aria-label="Remove block" title="Remove"
                            className="h-7 w-7 shrink-0 text-muted-foreground hover:text-destructive" onClick={onRemove}>
                            <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                    </>
                )}
            </div>
            {/* Collapsed: the body unmounts (a text block leaves its live room). */}
            {!collapsed && <div id={bodyId} className="p-4">{children}</div>}
        </div>
    );
}

/** The left pane's id for a block (the cards use the plain localId; one
 *  id can't be sortable twice). */
const NAV = 'nav:';
const fromNav = (id: string | number) => String(id).startsWith(NAV) ? String(id).slice(NAV.length) : String(id);

function NavRow({ section, block, selected, error, canEdit, onJump }: {
    section: LocalSection;
    block?: ReportBlockKind;
    selected: boolean;
    error?: string;
    canEdit: boolean;
    onJump: () => void;
}) {
    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: NAV + section.localId });
    const style = { transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.5 : 1 };
    return (
        <div ref={setNodeRef} style={style} data-nav-block={section.localId}
            className={cn('group flex items-center gap-1 rounded-md border px-1 py-1 transition-colors',
                selected ? 'border-primary/50 bg-primary/10' : 'border-transparent hover:bg-accent/50',
                error && 'border-destructive/60')}>
            <button type="button" aria-label="Drag to reorder" {...attributes} {...listeners} disabled={!canEdit}
                className="shrink-0 rounded p-0.5 text-muted-foreground hover:text-foreground hover:bg-accent cursor-grab active:cursor-grabbing touch-none disabled:cursor-default disabled:opacity-40">
                <GripVertical className="h-3.5 w-3.5" />
            </button>
            <button type="button" onClick={onJump} aria-current={selected ? 'true' : undefined}
                title={`Go to ${section.title || 'Untitled'}`}
                className="min-w-0 flex-1 rounded px-1 text-left focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring">
                <span className="block truncate text-[9px] font-semibold uppercase tracking-wide text-primary">{block?.label ?? section.block_type}</span>
                <span className={cn('block truncate text-xs', section.title ? 'text-foreground' : 'text-muted-foreground italic')}>
                    {section.title || 'Untitled'}
                </span>
            </button>
            {error && <AlertCircle className="h-3.5 w-3.5 shrink-0 text-destructive" aria-label="Has an error" />}
        </div>
    );
}

/** The expanded view's left pane: every block, for jumping to its card,
 *  reordering (drag) and adding at a place (the + lines). */
function ExpandedBlockNav({ sections, byKind, selectedId, errors, canEdit, canAdd, sensors, onDragEnd, onInsertAt, onJump }: {
    sections: LocalSection[];
    byKind: Map<string, ReportBlockKind>;
    selectedId: string | null;
    errors: Record<string, string>;
    canEdit: boolean;
    canAdd: boolean;
    sensors: SensorDescriptor<SensorOptions>[];
    onDragEnd: (e: DragEndEvent) => void;
    onInsertAt: (at: number | null) => void;
    onJump: (localId: string) => void;
}) {
    const onNavDragEnd = (e: DragEndEvent) => onDragEnd({
        ...e,
        active: { ...e.active, id: fromNav(e.active.id) },
        over: e.over ? { ...e.over, id: fromNav(e.over.id) } : null,
    });
    return (
        <nav aria-label="Blocks" data-testid="expanded-block-nav"
            className="hidden lg:block sticky top-20 max-h-[calc(100vh-6rem)] overflow-y-auto rounded-lg border border-border bg-card/40 p-2">
            <div className="mb-1 flex items-center justify-between px-1">
                <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Blocks</span>
                <Button type="button" size="icon" variant="ghost" className="h-6 w-6 text-muted-foreground hover:text-foreground"
                    aria-label="Add block" title="Add block" disabled={!canAdd} onClick={() => onInsertAt(null)}>
                    <Plus className="h-3.5 w-3.5" />
                </Button>
            </div>
            <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onNavDragEnd}>
                <SortableContext items={sections.map(s => NAV + s.localId)} strategy={verticalListSortingStrategy}>
                    {sections.map((s, i) => (
                        <Fragment key={s.localId}>
                            <InsertZone at={i} count={sections.length} onInsert={onInsertAt} canEdit={canAdd} />
                            <NavRow section={s} block={byKind.get(s.block_type)} selected={s.localId === selectedId}
                                error={errors[s.localId]} canEdit={canEdit} onJump={() => onJump(s.localId)} />
                        </Fragment>
                    ))}
                    <InsertZone at={sections.length} count={sections.length} onInsert={onInsertAt} canEdit={canAdd} />
                </SortableContext>
            </DndContext>
        </nav>
    );
}

// ── The divider between the cards and the preview ──

/** The preview's share of the width the cards and the preview split. */
export const SPLIT_DEFAULT = 0.5;
export const SPLIT_MIN = 0.2;
export const SPLIT_MAX = 0.75;
export const SPLIT_PREF = 'redwire_block_preview_split';

export function clampSplit(v: number): number {
    return Number.isFinite(v) ? Math.min(SPLIT_MAX, Math.max(SPLIT_MIN, v)) : SPLIT_DEFAULT;
}

export function readSplitPref(storage: Pick<Storage, 'getItem'> | null | undefined): number {
    try {
        const raw = storage?.getItem(SPLIT_PREF);
        return raw == null ? SPLIT_DEFAULT : clampSplit(Number(raw));
    } catch {
        return SPLIT_DEFAULT;
    }
}

/** The preview's share when the divider is at `x`: measured between the
 *  cards' left edge and the preview's right edge. */
export function splitAt(x: number, left: number, right: number): number {
    return right > left ? clampSplit((right - x) / (right - left)) : SPLIT_DEFAULT;
}

function SplitHandle({ value, onChange, measure }: {
    value: number;
    onChange: (v: number, save: boolean) => void;
    /** [cards' left edge, preview's right edge] now. */
    measure: () => [number, number] | null;
}) {
    const [dragging, setDragging] = useState(false);
    const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture?.(e.pointerId);
        setDragging(true);
        e.preventDefault();
    };
    const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
        const edges = dragging ? measure() : null;
        if (edges) onChange(splitAt(e.clientX, edges[0], edges[1]), false);
    };
    const end = (e: ReactPointerEvent<HTMLDivElement>) => {
        if (!dragging) return;
        e.currentTarget.releasePointerCapture?.(e.pointerId);
        setDragging(false);
        onChange(value, true);
    };
    const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
        const step = e.shiftKey ? 0.1 : 0.02;
        // The divider moves the way the arrow points: left widens the preview.
        if (e.key === 'ArrowLeft') onChange(clampSplit(value + step), true);
        else if (e.key === 'ArrowRight') onChange(clampSplit(value - step), true);
        else if (e.key === 'Home') onChange(SPLIT_DEFAULT, true);
        else return;
        e.preventDefault();
    };
    return (
        <div role="separator" aria-orientation="vertical" aria-label="Resize the preview"
            aria-valuemin={Math.round(SPLIT_MIN * 100)} aria-valuemax={Math.round(SPLIT_MAX * 100)}
            aria-valuenow={Math.round(value * 100)} aria-valuetext={`Preview ${Math.round(value * 100)}% of the width`}
            tabIndex={0} title="Drag to resize · double-click to reset" data-testid="preview-split"
            onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={end} onPointerCancel={end}
            onDoubleClick={() => onChange(SPLIT_DEFAULT, true)} onKeyDown={onKeyDown}
            className="group hidden lg:flex sticky top-20 h-[calc(100vh-6rem)] cursor-col-resize touch-none justify-center rounded focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring">
            <div className={cn('h-full w-px transition-colors group-hover:w-0.5 group-hover:bg-primary/60',
                dragging ? 'w-0.5 bg-primary' : 'bg-border')} />
        </div>
    );
}

export interface ExpandedBlockViewProps {
    sections: LocalSection[];
    byKind: Map<string, ReportBlockKind>;
    selectedId: string | null;
    onSelect: (localId: string) => void;
    canEdit: boolean;
    canAdd: boolean;
    errors: Record<string, string>;
    markStateOf: (s: LocalSection) => BlockMarkState;
    markingOwner?: MarkingOwner;
    rowBadges?: (s: LocalSection) => ReactNode;
    collapsed: Set<string>;
    onCollapsedChange: (next: Set<string>) => void;
    sensors: SensorDescriptor<SensorOptions>[];
    onDragEnd: (e: DragEndEvent) => void;
    onInsertAt: (at: number | null) => void;
    onDuplicate: (localId: string) => void;
    onRemove: (s: LocalSection) => void;
    /** The card body ('content') and the cog's panel ('settings'). */
    renderFields: (s: LocalSection, part: 'content' | 'settings') => ReactNode;
    onClose: () => void;
    title?: string;
    /** Right of the header (Save). */
    actions?: ReactNode;
    preview?: ReactNode;
    previewCollapsed?: boolean;
}

export function ExpandedBlockView({
    sections, byKind, selectedId, onSelect, canEdit, canAdd, errors, markStateOf, markingOwner, rowBadges,
    collapsed, onCollapsedChange, sensors, onDragEnd, onInsertAt, onDuplicate, onRemove, renderFields,
    onClose, title, actions, preview, previewCollapsed,
}: ExpandedBlockViewProps) {
    useEscToExit(true, onClose);
    const scrollRef = useRef<HTMLDivElement>(null);
    const closeRef = useRef<HTMLButtonElement>(null);
    // Opening: focus moves in, and the selected block (a ?sectionId= deep
    // link selects it) is scrolled to.
    const initialSelected = useRef(selectedId);
    useEffect(() => {
        closeRef.current?.focus({ preventScroll: true });
        const id = initialSelected.current;
        if (!id) return;
        const raf = requestAnimationFrame(() => {
            scrollRef.current?.querySelector(`[data-expanded-block="${window.CSS.escape(id)}"]`)?.scrollIntoView({ block: 'start' });
        });
        return () => cancelAnimationFrame(raf);
    }, []);

    const allCollapsed = sections.length > 0 && sections.every(s => collapsed.has(s.localId));
    const toggle = (localId: string) => {
        const next = new Set(collapsed);
        if (next.has(localId)) next.delete(localId); else next.add(localId);
        onCollapsedChange(next);
    };
    // The block list (left), the cards, the divider and the preview (when
    // there is one); the divider sets the cards / preview split.
    const [split, setSplit] = useState(SPLIT_DEFAULT);
    useEffect(() => { setSplit(readSplitPref(typeof window === 'undefined' ? null : window.localStorage)); }, []);
    const changeSplit = (v: number, save: boolean) => {
        setSplit(v);
        if (save) try { window.localStorage.setItem(SPLIT_PREF, String(v)); } catch { /* private mode */ }
    };
    const cardsRef = useRef<HTMLDivElement>(null);
    const previewRef = useRef<HTMLDivElement>(null);
    const measure = (): [number, number] | null => {
        const a = cardsRef.current?.getBoundingClientRect(), b = previewRef.current?.getBoundingClientRect();
        return a && b ? [a.left, b.right] : null;
    };
    const split2 = !!preview && !previewCollapsed;
    const gridCols = !preview ? 'lg:grid-cols-[14rem_minmax(0,1fr)]'
        : previewCollapsed ? 'lg:grid-cols-[14rem_minmax(0,1fr)_2.5rem]'
        : 'lg:grid-cols-[14rem_minmax(0,var(--rw-cards))_0.75rem_minmax(0,var(--rw-preview))] lg:gap-x-2';
    const gridStyle = split2
        ? { '--rw-cards': `${Math.round((1 - split) * 1000)}fr`, '--rw-preview': `${Math.round(split * 1000)}fr` } as CSSProperties
        : undefined;
    // The left pane: open the card, select it, bring it into view.
    const jumpTo = (localId: string) => {
        if (collapsed.has(localId)) {
            const next = new Set(collapsed);
            next.delete(localId);
            onCollapsedChange(next);
        }
        onSelect(localId);
        requestAnimationFrame(() => {
            scrollRef.current?.querySelector(`[data-expanded-block="${window.CSS.escape(localId)}"]`)
                ?.scrollIntoView({ block: 'start', behavior: 'smooth' });
        });
    };

    const view = (
        <div ref={scrollRef} role="dialog" aria-modal="true" aria-label={title ?? 'All blocks'} data-testid="block-expanded-view"
            className="fixed inset-0 z-50 overflow-y-auto bg-background">
            <div className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-border bg-background/95 px-4 py-3 backdrop-blur">
                <div className="flex min-w-0 items-center gap-3">
                    <LayoutTemplate className="h-5 w-5 shrink-0 text-primary" />
                    <div className="min-w-0">
                        <h2 className="truncate text-base font-semibold text-foreground">{title ?? 'All blocks'}</h2>
                        <p className="text-xs text-muted-foreground">{sections.length} {sections.length === 1 ? 'block' : 'blocks'}, in print order · Esc to close</p>
                    </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                    <Button type="button" size="sm" variant="ghost" className="h-8 gap-1.5 text-muted-foreground hover:text-foreground"
                        disabled={sections.length === 0}
                        onClick={() => onCollapsedChange(allCollapsed ? new Set() : new Set(sections.map(s => s.localId)))}>
                        <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', allCollapsed && '-rotate-90')} />
                        {allCollapsed ? 'Expand blocks' : 'Collapse blocks'}
                    </Button>
                    <Button type="button" size="sm" variant="outline" className="h-8 gap-1.5 border-border" disabled={!canAdd}
                        onClick={() => onInsertAt(null)}>
                        <Plus className="h-3.5 w-3.5" /> Add block
                    </Button>
                    {actions}
                    <Button ref={closeRef} type="button" size="sm" variant="outline" className="h-8 gap-1.5 border-border" onClick={onClose}
                        title="Back to the block list (Esc)">
                        <Minimize2 className="h-3.5 w-3.5" /> Close
                    </Button>
                </div>
            </div>

            <div className={cn('grid w-full grid-cols-1 gap-4 px-4 py-4', gridCols)} style={gridStyle}>
                <ExpandedBlockNav sections={sections} byKind={byKind} selectedId={selectedId} errors={errors}
                    canEdit={canEdit} canAdd={canAdd} sensors={sensors} onDragEnd={onDragEnd} onInsertAt={onInsertAt}
                    onJump={jumpTo} />
                <div ref={cardsRef} className="min-w-0">
                    {sections.length === 0 ? (
                        <div className="rounded-lg border border-dashed border-border py-16 text-center">
                            <LayoutTemplate className="mx-auto mb-3 h-10 w-10 text-muted-foreground/50" />
                            <p className="text-sm text-muted-foreground">No blocks yet</p>
                            <p className="mt-1 text-xs text-muted-foreground">Use &ldquo;Add block&rdquo; to build the report.</p>
                        </div>
                    ) : (
                        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
                            <SortableContext items={sections.map(s => s.localId)} strategy={verticalListSortingStrategy}>
                                <div>
                                    {sections.map((s, i) => (
                                        <Fragment key={s.localId}>
                                            <InsertZone at={i} count={sections.length} onInsert={onInsertAt} canEdit={canAdd} roomy />
                                            <ExpandedBlockCard section={s} block={byKind.get(s.block_type)}
                                                selected={s.localId === selectedId} collapsed={collapsed.has(s.localId)}
                                                error={errors[s.localId]} canEdit={canEdit}
                                                markState={markStateOf(s)} markingOwner={markingOwner} badges={rowBadges?.(s)}
                                                onSelect={() => onSelect(s.localId)} onToggle={() => toggle(s.localId)}
                                                onDuplicate={() => onDuplicate(s.localId)} onRemove={() => onRemove(s)}
                                                settings={renderFields(s, 'settings')}>
                                                {renderFields(s, 'content')}
                                            </ExpandedBlockCard>
                                        </Fragment>
                                    ))}
                                    <InsertZone at={sections.length} count={sections.length} onInsert={onInsertAt} canEdit={canAdd} roomy />
                                </div>
                            </SortableContext>
                        </DndContext>
                    )}
                </div>
                {split2 && <SplitHandle value={split} onChange={changeSplit} measure={measure} />}
                {preview && <div ref={previewRef} className="min-w-0">{preview}</div>}
            </div>
        </div>
    );
    // A static render (tests) has no document: the view inline.
    return typeof document === 'undefined' ? view : createPortal(view, document.body);
}
