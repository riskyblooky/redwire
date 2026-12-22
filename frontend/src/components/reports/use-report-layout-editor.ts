'use client';

/**
 * The Reporting tab's open layout: which layout, its name and blocks as
 * edited, whether that differs from the saved copy, and the actions (load,
 * save, delete, new, import, save as template). The generator reads it too
 * (a report is built from the *saved* layout, so Generate saves first).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { isAxiosError } from 'axios';
import { toast } from 'sonner';
import {
    useCreateReportLayout, useDeleteReportLayout, useImportLayoutFromTemplate, useReportLayouts, useUpdateReportLayout,
} from '@/lib/hooks/use-report-layouts';
import { useSaveLayoutAsTemplate, useUpdateReportLayoutTemplate } from '@/lib/hooks/use-report-layout-templates';
import { useInvalidateBlockPreviews } from '@/lib/hooks/use-report-blocks';
import { getErrorMessage } from '@/components/ui/confirm-dialog';
import type { LayoutSettings, ReportLayout } from '@/lib/types';
import {
    adoptSavedSectionIds, sectionFromServer, sectionSnapshot, toSectionPayload, type LocalSection,
} from '@/lib/report-sections';
import { sectionErrorsFrom } from '@/lib/report-blocks';
import type { AnnotationSurfaceHandle } from '@/components/discussions/annotation-surface';
import type { SectionsUpdater } from './block-list-editor';

type Confirm = (opts: { title: string; description: string; confirmLabel?: string; variant?: 'destructive' | 'warning' | 'default' }) => Promise<boolean | 'extra'>;

function snapshotsOf(sections: LocalSection[]): Map<string, string> {
    return new Map(sections.filter(s => s.id).map(s => [s.id!, sectionSnapshot(s)]));
}

export function useReportLayoutEditor(engagementId: string, { confirm, focusSectionId, onImported }: {
    confirm: Confirm;
    focusSectionId?: string | null;
    /** A layout was made from a template (the generator picks the template's theme). */
    onImported?: (layout: ReportLayout) => void;
}) {
    const layoutsQuery = useReportLayouts(engagementId);
    const layouts = useMemo(() => layoutsQuery.data ?? [], [layoutsQuery.data]);
    const createLayout = useCreateReportLayout();
    const updateLayout = useUpdateReportLayout();
    const deleteLayoutM = useDeleteReportLayout();
    const importFromTemplate = useImportLayoutFromTemplate();
    const fromLayout = useSaveLayoutAsTemplate();
    const updateTemplate = useUpdateReportLayoutTemplate();
    const invalidatePreviews = useInvalidateBlockPreviews();

    const [selectedLayoutId, setSelectedLayoutId] = useState<string | null>(null);
    const [layoutName, setLayoutNameState] = useState('');
    // Layout-wide settings (kind: report or letter, ...), saved with the layout.
    const [layoutSettings, setLayoutSettingsState] = useState<LayoutSettings | null>(null);
    // updated_at of the layout as loaded: sent with Save so a stale copy
    // can't overwrite co-editors (the backend answers 409).
    const [layoutVersion, setLayoutVersion] = useState<string | null>(null);
    const [sections, setSectionsState] = useState<LocalSection[]>([]);
    const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null);
    const [isDirty, setIsDirty] = useState(false);
    // The last save's 422 messages, by localId.
    const [errors, setErrors] = useState<Record<string, string>>({});
    // Saved sections as last loaded / saved, by server id (for the preview).
    const [saved, setSaved] = useState<Map<string, string>>(new Map());
    // Annotation editors by section id, so a save can refresh drifted anchors.
    const surfaceRefs = useRef(new Map<string, AnnotationSurfaceHandle>());

    const applyLayout = useCallback((layout: ReportLayout, keepSelection?: string | null) => {
        const next = [...layout.sections].sort((a, b) => a.sort_order - b.sort_order).map(sectionFromServer);
        setSelectedLayoutId(layout.id);
        setLayoutVersion(layout.updated_at);
        setLayoutNameState(layout.name);
        setLayoutSettingsState(layout.settings ?? null);
        setSectionsState(next);
        setSaved(snapshotsOf(next));
        const keep = keepSelection ? next.find(s => s.id === keepSelection) : undefined;
        setSelectedBlockId(keep?.localId ?? null);
        setErrors({});
        setIsDirty(false);
    }, []);

    const clear = useCallback(() => {
        setSelectedLayoutId(null);
        setLayoutVersion(null);
        setLayoutNameState('');
        setLayoutSettingsState(null);
        setSectionsState([]);
        setSaved(new Map());
        setSelectedBlockId(null);
        setErrors({});
        setIsDirty(false);
    }, []);

    const loadLayout = useCallback((layoutId: string | null) => {
        if (!layoutId) return clear();
        const layout = layouts.find(l => l.id === layoutId);
        if (layout) applyLayout(layout);
    }, [layouts, applyLayout, clear]);

    const selectedServerId = sections.find(s => s.localId === selectedBlockId)?.id ?? null;

    // Someone else saved the open layout: pick up their version when we have
    // nothing unsaved (with unsaved edits, Save reports the conflict).
    useEffect(() => {
        if (!selectedLayoutId || isDirty || !layoutVersion) return;
        const latest = layouts.find(l => l.id === selectedLayoutId);
        if (latest && latest.updated_at !== layoutVersion) applyLayout(latest, selectedServerId);
    }, [layouts, selectedLayoutId, isDirty, layoutVersion, applyLayout, selectedServerId]);

    // The first layout on load (or, for a ?sectionId= deep link, the layout
    // holding that section, with the section selected).
    useEffect(() => {
        if (layouts.length > 0 && !selectedLayoutId) {
            const linked = focusSectionId ? layouts.find(l => l.sections.some(s => s.id === focusSectionId)) : undefined;
            applyLayout(linked || layouts[0], linked ? focusSectionId : null);
        }
    }, [layouts, selectedLayoutId, applyLayout, focusSectionId]);

    const setSections: SectionsUpdater = useCallback((fn, meta) => {
        setSectionsState(fn);
        if (!meta?.silent) setIsDirty(true);
    }, []);

    const setLayoutName = (name: string) => { setLayoutNameState(name); setIsDirty(true); };
    /** Report or letter (a letter: letterhead, no cover or contents, in the new PDF). */
    const layoutKind: 'report' | 'letter' = layoutSettings?.kind === 'letter' ? 'letter' : 'report';
    const setLayoutKind = (kind: 'report' | 'letter') => {
        setLayoutSettingsState(prev => ({ ...(prev ?? {}), kind }));
        setIsDirty(true);
    };
    /** The layout's own cover title / subtitle (empty: the theme's). */
    const coverTitle = layoutSettings?.cover_title ?? '';
    const coverSubtitle = layoutSettings?.cover_subtitle ?? '';
    const setCover = (patch: Pick<LayoutSettings, 'cover_title' | 'cover_subtitle'>) => {
        setLayoutSettingsState(prev => ({ ...(prev ?? {}), ...patch }));
        setIsDirty(true);
    };

    /** Saves the layout; resolves true only when it was saved. */
    const save = async (): Promise<boolean> => {
        if (!layoutName.trim()) {
            toast.error('Please enter a layout name');
            return false;
        }
        const payload = toSectionPayload(sections);
        try {
            let result: ReportLayout;
            if (selectedLayoutId) {
                result = await updateLayout.mutateAsync({
                    engagementId, layoutId: selectedLayoutId, name: layoutName, sections: payload,
                    // Sent only when set, so a layout without settings stays without.
                    ...(layoutSettings ? { settings: layoutSettings } : {}),
                    expected_updated_at: layoutVersion ?? undefined,
                });
                toast.success('Layout saved');
            } else {
                result = await createLayout.mutateAsync({ engagementId, name: layoutName, sections: payload,
                    ...(layoutSettings ? { settings: layoutSettings } : {}) });
                setSelectedLayoutId(result.id);
                toast.success('Layout created');
            }
            // Adopt server ids (new sections get one; existing ones keep theirs),
            // then re-anchor review highlights against the saved text.
            const adopted = adoptSavedSectionIds(sections, result.sections);
            setLayoutVersion(result.updated_at);
            setSectionsState(adopted);
            setSaved(snapshotsOf(adopted));
            setErrors({});
            await Promise.all([...surfaceRefs.current.values()].map(h => h.refreshAnchors().catch(() => undefined)));
            setIsDirty(false);
            void invalidatePreviews();
            return true;
        } catch (err) {
            if (isAxiosError(err) && err.response?.status === 409 && selectedLayoutId) {
                const reload = await confirm({
                    title: 'Layout changed by someone else',
                    description: 'Another user saved this layout after you opened it. Saving now would overwrite their changes and delete any blocks they added, so it was not saved. Reload their version? Your unsaved changes will be lost — copy anything you need first.',
                    confirmLabel: 'Reload',
                    variant: 'destructive',
                });
                if (reload) {
                    const { data } = await layoutsQuery.refetch();
                    const latest = data?.find(l => l.id === selectedLayoutId);
                    if (latest) applyLayout(latest);
                }
                return false;
            }
            if (isAxiosError(err) && err.response?.status === 422) {
                const { bySection, general } = sectionErrorsFrom(err);
                const byLocal: Record<string, string> = {};
                for (const [i, msg] of Object.entries(bySection)) {
                    const s = sections[Number(i)];
                    if (s) byLocal[s.localId] = msg;
                }
                setErrors(byLocal);
                const first = sections.find(s => byLocal[s.localId]);
                if (first) setSelectedBlockId(first.localId);
                const n = Object.keys(byLocal).length;
                toast.error(n ? `Not saved: ${n} ${n === 1 ? 'block has' : 'blocks have'} a problem` : 'Not saved',
                    { description: n ? 'The blocks are marked in the list.' : (general.join(' ') || getErrorMessage(err, 'Failed to save layout')) });
                return false;
            }
            toast.error(getErrorMessage(err, 'Failed to save layout'));
            return false;
        }
    };

    const deleteLayout = async () => {
        if (!selectedLayoutId) return;
        const ok = await confirm({
            title: 'Delete Layout', description: `Delete "${layoutName}"? This cannot be undone.`,
            confirmLabel: 'Delete', variant: 'destructive',
        });
        if (!ok) return;
        try {
            await deleteLayoutM.mutateAsync({ engagementId, layoutId: selectedLayoutId });
            clear();
            toast.success('Layout deleted');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete layout'));
        }
    };

    const importTemplate = async (templateId: string): Promise<boolean> => {
        try {
            const imported = await importFromTemplate.mutateAsync({ engagementId, templateId });
            applyLayout(imported);
            toast.success('Layout imported from template');
            onImported?.(imported);
            return true;
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to import template'));
            return false;
        }
    };

    const createNew = async (name: string): Promise<boolean> => {
        try {
            const created = await createLayout.mutateAsync({ engagementId, name, sections: [] });
            applyLayout(created);
            toast.success('New layout created');
            return true;
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to create layout'));
            return false;
        }
    };

    /** The saved layout as a template (saved first when it has unsaved
     *  edits), renamed / described when asked. */
    const saveAsTemplate = async (name: string, description: string) => {
        if (!selectedLayoutId) return null;
        if (isDirty) {
            const ok = await confirm({
                title: 'Save layout changes first?',
                description: 'A template is made from the saved layout, so your unsaved changes would not be in it. Save them and continue?',
                confirmLabel: 'Save & continue',
            });
            if (!ok || !(await save())) return null;
        }
        try {
            let tpl = await fromLayout.mutateAsync(selectedLayoutId);
            const wantName = name.trim() || tpl.name;
            if (wantName !== tpl.name || description.trim()) {
                tpl = await updateTemplate.mutateAsync({ id: tpl.id, name: wantName, description: description.trim() || undefined });
            }
            toast.success('Saved as template', { description: `“${tpl.name}” is under Templates › Report Layouts.` });
            return tpl;
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to save template'));
            return null;
        }
    };

    /** Select a block by its server id (pre-flight notes, deep links). */
    const openSection = (sectionId: string) => {
        const s = sections.find(x => x.id === sectionId);
        if (s) setSelectedBlockId(s.localId);
        return !!s;
    };

    const isSaved = (s: LocalSection) => !!s.id && saved.get(s.id) === sectionSnapshot(s);
    /** Whether the saved copy of the block linked a library item (a block
     *  detached since then holds text its live room doesn't have yet). */
    const savedLinked = (s: LocalSection) => {
        const snap = s.id ? saved.get(s.id) : undefined;
        return !!snap && !!(JSON.parse(snap) as unknown[])[4];
    };

    return {
        layoutsQuery, layouts,
        selectedLayoutId, layoutName, setLayoutName, layoutKind, setLayoutKind, coverTitle, coverSubtitle, setCover,
        sections, setSections,
        selectedBlockId, setSelectedBlockId, isDirty, errors,
        loadLayout, save, deleteLayout, importTemplate, createNew, saveAsTemplate, openSection, isSaved, savedLinked,
        surfaceRefs,
        saving: updateLayout.isPending || createLayout.isPending,
        creating: createLayout.isPending,
        savingTemplate: fromLayout.isPending || updateTemplate.isPending,
    };
}

export type ReportLayoutEditorState = ReturnType<typeof useReportLayoutEditor>;
