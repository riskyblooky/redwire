'use client';

/**
 * The Reporting tab's Report Builder: pick, create or import a layout, edit
 * its blocks (BlockListEditor), preview the selected block with this
 * engagement's data, save, save as template, delete. State lives in
 * useReportLayoutEditor so the generator beside it can read it.
 */
import { forwardRef, useMemo, useState, type ComponentProps, type ReactNode } from 'react';
import dynamic from 'next/dynamic';
import { useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { FilePlus2, Import, LayoutTemplate, MessageSquare, Plus, Save, Trash2, Upload } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import type { EditorChangeMeta } from '@/components/ui/tiptap-editor';
import type { Editor } from '@tiptap/core';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { EntityClassificationField } from '@/components/marking/entity-classification-field';
import { AnnotationSurface } from '@/components/discussions/annotation-surface';
import { ReportSectionThreads } from '@/components/engagements/report-section-threads';
import { useReportLayoutTemplates } from '@/lib/hooks/use-report-layout-templates';
import { useReportBlocks } from '@/lib/hooks/use-report-blocks';
import { useCustomFieldDefs } from '@/lib/hooks/use-custom-fields';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { useEngagementMarkingProfile, useMarkingProfiles } from '@/lib/hooks/use-marking-profiles';
import { useThreads, type Thread } from '@/lib/hooks/use-discussions';
import { useCollaboration } from '@/lib/hooks/use-collaboration';
import { useAuthStore } from '@/stores/auth-store';
import { submitOnEnter } from '@/lib/submit-on-enter';
import { activate } from '@/lib/a11y';
import { cn, pluralize } from '@/lib/utils';
import type { EditorFieldContext } from '@/lib/types';
import type { LocalSection, MarkingLevels } from '@/lib/report-sections';
import type { OptionsContext } from '@/lib/report-blocks';
import { BlockListEditor } from './block-list-editor';
import { BlockPreviewPanel, PreviewRail, previewRequestFor, readPreviewPref, writePreviewPref } from './block-preview-panel';
import { itemKindForBlock, type ReportItemKind } from './report-item-picker';
import { LayoutCoverFields, LayoutKindField } from './layout-kind-field';
import { matchesEngagementType, startingTemplateFor, templatesForEngagement } from '@/lib/starting-layouts';
import type { ReportLayoutEditorState } from './use-report-layout-editor';

const TiptapEditor = dynamic(() => import('@/components/ui/tiptap-editor'), { ssr: false });

type Confirm = (opts: { title: string; description: string; confirmLabel?: string; variant?: 'destructive' | 'warning' | 'default' }) => Promise<boolean | 'extra'>;

interface Props {
    engagementId: string;
    editor: ReportLayoutEditorState;
    /** report_generate on the engagement: edit layouts and preview blocks. */
    canEdit: boolean;
    confirm: Confirm;
    activeUsers: ComponentProps<typeof PresenceIndicator>['users'];
    /** The generator's theme and marking profile, so the preview matches. */
    themeId?: string | null;
    markingProfileId?: string | null;
    /** The report's item selection for the records a block lists. */
    renderItemPicker: (kind: ReportItemKind) => ReactNode;
}

export const ReportLayoutBuilder = forwardRef<HTMLDivElement, Props>(function ReportLayoutBuilder(
    { engagementId, editor, canEdit, confirm, activeUsers, themeId, markingProfileId, renderItemPicker }, ref,
) {
    const { data: registry = [], isError: registryFailed, error: registryError, refetch: refetchRegistry } = useReportBlocks();
    const { data: templates = [] } = useReportLayoutTemplates();
    const canManageTemplates = useGlobalPermission('manage_report_layout_templates');
    const { data: engagement } = useEngagement(engagementId);
    // Marking controls only when the engagement has a marking profile.
    const markingProfile = useEngagementMarkingProfile(engagementId);
    // What stored block marks are checked against: a mark kept from a profile
    // since removed (or a level it lacks) shows as not in use, with Clear.
    const { isSuccess: profilesLoaded } = useMarkingProfiles();
    const markingLevels: MarkingLevels = !engagement ? undefined
        : !engagement.marking_profile_id ? null
            : !profilesLoaded ? undefined
                : (markingProfile?.levels ?? null);
    const { data: customFieldDefs = [] } = useCustomFieldDefs('finding');
    const ctx: OptionsContext = useMemo(() => ({
        customFields: Object.fromEntries(customFieldDefs.filter(d => d.is_active && d.show_in_report).map(d => [d.field_key, d.label])),
    }), [customFieldDefs]);

    // ── Review threads on sections: one fetch + one socket for all of them ──
    const { user } = useAuthStore();
    const queryClient = useQueryClient();
    const searchParams = useSearchParams();
    const focusSectionId = searchParams?.get('sectionId') || null;
    const targetCommentId = searchParams?.get('commentId') || null;
    const targetThreadId = searchParams?.get('threadId') || null;
    const { data: sectionThreads = [] } = useThreads({ engagement_id: engagementId, resource_type: 'report_section' });
    const threadsBySection = useMemo(() => {
        const m = new Map<string, Thread[]>();
        for (const t of sectionThreads) {
            if (!t.resource_id) continue;
            m.set(t.resource_id, [...(m.get(t.resource_id) ?? []), t]);
        }
        return m;
    }, [sectionThreads]);
    useCollaboration({
        resourceType: 'engagement',
        resourceId: engagementId,
        onMessage: (data) => {
            if (data.type === 'discussion_updated') {
                queryClient.invalidateQueries({ queryKey: ['threads'] });
                queryClient.invalidateQueries({ queryKey: ['comments'] });
            }
        },
    });

    // ── Preview column (report_generate only): shown or minimised to a
    // rail, remembered per browser ──
    const [showPreview, setShowPreview] = useState(() => typeof window === 'undefined' || readPreviewPref(window.localStorage));
    const togglePreview = (on: boolean) => {
        setShowPreview(on);
        writePreviewPref(window.localStorage, on);
    };

    // ── Dialogs ──
    const [importOpen, setImportOpen] = useState(false);
    const [newOpen, setNewOpen] = useState(false);
    const [newName, setNewName] = useState('');
    const [tplOpen, setTplOpen] = useState(false);
    const [tplName, setTplName] = useState('');
    const [tplDescription, setTplDescription] = useState('');

    const { sections, selectedLayoutId, selectedBlockId } = editor;
    // Templates naming this engagement's type are offered first.
    const isSuggested = (t: { engagement_types?: string[] | null }) => matchesEngagementType(t, engagement?.engagement_type);
    // No layout yet: the starting layout for this engagement's type, preselected.
    const noLayouts = !editor.layoutsQuery.isLoading && !editor.layoutsQuery.isError && editor.layouts.length === 0
        && !selectedLayoutId;
    const suggestedStart = useMemo(() => startingTemplateFor(templates, engagement?.engagement_type), [templates, engagement?.engagement_type]);
    const [startPick, setStartPick] = useState<string | null>(null);
    const startTemplateId = startPick ?? suggestedStart?.id ?? '';
    const sortedTemplates = useMemo(() => templatesForEngagement(templates, engagement?.engagement_type),
        [templates, engagement?.engagement_type]);
    // A layout with no findings block counts the findings picked (key facts, risk overview).
    const countOnly = !sections.some(s => s.block_type === 'findings_summary' || s.block_type === 'finding_details');
    const selected = sections.find(s => s.localId === selectedBlockId) ?? null;
    const builderPending = editor.layoutsQuery.isLoading || (editor.layouts.length > 0 && !selectedLayoutId);

    // AI for a text section (Ask AI / Review, and Draft with AI). A saved
    // section is drafted by id; an unsaved one from its engagement.
    const fieldContext = (s: LocalSection): EditorFieldContext => ({
        resourceType: 'report section',
        fieldName: s.title || 'Section',
        entityContext: { Section: s.title, Engagement: engagement?.name },
        draft: s.id
            ? { resourceType: 'report_section', field: 'content', resourceId: s.id, sectionTitle: s.title }
            : { resourceType: 'report_section', field: 'content', engagementId, sectionTitle: s.title },
    });

    // Text body. Once saved it's an annotation editor (select text → review
    // comment; live co-editing, edits save themselves); before that a plain editor.
    const renderText = (s: LocalSection, setContent: (c: string, meta?: { silent?: boolean }) => void,
        onEditorReady: (ed: Editor) => void) => s.id && !editor.savedLinked(s) ? (
        <AnnotationSurface
            onEditorReady={onEditorReady}
            key={s.id}
            collaborative
            ref={(h) => {
                if (h) editor.surfaceRefs.current.set(s.id!, h);
                else editor.surfaceRefs.current.delete(s.id!);
            }}
            value={s.content}
            onChange={(val: string, m?: EditorChangeMeta) => setContent(val, { silent: !!m?.autosaved })}
            canEdit={canEdit}
            engagementId={engagementId}
            resourceType="report_section"
            resourceId={s.id}
            field="content"
            fieldContext={fieldContext(s)}
            minHeight="250px"
            placeholder="Write your section content here…"
            focusThreadId={focusSectionId === s.id ? targetThreadId : null}
        />
    ) : (
        <>
            <TiptapEditor value={s.content} onChange={val => setContent(val)} placeholder="Write your section content here…"
                minHeight="250px" disabled={!canEdit} engagementId={engagementId} fieldContext={fieldContext(s)}
                onEditorReady={onEditorReady} />
            <p className="text-[11px] text-muted-foreground">
                {s.id ? 'Detached from the library: save the layout to edit this block live with others and add review comments.'
                    : 'Save the layout to enable review comments on this block.'}
            </p>
        </>
    );

    const renderExtras = (s: LocalSection) => {
        const kind = itemKindForBlock(s.block_type, countOnly);
        return (
            <>
                {kind && renderItemPicker(kind)}
                {s.id && (
                    <ReportSectionThreads
                        engagementId={engagementId}
                        sectionId={s.id}
                        threads={threadsBySection.get(s.id) ?? []}
                        currentUserId={user?.id}
                        users={engagement?.assigned_users}
                        focus={focusSectionId === s.id}
                        targetCommentId={focusSectionId === s.id ? targetCommentId : null}
                        targetThreadId={focusSectionId === s.id ? targetThreadId : null}
                    />
                )}
            </>
        );
    };

    const rowBadges = (s: LocalSection) => {
        const open = s.id ? (threadsBySection.get(s.id) ?? []).filter(t => !t.is_resolved).length : 0;
        return open > 0 ? (
            <span className="flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300"
                title={`${open} open review ${pluralize(open, 'thread')}`}>
                <MessageSquare className="h-3 w-3" /> {open}
            </span>
        ) : null;
    };

    const previewAvailable = canEdit && !!selectedLayoutId;
    const previewOn = previewAvailable && showPreview;
    const preview = !previewAvailable ? undefined : previewOn ? (
        <BlockPreviewPanel
            request={previewRequestFor({
                engagementId, layoutId: selectedLayoutId, section: selected,
                saved: !!selected && editor.isSaved(selected), themeId, markingProfileId,
            })}
            block={registry.find(b => b.kind === selected?.block_type)}
            onClose={() => togglePreview(false)}
        />
    ) : <PreviewRail onShow={() => togglePreview(true)} />;

    return (
        <Card ref={ref} className="border-slate-800 bg-slate-900/40 backdrop-blur-md overflow-hidden relative scroll-mt-24">
            <div className="absolute top-0 right-0 w-64 h-64 bg-primary/5 rounded-full blur-3xl -mr-32 -mt-32" />
            <CardHeader>
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-3">
                        <div className="p-2 rounded-lg bg-primary/10 border border-primary/20">
                            <LayoutTemplate className="h-5 w-5 text-primary" />
                        </div>
                        <div>
                            <CardTitle className="text-xl font-bold text-white">Report Builder</CardTitle>
                            <CardDescription className="text-slate-400">
                                A layout is a list of blocks, printed in order. Drag to reorder; each block has its own options.
                            </CardDescription>
                        </div>
                    </div>
                    {activeUsers.length > 0 && <PresenceIndicator users={activeUsers} />}
                </div>
            </CardHeader>
            <CardContent className="space-y-4 relative">
                <div className="flex items-center gap-3 flex-wrap">
                    <div className="flex-1 min-w-[200px]">
                        {editor.layoutsQuery.isError ? (
                            <QueryError compact className="items-start py-0 text-left" title="Couldn't load the layouts"
                                error={editor.layoutsQuery.error} onRetry={() => { void editor.layoutsQuery.refetch(); }} />
                        ) : (
                            <Select value={selectedLayoutId || ''}
                                onValueChange={async (v) => {
                                    if (v === selectedLayoutId) return;
                                    if (editor.isDirty && !(await confirm({
                                        title: 'Discard layout changes?',
                                        description: 'Switching layouts discards your unsaved changes to this one.',
                                        confirmLabel: 'Switch layout',
                                    }))) return;
                                    editor.loadLayout(v);
                                }}>
                                <SelectTrigger aria-label="Report layout" className="bg-slate-950/50 border-slate-800 text-white h-10">
                                    <SelectValue placeholder={editor.layoutsQuery.isLoading ? 'Loading…' : 'Select a layout'} />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    {editor.layouts.map(l => (
                                        <SelectItem key={l.id} value={l.id} className="focus:bg-primary/20 focus:text-primary">{l.name}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        )}
                    </div>
                    <Button variant="outline" size="sm" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                        onClick={() => setNewOpen(true)} disabled={!canEdit}>
                        <Plus className="h-3.5 w-3.5" /> New Layout
                    </Button>
                    <Button variant="outline" size="sm" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                        onClick={() => setImportOpen(true)} disabled={!canEdit}>
                        <Import className="h-3.5 w-3.5" /> Import Template
                    </Button>
                </div>

                {builderPending && <ReportBuilderSkeleton />}
                {registryFailed && (
                    <QueryError compact className="items-start py-0 text-left" title="Couldn't load the block types"
                        error={registryError} onRetry={() => { void refetchRegistry(); }} />
                )}

                {noLayouts && canEdit && (
                    <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/30 p-4 space-y-3">
                        <div>
                            <p className="text-sm font-medium text-white">This engagement has no report layout yet</p>
                            <p className="text-xs text-slate-400 mt-0.5">
                                {suggestedStart
                                    ? <>Start from the layout for {engagement?.engagement_type} engagements, or pick another.</>
                                    : <>Start from a layout template, or create an empty layout.</>}
                            </p>
                        </div>
                        <div className="flex items-center gap-2 flex-wrap">
                            <Select value={startTemplateId} onValueChange={setStartPick}>
                                <SelectTrigger aria-label="Starting layout" className="bg-slate-950/50 border-slate-800 text-white h-9 min-w-[260px] flex-1">
                                    <SelectValue placeholder="Pick a template" />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    {sortedTemplates.map(t => (
                                        <SelectItem key={t.id} value={t.id} className="focus:bg-primary/20 focus:text-primary">
                                            {t.name}{isSuggested(t) ? ` · for ${engagement?.engagement_type}` : ''}{t.settings?.kind === 'letter' ? ' · letter' : ''}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                            <Button size="sm" className="bg-primary hover:bg-primary/90 text-white gap-1.5 h-9"
                                disabled={!startTemplateId} onClick={() => { void editor.importTemplate(startTemplateId); }}>
                                <FilePlus2 className="h-3.5 w-3.5" /> Create layout
                            </Button>
                        </div>
                    </div>
                )}

                {selectedLayoutId && (
                    <div className="flex items-end gap-3 flex-wrap">
                        <div className="space-y-1.5 flex-1 min-w-[200px]">
                            <Label htmlFor="layout-name" className="text-xs text-slate-400 uppercase tracking-wide">Layout Name</Label>
                            <Input id="layout-name" value={editor.layoutName} onChange={e => editor.setLayoutName(e.target.value)}
                                className="bg-slate-950/50 border-slate-800 text-white h-9" disabled={!canEdit} />
                        </div>
                        <LayoutKindField value={editor.layoutKind} onChange={editor.setLayoutKind} disabled={!canEdit} />
                        {editor.layoutKind === 'report' && (
                            <LayoutCoverFields title={editor.coverTitle} subtitle={editor.coverSubtitle}
                                onChange={editor.setCover} disabled={!canEdit} />
                        )}
                    </div>
                )}

                {selectedLayoutId && (
                    <BlockListEditor
                        sections={sections}
                        onChange={editor.setSections}
                        registry={registry}
                        selectedId={selectedBlockId}
                        onSelect={editor.setSelectedBlockId}
                        canEdit={canEdit}
                        errors={editor.errors}
                        ctx={ctx}
                        confirmRemove={s => confirm({
                            title: 'Remove block',
                            description: `Remove “${s.title || 'Untitled'}” from this layout?${s.id ? ' Its review threads go with it when you save.' : ''}`,
                            confirmLabel: 'Remove',
                            variant: 'destructive',
                        }).then(r => r === true)}
                        renderMarking={markingProfile ? (s, set) => (
                            <EntityClassificationField engagementId={engagementId} level={s.classification_level || null}
                                suffix={s.classification_suffix || null} inheritLabel="Inherit (engagement default)"
                                label="Classification Marking" onChange={set} />
                        ) : undefined}
                        markingLevels={markingLevels}
                        markingOwner="engagement"
                        renderText={renderText}
                        mentions={{ engagementId, layoutId: editor.selectedLayoutId }}
                        renderExtras={renderExtras}
                        rowBadges={rowBadges}
                        preview={preview}
                        previewCollapsed={previewAvailable && !previewOn}
                        expandedTitle={`Report Builder · ${editor.layoutName || 'Untitled layout'}`}
                        expandedActions={(
                            <Button type="button" size="sm" onClick={() => { void editor.save(); }}
                                disabled={!editor.isDirty || !canEdit || editor.saving}
                                className="h-8 gap-1.5 bg-primary text-primary-foreground hover:bg-primary/90">
                                {editor.saving ? <Spinner /> : <Save className="h-3.5 w-3.5" />}
                                {editor.isDirty ? 'Save Layout' : 'Saved'}
                            </Button>
                        )}
                    />
                )}

                {selectedLayoutId && (
                    <div className="flex items-center justify-between pt-4 border-t border-slate-800/50">
                        <div className="flex items-center gap-2">
                            {canManageTemplates && (
                                <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                                    onClick={() => { setTplName(editor.layoutName); setTplDescription(''); setTplOpen(true); }}
                                    disabled={sections.length === 0}>
                                    <Upload className="h-3.5 w-3.5" /> Save as Template
                                </Button>
                            )}
                            <Button size="sm" variant="ghost" className="text-red-400 hover:text-red-300 hover:bg-red-500/10 gap-1.5"
                                onClick={editor.deleteLayout} disabled={!canEdit}>
                                <Trash2 className="h-3.5 w-3.5" /> Delete Layout
                            </Button>
                        </div>
                        <Button onClick={() => { void editor.save(); }} disabled={!editor.isDirty || !canEdit || editor.saving}
                            className={cn('bg-primary hover:bg-primary/90 text-white gap-1.5 h-9 px-4 rounded-lg transition-all shadow-lg shadow-primary/20',
                                !editor.isDirty && 'opacity-50')}>
                            {editor.saving ? <Spinner /> : <Save className="h-4 w-4" />}
                            Save Layout
                        </Button>
                    </div>
                )}
            </CardContent>

            {/* ─── Import Template ─── */}
            <Dialog open={importOpen} onOpenChange={setImportOpen}>
                <DialogContent className="max-w-lg">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2"><Import className="h-5 w-5 text-primary" /> Import from Template</DialogTitle>
                        <DialogDescription className="text-slate-400">Pick a layout template to copy into this engagement as a new layout.</DialogDescription>
                    </DialogHeader>
                    <div className="space-y-2 max-h-[300px] overflow-y-auto py-2">
                        {templates.length === 0 ? (
                            <p className="text-sm text-slate-500 text-center py-8">No templates available. Create one on the Templates page.</p>
                        ) : sortedTemplates.map(t => {
                            const suggested = isSuggested(t);
                            return (
                                <div key={t.id}
                                    className="flex items-center justify-between gap-2 p-3 rounded-lg border border-slate-800 bg-slate-900/40 hover:bg-slate-800/50 cursor-pointer transition-colors"
                                    {...activate(async () => { if (await editor.importTemplate(t.id)) setImportOpen(false); })}>
                                    <div className="min-w-0">
                                        <p className="text-sm font-medium text-white flex items-center gap-2">
                                            {t.name}
                                            {t.is_system && <Badge variant="outline" className="text-[10px]">System</Badge>}
                                            {suggested && <Badge variant="outline" className="text-[10px] border-primary/40 text-primary">For {engagement!.engagement_type}</Badge>}
                                        </p>
                                        {t.description && <p className="text-xs text-slate-400 mt-0.5">{t.description}</p>}
                                    </div>
                                    <Badge variant="secondary" className="text-xs shrink-0">{t.sections.length} {pluralize(t.sections.length, 'block')}</Badge>
                                </div>
                            );
                        })}
                    </div>
                    <DialogFooter><Button variant="ghost" onClick={() => setImportOpen(false)}>Cancel</Button></DialogFooter>
                </DialogContent>
            </Dialog>

            {/* ─── Save as Template ─── */}
            <Dialog open={tplOpen} onOpenChange={setTplOpen}>
                <DialogContent onKeyDown={submitOnEnter(async () => { if (await editor.saveAsTemplate(tplName, tplDescription)) setTplOpen(false); },
                    !tplName.trim() || editor.savingTemplate)} className="max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2"><Upload className="h-5 w-5 text-primary" /> Save as Template</DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Saves the layout&apos;s blocks, with their options, markings and page breaks, as a reusable template.
                            {editor.isDirty && ' Your unsaved changes are saved first.'}
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4 py-2">
                        <div className="space-y-1.5">
                            <Label htmlFor="tpl-name" className="text-slate-300">Template Name *</Label>
                            <Input id="tpl-name" value={tplName} onChange={e => setTplName(e.target.value)} maxLength={255}
                                placeholder="e.g. Standard Pentest Report" className="bg-slate-950/50 border-slate-800 text-white" />
                        </div>
                        <div className="space-y-1.5">
                            <Label htmlFor="tpl-desc" className="text-slate-300">Description</Label>
                            <Input id="tpl-desc" value={tplDescription} onChange={e => setTplDescription(e.target.value)}
                                placeholder="A brief description of this template" className="bg-slate-950/50 border-slate-800 text-white" />
                        </div>
                    </div>
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setTplOpen(false)}>Cancel</Button>
                        <Button type="submit" disabled={!tplName.trim() || editor.savingTemplate} className="bg-primary hover:bg-primary/90"
                            onClick={async () => { if (await editor.saveAsTemplate(tplName, tplDescription)) setTplOpen(false); }}>
                            {editor.savingTemplate ? <Spinner className="mr-2" /> : <Save className="h-4 w-4 mr-2" />}
                            Save Template
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* ─── New Layout ─── */}
            <Dialog open={newOpen} onOpenChange={setNewOpen}>
                <DialogContent className="max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-white">Create New Layout</DialogTitle>
                        <DialogDescription className="text-slate-400">Give your new report layout a name to get started.</DialogDescription>
                    </DialogHeader>
                    <div className="py-2 space-y-1.5">
                        <Label htmlFor="new-layout-name" className="text-slate-300">Layout Name</Label>
                        <Input id="new-layout-name" value={newName} onChange={e => setNewName(e.target.value)} placeholder="e.g. Final Report"
                            className="bg-slate-950/50 border-slate-800 text-white" autoFocus
                            onKeyDown={async e => {
                                if (e.key === 'Enter' && newName.trim() && await editor.createNew(newName.trim())) { setNewOpen(false); setNewName(''); }
                            }} />
                    </div>
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setNewOpen(false)}>Cancel</Button>
                        <Button type="submit" disabled={!newName.trim() || editor.creating} className="bg-primary hover:bg-primary/90"
                            onClick={async () => { if (await editor.createNew(newName.trim())) { setNewOpen(false); setNewName(''); } }}>
                            {editor.creating ? <Spinner className="mr-2" /> : <Plus className="h-4 w-4 mr-2" />}
                            Create
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </Card>
    );
});

/** The builder while its layouts load: name field, block list, editor pane
 *  and action bar, at their loaded sizes. */
function ReportBuilderSkeleton() {
    return (
        <div role="status" aria-busy="true" className="space-y-4">
            <span className="sr-only">Loading report layouts</span>
            <div className="space-y-1.5">
                <Skeleton className="h-4 w-24 border-transparent" />
                <Skeleton className="h-9" />
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                <div className="lg:col-span-5 space-y-3">
                    <div className="flex items-center justify-between">
                        <Skeleton className="h-5 w-20 border-transparent" />
                        <Skeleton className="h-8 w-40" />
                    </div>
                    <div className="space-y-1.5">
                        {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-[58px]" />)}
                    </div>
                </div>
                <Skeleton className="lg:col-span-7 min-h-[300px] border-dashed bg-transparent" />
            </div>
            <div className="flex items-center justify-between pt-4 border-t border-slate-800/50">
                <Skeleton className="h-8 w-64" />
                <Skeleton className="h-9 w-32" />
            </div>
        </div>
    );
}
