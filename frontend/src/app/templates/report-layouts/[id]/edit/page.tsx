/**
 * templates/report-layouts/[id]/edit/page.tsx — Report Layout Template Editor
 *
 * A layout template is an ordered list of blocks (GET /report-blocks), edited
 * with the same BlockListEditor as an engagement's layout in the Reporting
 * tab: drag to reorder, add from the picker, duplicate, remove, and each
 * block's title, marking, page break, text and options (a form generated
 * from the block's schema). No preview here: a preview needs an
 * engagement's data.
 *
 * Top card: name, description, kind (report or letter), the theme a layout
 * made from it is generated with, and the engagement types the template is
 * the starting layout for. System templates (seeded) carry a badge and can't be
 * deleted. Route `[id]=new` creates a new template. Saves redirect to
 * `/templates?tab=report-layouts`.
 */
'use client';

import { useEffect, useMemo, useState } from 'react';
import { useRouter, useParams } from 'next/navigation';
import { isAxiosError } from 'axios';
import dynamic from 'next/dynamic';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { ArrowLeft, Save, LayoutTemplate, Copy, ShieldAlert, Lock } from 'lucide-react';
import { useTemplateDuplicate } from '@/lib/hooks/use-template-duplicate';
import {
    useReportLayoutTemplate,
    useCreateReportLayoutTemplate,
    useUpdateReportLayoutTemplate,
} from '@/lib/hooks/use-report-layout-templates';
import { useReportBlocks } from '@/lib/hooks/use-report-blocks';
import { useCustomFieldDefs } from '@/lib/hooks/use-custom-fields';
import { useEngagementTypes } from '@/lib/hooks/use-engagement-types';
import { useMarkingProfiles } from '@/lib/hooks/use-marking-profiles';
import { useReportThemes } from '@/lib/hooks/use-report-themes';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { LayoutCoverFields, LayoutKindField } from '@/components/reports/layout-kind-field';
import type { LayoutSettings } from '@/lib/types';
import { toast } from 'sonner';
import { getErrorMessage, useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { useSnapshotDirty } from '@/lib/hooks/use-snapshot-dirty';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { EditLockBanner } from '@/components/collaboration/edit-lock-banner';
import { useEditPresence } from '@/lib/hooks/use-collaboration';
import { ClassificationPicker } from '@/components/marking/classification-picker';
import { BlockListEditor, type SectionsUpdater } from '@/components/reports/block-list-editor';
import { sectionFromServer, toTemplateSectionPayload, type LocalSection, type MarkingLevels } from '@/lib/report-sections';
import { sectionErrorsFrom, type OptionsContext } from '@/lib/report-blocks';
import { cn } from '@/lib/utils';

const TiptapEditor = dynamic(() => import('@/components/ui/tiptap-editor'), { ssr: false });

export default function ReportLayoutTemplateEditPage() {
    const router = useRouter();
    const params = useParams();
    const templateId = params?.id as string;
    const isNew = templateId === 'new';

    const { data: existingTemplate, isLoading, isError: loadFailed, error: loadError, refetch: refetchRecord } = useReportLayoutTemplate(isNew ? undefined : templateId);
    const createTemplate = useCreateReportLayoutTemplate();
    const updateTemplate = useUpdateReportLayoutTemplate();
    const { data: registry = [], isError: registryFailed, error: registryError, refetch: refetchRegistry } = useReportBlocks();
    const { data: engagementTypes = [] } = useEngagementTypes();
    const { data: customFieldDefs = [] } = useCustomFieldDefs('finding');
    const { data: markingProfiles = [], isSuccess: profilesLoaded } = useMarkingProfiles();
    const { data: themes = [] } = useReportThemes();
    // A template has no engagement: its markings use the default profile's levels.
    const markingProfile = markingProfiles.find(p => p.is_default && p.levels.length > 0);
    // Stored block marks are checked against those levels (none: not in use, with Clear).
    const markingLevels: MarkingLevels = profilesLoaded ? (markingProfile?.levels ?? null) : undefined;
    const ctx: OptionsContext = useMemo(() => ({
        customFields: Object.fromEntries(customFieldDefs.filter(d => d.is_active && d.show_in_report).map(d => [d.field_key, d.label])),
    }), [customFieldDefs]);

    const [name, setName] = useState('');
    const [description, setDescription] = useState('');
    const [types, setTypes] = useState<string[]>([]);
    // Layout-wide settings: kind (report / letter) and the default theme.
    const [settings, setSettings] = useState<LayoutSettings | null>(null);
    const [sections, setSectionsState] = useState<LocalSection[]>([]);
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const [errors, setErrors] = useState<Record<string, string>>({});
    const [loaded, setLoaded] = useState(false);

    useEffect(() => {
        if (existingTemplate && !loaded) {
            setName(existingTemplate.name);
            setDescription(existingTemplate.description || '');
            setTypes(existingTemplate.engagement_types ?? []);
            setSettings(existingTemplate.settings ?? null);
            setSectionsState([...existingTemplate.sections].sort((a, b) => a.sort_order - b.sort_order).map(sectionFromServer));
            setLoaded(true);
        }
    }, [existingTemplate, loaded]);

    const setSections: SectionsUpdater = (fn) => setSectionsState(fn);

    // What Save sends; also the leave-page guard's dirty snapshot.
    const sectionPayload = toTemplateSectionPayload(sections);
    const isDirty = useSnapshotDirty({ name, description, types, settings, sections: sectionPayload }, isNew || loaded);
    const setSetting = (patch: LayoutSettings) => setSettings(prev => ({ ...(prev ?? {}), ...patch }));
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const { navigateWithGuard } = useNavigationGuard(isDirty, confirm);
    const { duplicate, isPending: duplicating } = useTemplateDuplicate();
    /** A copy of the saved layout template, opened here (unsaved edits aren't copied). */
    const handleDuplicate = async () => {
        if (!existingTemplate) return;
        if (isDirty && !(await confirm({
            title: 'Duplicate the saved version?',
            description: 'The copy is made from the last saved version; your unsaved changes here are discarded.',
            confirmLabel: 'Duplicate',
            variant: 'warning',
        }))) return;
        await duplicate({ kind: 'report-layout', record: existingTemplate });
    };

    const handleSave = async () => {
        if (!name.trim()) {
            toast.error('Please enter a template name');
            return;
        }
        try {
            if (isNew) {
                await createTemplate.mutateAsync({
                    name, description: description || undefined, engagement_types: types, sections: sectionPayload,
                    ...(settings ? { settings } : {}),
                });
                toast.success('Template created');
            } else {
                await updateTemplate.mutateAsync({
                    id: templateId, name,
                    description,  // '' clears (the backend skips null)
                    engagement_types: types, sections: sectionPayload,
                    ...(settings ? { settings } : {}),
                });
                toast.success('Template updated');
            }
            setErrors({});
            router.push('/templates?tab=report-layouts');
        } catch (err) {
            if (isAxiosError(err) && err.response?.status === 422) {
                const { bySection } = sectionErrorsFrom(err);
                const byLocal: Record<string, string> = {};
                for (const [i, msg] of Object.entries(bySection)) {
                    const s = sections[Number(i)];
                    if (s) byLocal[s.localId] = msg;
                }
                if (Object.keys(byLocal).length) {
                    setErrors(byLocal);
                    setSelectedId(sections.find(s => byLocal[s.localId])?.localId ?? null);
                    toast.error('Not saved: some blocks have a problem', { description: 'They are marked in the list.' });
                    return;
                }
            }
            toast.error(getErrorMessage(err, 'Failed to save template'));
        }
    };

    const isPending = createTemplate.isPending || updateTemplate.isPending;
    const isSystem = !!existingTemplate?.is_system;

    // Others with this layout open in the editor (presence only; not co-edited).
    const otherEditors = useEditPresence('report_layout_template', isNew ? undefined : templateId, { enabled: !!existingTemplate });

    // A failed load must not fall through to an empty form (Save would
    // overwrite the template with it).
    if (!isNew && loadFailed) {
        return (
            <DashboardLayout>
                <QueryError title="Couldn't load this report layout" error={loadError} onRetry={() => { void refetchRecord(); }}
                    action={<Button variant="outline" size="sm" onClick={() => router.push('/templates?tab=report-layouts')}>Back to templates</Button>} />
            </DashboardLayout>
        );
    }

    if (!isNew && isLoading) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center h-96">
                    <Spinner size="xl" className="text-slate-500" />
                </div>
            </DashboardLayout>
        );
    }

    // Types the template names that no longer exist stay listed (and can be removed).
    const typeNames = [...engagementTypes.map(t => t.name), ...types.filter(t => !engagementTypes.some(et => et.name === t))];

    return (
        <DashboardLayout>
            <ConfirmDialog />
            <div className="flex flex-col min-h-full">
            {/* ── Sticky page header ── */}
            <div className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800/50">
                <div className="flex items-center justify-between px-6 pt-5 pb-4">
                    <div className="flex items-center gap-4 min-w-0">
                        <Button aria-label="Back" variant="ghost" size="icon" className="text-slate-400 hover:text-white hover:bg-slate-800"
                            onClick={() => navigateWithGuard('/templates?tab=report-layouts')}>
                            <ArrowLeft className="h-5 w-5" />
                        </Button>
                        <div className="min-w-0">
                            <h1 className="text-2xl font-bold text-white tracking-tight flex items-center gap-2">
                                <LayoutTemplate className="h-6 w-6 text-primary" />
                                {isNew ? 'New Report Layout Template' : 'Edit Report Layout Template'}
                                {isSystem && (
                                    <Badge variant="outline" className="text-[10px] gap-1" title="A starting layout that comes with RedWire: it can be edited but not deleted">
                                        <Lock className="h-3 w-3" /> System
                                    </Badge>
                                )}
                            </h1>
                            <p className="text-slate-400 text-sm mt-0.5 truncate">The blocks a report built from this template starts with, in order</p>
                        </div>
                    </div>
                    <div className="flex items-center gap-2">
                        {!isNew && existingTemplate && (
                            <Button variant="outline" className="gap-2 border-slate-700" disabled={duplicating} onClick={handleDuplicate}>
                                <Copy className="h-4 w-4" /> Duplicate
                            </Button>
                        )}
                        <Button variant="outline" className="border-slate-700 text-slate-300"
                            onClick={() => navigateWithGuard('/templates?tab=report-layouts')}>
                            Cancel
                        </Button>
                        <Button onClick={handleSave} disabled={isPending || !name.trim()} className="bg-primary hover:bg-primary/90 text-white gap-2">
                            {isPending ? <Spinner /> : <Save className="h-4 w-4" />}
                            {isNew ? 'Create' : 'Save'}
                        </Button>
                    </div>
                </div>
            </div>
            <div className="p-6 max-w-[1500px] mx-auto w-full space-y-6">
                <EditLockBanner otherEditors={otherEditors} className="" />
                <Card className="border-slate-800 bg-slate-900/40">
                    <CardContent className="p-5 space-y-4">
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                            <div className="space-y-1.5">
                                <Label htmlFor="tpl-name" className="text-xs text-slate-400 uppercase tracking-wide">Template Name *</Label>
                                <Input id="tpl-name" value={name} onChange={e => setName(e.target.value)} maxLength={255}
                                    placeholder="e.g. Standard Pentest Report" className="bg-slate-950/50 border-slate-800 text-white" autoFocus={isNew} />
                            </div>
                            <div className="space-y-1.5">
                                <Label htmlFor="tpl-description" className="text-xs text-slate-400 uppercase tracking-wide">Description</Label>
                                <Input id="tpl-description" value={description} onChange={e => setDescription(e.target.value)}
                                    placeholder="Brief description of this template" className="bg-slate-950/50 border-slate-800 text-white" />
                            </div>
                        </div>
                        <div className="flex items-end gap-4 flex-wrap">
                            <LayoutKindField value={settings?.kind === 'letter' ? 'letter' : 'report'} onChange={kind => setSetting({ kind })} />
                            {settings?.kind !== 'letter' && (
                                <LayoutCoverFields title={settings?.cover_title ?? ''} subtitle={settings?.cover_subtitle ?? ''}
                                    onChange={setSetting} />
                            )}
                            <div className="space-y-1.5">
                                <Label htmlFor="tpl-theme" className="text-xs text-slate-400 uppercase tracking-wide">Theme</Label>
                                <Select value={settings?.default_theme_id || '_none'}
                                    onValueChange={v => setSetting({ default_theme_id: v === '_none' ? null : v })}>
                                    <SelectTrigger id="tpl-theme" className="bg-slate-950/50 border-slate-800 text-white h-9 w-[240px]"
                                        title="The theme the Reporting tab picks for a layout made from this template">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                        <SelectItem value="_none" className="focus:bg-primary/20 focus:text-primary">The default theme</SelectItem>
                                        {themes.map(t => (
                                            <SelectItem key={t.id} value={t.id} className="focus:bg-primary/20 focus:text-primary">{t.name}</SelectItem>
                                        ))}
                                        {settings?.default_theme_id && !themes.some(t => t.id === settings.default_theme_id) && (
                                            <SelectItem value={settings.default_theme_id} className="focus:bg-primary/20 focus:text-primary">A deleted theme (the default is used)</SelectItem>
                                        )}
                                    </SelectContent>
                                </Select>
                            </div>
                        </div>
                        <div className="space-y-1.5">
                            <Label className="text-xs text-slate-400 uppercase tracking-wide">Starting layout for</Label>
                            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Engagement types">
                                {typeNames.map(t => {
                                    const on = types.includes(t);
                                    return (
                                        <button key={t} type="button" aria-pressed={on}
                                            onClick={() => setTypes(on ? types.filter(x => x !== t) : [...types, t])}
                                            className={cn('rounded-full px-2.5 py-0.5 text-xs transition-colors border',
                                                on ? 'border-primary/50 bg-primary/15 text-foreground' : 'border-border text-muted-foreground hover:text-foreground hover:bg-accent')}>
                                            {t}
                                        </button>
                                    );
                                })}
                                {typeNames.length === 0 && <span className="text-xs text-muted-foreground">No engagement types are set up.</span>}
                            </div>
                            <p className="text-xs text-slate-500">
                                An engagement of these types with no layout yet is offered this template, preselected; the Import Template list shows it first. None: no engagement type.
                            </p>
                        </div>
                    </CardContent>
                </Card>

                {registryFailed && (
                    <QueryError compact title="Couldn't load the block types" error={registryError} onRetry={() => { void refetchRegistry(); }} />
                )}

                <BlockListEditor
                    sections={sections}
                    onChange={setSections}
                    registry={registry}
                    selectedId={selectedId}
                    onSelect={setSelectedId}
                    canEdit
                    errors={errors}
                    ctx={ctx}
                    renderMarking={markingProfile ? (s, set) => (
                        <div className="space-y-1.5">
                            <Label className="text-slate-300 flex items-center gap-1.5">
                                <ShieldAlert className="h-3.5 w-3.5 text-red-400" /> Classification Marking
                            </Label>
                            <ClassificationPicker levels={markingProfile.levels} level={s.classification_level || null}
                                suffix={s.classification_suffix || null} onChange={set} inheritLabel="Inherit (engagement default)" />
                            <p className="text-xs text-slate-500">Levels from the default marking profile ({markingProfile.name}).</p>
                        </div>
                    ) : undefined}
                    markingLevels={markingLevels}
                    markingOwner="template"
                    expandedTitle={`${name || 'New template'} · Report layout template`}
                    expandedActions={(
                        <Button type="button" size="sm" onClick={handleSave} disabled={isPending || !name.trim()}
                            className="h-8 gap-1.5 bg-primary text-primary-foreground hover:bg-primary/90">
                            {isPending ? <Spinner /> : <Save className="h-3.5 w-3.5" />}
                            {isNew ? 'Create' : 'Save'}
                        </Button>
                    )}
                    renderText={(s, setContent, onEditorReady) => (
                        <TiptapEditor
                            onEditorReady={onEditorReady}
                            imageScope="library"
                            value={s.content}
                            onChange={val => setContent(val)}
                            placeholder="Write your section content here…"
                            minHeight="350px"
                            fieldContext={{
                                resourceType: 'report layout template section',
                                fieldName: s.title || 'Section',
                                entityContext: { Section: s.title, Template: name },
                                // The saved template is loaded by id; its sections are
                                // re-created on save, so the section goes by title.
                                draft: {
                                    resourceType: 'report_layout_template_section', field: 'content',
                                    resourceId: isNew ? undefined : templateId,
                                    sectionTitle: s.title,
                                    recordContext: { 'Template name': name, 'Template description': description },
                                },
                            }}
                        />
                    )}
                />
            </div>
            </div>
        </DashboardLayout>
    );
}
