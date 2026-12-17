/**
 * testcases/[id]/edit/page.tsx — Edit Test Case Page
 *
 * Pre-populated edit form mirroring the create page layout (main column +
 * sidebar tag grid). Key differences from the create page:
 *  - Engagement field is read-only (cannot be changed after creation).
 *  - Parent test case selector allows re-nesting (filters out self and
 *    own children to prevent cycles).
 *  - Template application shows a caution warning about overwriting fields.
 *  - Category uses a keyed Select to re-render correctly after data load.
 *  - Tags are initialised from the test case's existing tag associations.
 */
'use client';

import { DetectionResultSelect } from '@/components/testcases/detection-result';
import { RecordUnavailable } from '@/components/ui/record-unavailable';
import type { EditorChangeMeta } from '@/components/ui/tiptap-editor';
import { useParams } from '@/lib/hooks/use-params';
import { buildTestcaseContext } from '@/lib/ai-entity-context';

import { useState, useRef } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { MarkdownEditor } from '@/components/ui/markdown-editor';
import { AnnotationSurface, collabFieldPath, type AnnotationSurfaceHandle } from '@/components/discussions/annotation-surface';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Switch } from '@/components/ui/switch';
import { useCustomFieldDefs } from '@/lib/hooks/use-custom-fields';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { TemplatePickerDialog } from '@/components/ui/template-picker-dialog';
import type { PickerTemplate } from '@/lib/hooks/use-template-picker';
import { ArrowLeft, Save, BookOpen, CheckCircle2, XCircle, FileText, ListChecks, ListPlus } from 'lucide-react';
import { useTestCase, useUpdateTestCase, useTestCases } from '@/lib/hooks/use-testcases';
import { useEngagements } from '@/lib/hooks/use-engagements';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { typeSelectOptions } from '@/lib/type-style';
import { toast } from 'sonner';
import { useTags } from '@/lib/hooks/use-tags';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { TechniquePicker } from '@/components/ui/technique-picker';
import { CustomFieldsForm } from '@/components/custom-fields/custom-fields-form';
import { EntityClassificationField } from '@/components/marking/entity-classification-field';
import { useEngagementMarkingProfile } from '@/lib/hooks/use-marking-profiles';
import { useCollaboration } from '@/lib/hooks/use-collaboration';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { EditLockBanner } from '@/components/collaboration/edit-lock-banner';
import { VersionHistoryPanel } from '@/components/ui/version-history-panel';
import { EngagementWriteGate, ownedPermission } from '@/components/auth/engagement-write-gate';
import { useAuthStore } from '@/stores/auth-store';
import { apiErrorMessage } from '@/lib/api';
import {
    hasTemplateTokens, resolveTemplateVariables, unresolvedSummary, type TemplateTextFields,
} from '@/lib/hooks/use-template-variables';
import { useFormFromQuery } from '@/lib/hooks/use-form-from-query';
import { Spinner, PageLoader } from '@/components/ui/spinner';
import { UnsavedBadge } from '@/components/ui/unsaved-badge';
import { checkable } from '@/lib/a11y';


export default function EditTestCasePage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = useParams(params);
    const router = useRouter();
    const searchParams = useSearchParams();
    const returnEngagementId = searchParams?.get('engagementId');
    const returnTab = searchParams?.get('tab') || 'testcases';

    const { data: testcase, isLoading: isLoadingTC, error: testcaseError } = useTestCase(id);
    const { data: engagements = [], isLoading: isLoadingEngagements } = useEngagements();
    const { data: categories = [] } = useConfigurableTypes('testcase');
    const { data: tags = [], isLoading: isLoadingTags } = useTags('testcase');
    const updateTestCase = useUpdateTestCase();
    // Anchored-comment surfaces, keyed by field — refreshed only on a real save.
    const surfaceRefs = useRef<Record<string, AnnotationSurfaceHandle | null>>({});
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // Live presence — same channel as the view page so editors and
    // viewers see each other. mode:'edit' tags this connection as
    // actively editing so other editors get warned.
    const currentUserId = useAuthStore(s => s.user?.id);
    const { activeUsers } = useCollaboration({
        resourceType: 'testcase',
        resourceId: id,
        enabled: !!testcase,
        mode: 'edit',
    });
    const otherEditors = activeUsers.filter(
        u => u.mode === 'edit' && u.id !== currentUserId
    );
    const hasConcurrentEditor = otherEditors.length > 0;
    const [templateOpen, setTemplateOpen] = useState(false);
    // The template applied here: the save re-links the test case to it.
    const [appliedTemplateId, setAppliedTemplateId] = useState<string | undefined>(undefined);
    const [isDirty, setIsDirty] = useState(false);

    const getBackPath = () => returnEngagementId
        ? `/engagements/${returnEngagementId}?tab=${returnTab}`
        : `/testcases/${id}`;

    const { navigateWithGuard } = useNavigationGuard(isDirty, confirm);

    const [formData, setFormData] = useState({
        title: '',
        engagement_id: '',
        parent_id: '' as string | null,
        category: '',
        description: '',
        steps: '',
        expected_result: '',
        actual_result: '',
        is_executed: false,
        is_successful: null as boolean | null,
        detection_result: 'NOT_ASSESSED',
        notes: '',
        classification_level: '' as string,
        classification_suffix: '' as string,
        tag_ids: [] as string[],
        attack_technique_ids: [] as string[],
        custom_fields: {} as Record<string, unknown>,
    });
    const categorySelect = typeSelectOptions(categories.map((t) => t.name), formData.category);
    const markingProfile = useEngagementMarkingProfile(formData.engagement_id);
    const { data: cfDefs = [] } = useCustomFieldDefs('testcase');
    const hasCustomFields = cfDefs.length > 0;

    // The record refetches whenever anything touches it (a comment, a live
    // save, a teammate's edit); only a clean form follows the server, so
    // unsaved changes and the leave-page guard survive.
    useFormFromQuery(testcase, (testcase) => {
        setFormData({
            title: testcase.title || '',
            engagement_id: testcase.engagement_id || '',
            parent_id: testcase.parent_id || null,
            category: testcase.category || '',
            description: testcase.description || '',
            steps: testcase.steps || '',
            expected_result: testcase.expected_result || '',
            actual_result: testcase.actual_result || '',
            is_executed: !!testcase.is_executed,
            is_successful: testcase.is_successful ?? null,
            detection_result: testcase.detection_result ?? 'NOT_ASSESSED',
            notes: testcase.notes || '',
            classification_level: testcase.classification_level || '',
            classification_suffix: testcase.classification_suffix || '',
            tag_ids: testcase.tags?.map(t => t.id) || [],
            attack_technique_ids: testcase.attack_technique_ids || [],
            custom_fields: (testcase.custom_fields as Record<string, unknown>) || {},
        });
        setIsDirty(false);
    }, { key: testcase?.id, isDirty });

    // Live text fields auto-save themselves (meta.autosaved) — only other
    // edits leave the form needing Save.
    const handleChange = (field: string, value: unknown, meta?: EditorChangeMeta) => {
        setFormData(prev => ({ ...prev, [field]: value }));
        if (!meta?.autosaved) setIsDirty(true);
    };

    const applyTemplate = async (template: PickerTemplate) => {
        if (template) {
            // Template variables ({{ client.name }} …) are filled in by the
            // backend, as on the new test case page; the raw tokens must never
            // be saved into the test case (they'd reach the report).
            let text: TemplateTextFields = {
                title: template.title, description: template.description,
                steps: template.steps, expected_result: template.expected_result,
            };
            const engagementId = formData.engagement_id || testcase?.engagement_id;
            if (Object.values(text).some(hasTemplateTokens)) {
                if (!engagementId) { toast.error("Couldn't fill in the template variables"); return; }
                try {
                    const r = await resolveTemplateVariables(engagementId, text);
                    text = { ...text, ...r.fields };
                    const msg = unresolvedSummary(r);
                    if (msg) toast.warning(msg);
                } catch (error) {
                    toast.error(apiErrorMessage(error, "Couldn't fill in the template variables; the template wasn't applied"));
                    return;
                }
            }
            setFormData(prev => ({
                ...prev,
                title: text.title ?? template.title,
                category: template.category ?? '', // always set on a test-case template
                description: text.description ?? template.description,
                steps: text.steps || '',
                expected_result: text.expected_result || '',
                attack_technique_ids: (template.attack_technique_ids?.length ?? 0) > 0
                    ? template.attack_technique_ids
                    : prev.attack_technique_ids,
            }));
            setAppliedTemplateId(template.id);
            setIsDirty(true);
        }
    };

    const toggleTag = (tagId: string) => {
        setFormData(prev => {
            const current = [...prev.tag_ids];
            const index = current.indexOf(tagId);
            if (index > -1) {
                current.splice(index, 1);
            } else {
                current.push(tagId);
            }
            return { ...prev, tag_ids: current };
        });
        setIsDirty(true);
    };

    const handleSubmit = async (e?: React.FormEvent) => {
        e?.preventDefault();
        // Title is on the Definition tab (not mounted by default) and Save is
        // outside the <form>, so the input's `required` never fires.
        if (!formData.title?.trim()) {
            toast.error('Title is required');
            return;
        }
        try {
            await updateTestCase.mutateAsync({
                id: id,
                ...formData,
                classification_level: formData.classification_level || null,
                classification_suffix: formData.classification_suffix || null,
                template_id: appliedTemplateId,
            });
            setIsDirty(false);
            await Promise.all(Object.values(surfaceRefs.current).map((h) => h?.refreshAnchors()));
            // Keep the engagement return context the detail page handed us, so
            // its Back button still goes to the engagement tab.
            const query = returnEngagementId
                ? `?engagementId=${encodeURIComponent(returnEngagementId)}&tab=${encodeURIComponent(returnTab)}`
                : '';
            router.push(`/testcases/${id}${query}`);
        } catch (error) {
            console.error('Failed to update test case:', error);
            toast.error(apiErrorMessage(error, 'Failed to update test case'));
        }
    };

    // Fetch sibling test cases for parent selector (same engagement)
    const { data: engagementTestCases = [] } = useTestCases(testcase?.engagement_id);
    // Filter out self and own children to prevent cycles
    const availableParents = engagementTestCases.filter(tc => tc.id !== id && tc.parent_id !== id);

    if (isLoadingTC) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center min-h-[400px]">
                    <Spinner size="xl" className="text-primary" />
                </div>
            </DashboardLayout>
        );
    }

    if (!testcase) {
        return <RecordUnavailable error={testcaseError} noun="Test case" backPath="/testcases" />;
    }

    return (
        <EngagementWriteGate
            engagementId={testcase?.engagement_id}
            permission={ownedPermission('testcase_edit', testcase?.created_by, currentUserId)}
            action="edit this test case"
            backPath={`/testcases/${id}`}
        >
        <DashboardLayout>
          <div className="flex flex-col min-h-full">
            {/* ── Sticky header ── */}
            <div className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800/50">
                <div className="flex items-center justify-between px-6 pt-5 pb-4">
                    <div className="flex items-center gap-4">
                        <Button aria-label="Back"
                            variant="ghost" size="icon"
                            onClick={() => navigateWithGuard(getBackPath())}
                            className="text-slate-400 hover:text-white hover:bg-slate-800"
                        >
                            <ArrowLeft className="h-5 w-5" />
                        </Button>
                        <div>
                            <h1 className="text-2xl font-bold text-white tracking-tight">Edit Test Case</h1>
                            <p className="text-slate-400 text-sm mt-0.5 truncate">{testcase?.title}</p>
                        </div>
                    </div>
                    <div className="flex items-center gap-3 relative z-30">
                        {activeUsers.length > 0 && <PresenceIndicator users={activeUsers} />}
                        {testcase && <VersionHistoryPanel entityType="testcase" entityId={id} currentData={testcase} liveEdit />}
                        <div className="h-8 w-px bg-slate-800" />
                        <Button
                            type="button" variant="outline"
                            onClick={() => setTemplateOpen(true)}
                            className="bg-slate-900/50 border-slate-800 text-slate-300 hover:bg-slate-800 hover:text-white"
                        >
                            <BookOpen className="h-4 w-4 mr-2" />
                            Override with Template…
                        </Button>
                    </div>
                </div>
            </div>
            <TemplatePickerDialog
                open={templateOpen}
                onOpenChange={setTemplateOpen}
                resource="testcase"
                onSelect={applyTemplate}
                title="Select Test Case Template"
                description="This will overwrite current fields with the selected template."
            />

            <EditLockBanner otherEditors={otherEditors} liveText />

            {/* Content */}
            <div className="p-6 pb-24 flex-1">
                <form onSubmit={handleSubmit} className="grid gap-6 lg:grid-cols-4">
                    <div className="lg:col-span-3">
                        <Tabs defaultValue="result" className="w-full">
                            <div className="sticky top-[92px] z-10 -mx-1 px-1 py-1 bg-slate-950/95 backdrop-blur-md rounded-xl">
                            <TabsList className="bg-slate-950/40 border border-slate-800/60 p-1 w-full flex justify-start gap-1 rounded-xl h-12">
                                <TabsTrigger value="definition" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-blue-500/10 data-[state=active]:text-blue-400 font-semibold">
                                    <FileText className="h-4 w-4" /> Definition
                                </TabsTrigger>
                                <TabsTrigger value="result" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-emerald-500/10 data-[state=active]:text-emerald-400 font-semibold">
                                    <ListChecks className="h-4 w-4" /> Steps &amp; Result
                                </TabsTrigger>
                                {hasCustomFields && (
                                    <TabsTrigger value="custom" className="flex items-center gap-2 px-6 py-2 rounded-lg data-[state=active]:bg-amber-500/10 data-[state=active]:text-amber-400 font-semibold">
                                        <ListPlus className="h-4 w-4" /> Custom Fields
                                    </TabsTrigger>
                                )}
                            </TabsList>
                            </div>

                            <div className="mt-6">
                                {/* ── Definition ── */}
                                <TabsContent value="definition">
                                    <Card className="border-slate-800 bg-slate-900/50">
                                        <CardContent className="space-y-6 pt-6">
                                            <div className="space-y-2">
                                                <Label className="text-slate-200">Engagement *</Label>
                                                {isLoadingTC || isLoadingEngagements ? (
                                                    <div className="h-10 bg-slate-800/50 border border-slate-700 rounded-md flex items-center px-3">
                                                        <Spinner className="text-slate-500" />
                                                    </div>
                                                ) : (
                                                    <div className="space-y-1">
                                                        <Input
                                                            value={engagements.find(e => e.id === formData.engagement_id)?.name || 'Unknown Engagement'}
                                                            disabled
                                                            className="bg-slate-800/50 border-slate-700 text-slate-400 cursor-not-allowed"
                                                        />
                                                        <p className="text-[10px] text-slate-500 italic">Engagement cannot be changed after creation.</p>
                                                    </div>
                                                )}
                                            </div>

                                            <div className="space-y-2">
                                                <Label className="text-slate-200">Parent Test Case</Label>
                                                <Select
                                                    value={formData.parent_id || '__none__'}
                                                    onValueChange={(val) => handleChange('parent_id', val === '__none__' ? null : val)}
                                                >
                                                    <SelectTrigger className="bg-slate-800/50 border-slate-700 text-white">
                                                        <SelectValue placeholder="None (root level)" />
                                                    </SelectTrigger>
                                                    <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                                        <SelectItem value="__none__">None (root level)</SelectItem>
                                                        {availableParents.map((tc) => (
                                                            <SelectItem key={tc.id} value={tc.id}>{tc.title}</SelectItem>
                                                        ))}
                                                    </SelectContent>
                                                </Select>
                                                <p className="text-[10px] text-slate-500 italic">Nest this test case under another test case.</p>
                                            </div>

                                            <div className="space-y-2">
                                                <Label className="text-slate-200">Title *</Label>
                                                <Input value={formData.title} onChange={(e) => handleChange('title', e.target.value)} required className="bg-slate-800 border-slate-700 text-white" />
                                            </div>

                                            <div className="space-y-2">
                                                <Label className="text-slate-200">Category *</Label>
                                                <Select
                                                    key={`${testcase?.id}-${formData.category}`}
                                                    value={categorySelect.value}
                                                    onValueChange={(val) => handleChange('category', val)}
                                                >
                                                    <SelectTrigger className="bg-slate-800 border-slate-700 text-white"><SelectValue /></SelectTrigger>
                                                    <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                                        {categorySelect.options.map((name) => <SelectItem key={name} value={name}>{name}</SelectItem>)}
                                                    </SelectContent>
                                                </Select>
                                            </div>

                                            <div className="space-y-4">
                                                <Label className="text-slate-200">Description *</Label>
                                                <AnnotationSurface collaborative value={formData.description} onChange={(val, m) => handleChange('description', val, m)} canEdit ref={(h) => { surfaceRefs.current['description'] = h; }} resourceType="testcase" resourceId={id} field="description" minHeight="250px" fieldContext={{ resourceType: 'testcase', fieldName: 'Description', entityContext: buildTestcaseContext(formData), draft: { resourceType: 'testcase', field: 'description', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                        </CardContent>
                                    </Card>
                                </TabsContent>

                                {/* ── Steps & Execution Result ── */}
                                <TabsContent value="result">
                                    <Card className="border-slate-800 bg-slate-900/50">
                                        <CardContent className="space-y-6 pt-6">
                                            <div className="space-y-4">
                                                <Label className="text-slate-200">Steps</Label>
                                                <AnnotationSurface collaborative value={formData.steps} onChange={(val, m) => handleChange('steps', val, m)} canEdit ref={(h) => { surfaceRefs.current['steps'] = h; }} resourceType="testcase" resourceId={id} field="steps" minHeight="300px" fieldContext={{ resourceType: 'testcase', fieldName: 'Steps', entityContext: buildTestcaseContext(formData), draft: { resourceType: 'testcase', field: 'steps', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>

                                            <div className="space-y-4">
                                                <Label className="text-slate-200">Expected Result</Label>
                                                <AnnotationSurface collaborative value={formData.expected_result} onChange={(val, m) => handleChange('expected_result', val, m)} canEdit ref={(h) => { surfaceRefs.current['expected_result'] = h; }} resourceType="testcase" resourceId={id} field="expected_result" minHeight="150px" fieldContext={{ resourceType: 'testcase', fieldName: 'Expected Result', entityContext: buildTestcaseContext(formData), draft: { resourceType: 'testcase', field: 'expected_result', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>

                                            <div className="space-y-3 border-t border-slate-800 pt-5">
                                                <div className="flex items-center justify-between">
                                                    <div>
                                                        <Label className="text-slate-200">Executed</Label>
                                                        <p className="text-[10px] text-slate-500 italic mt-0.5">Has this test case been run?</p>
                                                    </div>
                                                    <Switch
                                                        checked={formData.is_executed}
                                                        onCheckedChange={(v) => { handleChange('is_executed', v); if (!v) handleChange('is_successful', null); }}
                                                    />
                                                </div>
                                                {formData.is_executed && (
                                                    <div className="flex items-center gap-2">
                                                        <button type="button" onClick={() => handleChange('is_successful', true)}
                                                            className={cn('flex-1 h-10 rounded-md border text-sm font-semibold flex items-center justify-center gap-2 transition-colors',
                                                                formData.is_successful === true ? 'bg-green-600/20 border-green-500/40 text-green-300' : 'bg-slate-950/40 border-slate-700 text-slate-400 hover:border-green-500/30')}>
                                                            <CheckCircle2 className="h-4 w-4" /> Pass
                                                        </button>
                                                        <button type="button" onClick={() => handleChange('is_successful', false)}
                                                            className={cn('flex-1 h-10 rounded-md border text-sm font-semibold flex items-center justify-center gap-2 transition-colors',
                                                                formData.is_successful === false ? 'bg-red-600/20 border-red-500/40 text-red-300' : 'bg-slate-950/40 border-slate-700 text-slate-400 hover:border-red-500/30')}>
                                                            <XCircle className="h-4 w-4" /> Fail
                                                        </button>
                                                    </div>
                                                )}
                                                <div className="space-y-1.5 pt-1">
                                                    <Label className="text-slate-200">Detection</Label>
                                                    <p className="text-[10px] text-slate-500 italic">Did the blue team catch it?</p>
                                                    <DetectionResultSelect value={formData.detection_result} onChange={(v) => handleChange('detection_result', v)} />
                                                </div>
                                            </div>

                                            <div className="space-y-4">
                                                <Label className="text-slate-200">Actual Result</Label>
                                                <MarkdownEditor collab={{ path: collabFieldPath('testcase', id, 'actual_result') }} value={formData.actual_result} onChange={(val, m) => handleChange('actual_result', val, m)} minHeight="150px" fieldContext={{ resourceType: 'testcase', fieldName: 'Actual Result', entityContext: buildTestcaseContext(formData) }} engagementId={formData.engagement_id} />
                                            </div>

                                            <div className="space-y-4">
                                                <Label className="text-slate-200">Notes</Label>
                                                <AnnotationSurface collaborative value={formData.notes} onChange={(val, m) => handleChange('notes', val, m)} canEdit ref={(h) => { surfaceRefs.current['notes'] = h; }} resourceType="testcase" resourceId={id} field="notes" minHeight="120px" fieldContext={{ resourceType: 'testcase', fieldName: 'Notes', entityContext: buildTestcaseContext(formData), draft: { resourceType: 'testcase', field: 'notes', resourceId: id } }} engagementId={formData.engagement_id} />
                                            </div>
                                        </CardContent>
                                    </Card>
                                </TabsContent>

                                {/* ── Custom Fields ── */}
                                {hasCustomFields && (
                                    <TabsContent value="custom">
                                        <Card className="border-slate-800 bg-slate-900/50">
                                            <CardContent className="pt-6">
                                                <CustomFieldsForm
                                                    entity="testcase"
                                                    value={formData.custom_fields}
                                                    onChange={(cf) => { setFormData(prev => ({ ...prev, custom_fields: cf })); setIsDirty(true); }}
                                                    engagementId={formData.engagement_id}
                                                    hideHeading
                                                />
                                            </CardContent>
                                        </Card>
                                    </TabsContent>
                                )}
                            </div>
                        </Tabs>
                    </div>

                    {/* Sidebar with Tags — pins just below the sticky header */}
                    <div className="space-y-6 lg:sticky lg:top-[92px] self-start lg:max-h-[calc(100vh-108px)] lg:overflow-y-auto custom-scrollbar">
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
                            <div className="h-1.5 bg-linear-to-r from-purple-500 via-pink-500 to-amber-500" />
                            <CardHeader className="pb-4">
                                <CardTitle className="text-sm font-bold text-slate-200 tracking-wider uppercase">Tags</CardTitle>
                            </CardHeader>
                            <CardContent className="space-y-3">
                                <div className="flex items-center justify-between">
                                    <Label className="text-slate-400 text-xs font-semibold uppercase tracking-widest">Select Tags</Label>
                                    <Badge variant="outline" className="text-[10px] px-1.5 h-4 border-slate-800 text-slate-500">{formData.tag_ids.length} selected</Badge>
                                </div>
                                <div className="grid grid-cols-1 gap-1.5 max-h-[300px] overflow-y-auto pr-2 custom-scrollbar">
                                    {isLoadingTags ? (
                                        <PageLoader size="md" className="py-4" />
                                    ) : tags.length === 0 ? (
                                        <p className="text-xs text-slate-500 text-center py-4">No tags created yet.</p>
                                    ) : (
                                        tags.map(tag => (
                                            <div
                                                key={tag.id}
                                                {...checkable(formData.tag_ids.includes(tag.id), () => toggleTag(tag.id))}
                                                className={cn(
                                                    "flex items-center gap-2 p-2 rounded-lg border cursor-pointer transition-all",
                                                    formData.tag_ids.includes(tag.id)
                                                        ? "bg-slate-800/40 border-slate-700 shadow-xs"
                                                        : "bg-slate-950/20 border-transparent hover:bg-slate-900/40"
                                                )}
                                            >
                                                <div
                                                    className="w-2 h-2 rounded-full shrink-0"
                                                    style={{ backgroundColor: tag.color ?? undefined }}
                                                />
                                                <span className={cn(
                                                    "text-xs font-medium truncate flex-1",
                                                    formData.tag_ids.includes(tag.id) ? "text-white" : "text-slate-400"
                                                )}>
                                                    {tag.name}
                                                </span>
                                                {formData.tag_ids.includes(tag.id) && (
                                                    <CheckCircle2 className="h-3 w-3 text-green-500" />
                                                )}
                                            </div>
                                        ))
                                    )}
                                </div>
                            </CardContent>
                        </Card>

                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
                            <div className="h-1.5 bg-linear-to-r from-violet-500 via-purple-500 to-fuchsia-500" />
                            <CardHeader className="pb-4">
                                <CardTitle className="text-sm font-bold text-slate-200 tracking-wider uppercase">ATT&amp;CK Techniques</CardTitle>
                            </CardHeader>
                            <CardContent>
                                <TechniquePicker
                                    value={formData.attack_technique_ids}
                                    onChange={(ids) => handleChange('attack_technique_ids', ids)}
                                />
                            </CardContent>
                        </Card>

                        {markingProfile && (
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-md overflow-hidden">
                            <div className="h-1.5 bg-linear-to-r from-red-500 via-rose-500 to-orange-500" />
                            <CardHeader className="pb-4">
                                <CardTitle className="text-sm font-bold text-slate-200 tracking-wider uppercase">Classification Marking</CardTitle>
                            </CardHeader>
                            <CardContent>
                                <EntityClassificationField
                                    engagementId={formData.engagement_id}
                                    level={formData.classification_level || null}
                                    suffix={formData.classification_suffix || null}
                                    inheritLabel="Inherit (engagement default)"
                                    label=""
                                    onChange={(lvl, suf) => {
                                        handleChange('classification_level', lvl || '');
                                        handleChange('classification_suffix', suf || '');
                                    }}
                                />
                            </CardContent>
                        </Card>
                        )}
                    </div>
                </form>
            </div>

            {/* ── Save bar — only when dirty, pinned to the bottom ── */}
            <div className={cn(
                'sticky bottom-0 z-30 border-t transition-all duration-200',
                isDirty
                    ? 'border-primary/30 bg-slate-950/95 backdrop-blur-md'
                    : 'h-0 overflow-hidden border-transparent opacity-0 pointer-events-none'
            )}>
                <div className="px-6 pr-20 py-3 flex items-center justify-between gap-4">
                    <UnsavedBadge />
                    <div className="flex items-center gap-2">
                        <Button
                            variant="ghost" size="sm"
                            onClick={() => navigateWithGuard(getBackPath())}
                            className="text-slate-400 hover:text-white"
                        >
                            Discard
                        </Button>
                        <Button
                            size="sm"
                            onClick={handleSubmit}
                            disabled={updateTestCase.isPending}
                            className={cn(
                                'gap-2 text-white',
                                hasConcurrentEditor
                                    ? 'bg-amber-600 hover:bg-amber-500'
                                    : 'bg-primary hover:bg-primary/90'
                            )}
                            title={hasConcurrentEditor ? 'Another user is editing — saving will overwrite their work' : undefined}
                        >
                            {updateTestCase.isPending ? <Spinner /> : <Save className="h-4 w-4" />}
                            {hasConcurrentEditor ? 'Save anyway' : 'Save Changes'}
                        </Button>
                    </div>
                </div>
            </div>
          </div>
          <ConfirmDialog />
        </DashboardLayout>
        </EngagementWriteGate>
    );
}
