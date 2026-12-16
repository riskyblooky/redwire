/**
 * testcases/new/page.tsx — Create Test Case Page
 *
 * Two-column form for defining a new security test case:
 *  - Main column: engagement selector (lockable via ?engagementId),
 *    title, category dropdown (11 categories from Reconnaissance to
 *    Physical), description, execution steps, and expected result
 *    (all Markdown editors with AI field context).
 *  - Sidebar: tag multi-select grid with colour indicators.
 *
 * Supports sub-test cases via ?parentId query param (displays parent
 * name). Templates can be applied via TemplatePickerDialog to pre-fill
 * title, category, description, steps, and expected result.
 */
'use client';

import { useEngagementAccess } from '@/lib/hooks/use-permissions';
import { useState } from 'react';
import { buildTestcaseContext, buildTestcaseDraftContext } from '@/lib/ai-entity-context';
import { useRouter, useSearchParams } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { MarkdownEditor } from '@/components/ui/markdown-editor';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { TemplatePickerDialog } from '@/components/ui/template-picker-dialog';
import { TemplateNotesCallout } from '@/components/templates/template-notes-panel';
import type { PickerTemplate } from '@/lib/hooks/use-template-picker';
import { ArrowLeft, Save, CornerDownRight, BookOpen, CheckCircle2 } from 'lucide-react';
import { useCreateTestCase, useTestCases } from '@/lib/hooks/use-testcases';
import { useEngagements } from '@/lib/hooks/use-engagements';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { typeSelectOptions } from '@/lib/type-style';
import { toast } from 'sonner';
import { useTags } from '@/lib/hooks/use-tags';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { TechniquePicker } from '@/components/ui/technique-picker';
import { CustomFieldsForm } from '@/components/custom-fields/custom-fields-form';
import { apiErrorMessage } from '@/lib/api';
import {
    hasTemplateTokens, resolveTemplateVariables, unresolvedSummary, type TemplateTextFields,
} from '@/lib/hooks/use-template-variables';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { Spinner, PageLoader } from '@/components/ui/spinner';
import { checkable } from '@/lib/a11y';


export default function NewTestCasePage() {
    const router = useRouter();
    const searchParams = useSearchParams();
    const engagementIdParam = searchParams?.get('engagementId');
    const parentIdParam = searchParams?.get('parentId');

    const createTestCase = useCreateTestCase();
    const { data: engagements = [], isLoading: isLoadingEngagements } = useEngagements();
    const { data: categories = [] } = useConfigurableTypes('testcase');
    const { data: tags = [], isLoading: isLoadingTags } = useTags('testcase');
    const { data: allTestCases = [] } = useTestCases(engagementIdParam || undefined);
    const [templateOpen, setTemplateOpen] = useState(false);
    // The last template applied: sent as template_id so the test case
    // remembers it ("where used", "template changed since").
    const [templateId, setTemplateId] = useState<string | undefined>(undefined);
    // The picked template's internal-only operator notes: shown while
    // filling the form, never sent (the record reads them live later).
    const [templateNotes, setTemplateNotes] = useState<{ title: string; notes?: string | null } | null>(null);
    // Template variables ({{ client.name }} …) are filled in by the backend
    // when the template is applied (if an engagement is picked), else on
    // create. The engagement of the last resolve:
    const [varsResolvedFor, setVarsResolvedFor] = useState<string | null>(null);
    const resolveVars = async (fields: TemplateTextFields, engagementId: string) => {
        try {
            const r = await resolveTemplateVariables(engagementId, fields);
            setVarsResolvedFor(engagementId);
            const msg = unresolvedSummary(r);
            if (msg) toast.warning(msg);
            return r.fields;
        } catch (error) {
            toast.error(apiErrorMessage(error, "Couldn't fill in the template variables"));
            return null;
        }
    };

    // Find parent test case name for display
    const parentTestCase = parentIdParam ? allTestCases.find(tc => tc.id === parentIdParam) : null;

    const [formData, setFormDataRaw] = useState({
        title: '',
        engagement_id: engagementIdParam || '',
        parent_id: parentIdParam || '',
        category: '',
        description: '',
        steps: '',
        expected_result: '',
        notes: '',
        tag_ids: [] as string[],
        attack_technique_ids: [] as string[],
        custom_fields: {} as Record<string, unknown>,
    });
    const categorySelect = typeSelectOptions(categories.map((t) => t.name), formData.category);
    // Creating needs testcase_create on the chosen engagement (the API's check).
    const createAccess = useEngagementAccess(formData.engagement_id || undefined);
    const cannotCreateHere = !!formData.engagement_id && createAccess.ready && !createAccess.can('testcase_create');
    // Every setFormData call on this page is a user edit (no effect writes
    // the form), so it also marks the form dirty for the leave-page guard.
    const [isDirty, setIsDirty] = useState(false);
    const setFormData: typeof setFormDataRaw = (update) => {
        setIsDirty(true);
        setFormDataRaw(update);
    };
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const { navigateWithGuard } = useNavigationGuard(isDirty, confirm);

    const handleChange = (field: string, value: unknown) => {
        setFormData(prev => ({ ...prev, [field]: value }));
    };

    const applyTemplate = async (template: PickerTemplate) => {
        if (template) {
            setTemplateId(template.id);
            setTemplateNotes({ title: template.title, notes: template.internal_notes });
            let text: TemplateTextFields = {
                title: template.title, description: template.description,
                steps: template.steps, expected_result: template.expected_result,
            };
            setVarsResolvedFor(null);
            if (formData.engagement_id && Object.values(text).some(hasTemplateTokens)) {
                const resolved = await resolveVars(text, formData.engagement_id);
                if (resolved) text = { ...text, ...resolved };
            }
            setFormData(prev => ({
                ...prev,
                title: text.title || '',
                category: template.category ?? '', // always set on a test-case template
                description: text.description || '',
                steps: text.steps || '',
                expected_result: text.expected_result || '',
                attack_technique_ids: (template.attack_technique_ids?.length ?? 0) > 0
                    ? template.attack_technique_ids
                    : prev.attack_technique_ids,
            }));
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
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();

        if (!formData.engagement_id) {
            toast.error('Please select an engagement');
            return;
        }

        // Made from a template: fill in variables still in the text when the
        // engagement changed since the last resolve (or none ran).
        let text: TemplateTextFields = {
            title: formData.title, description: formData.description,
            steps: formData.steps, expected_result: formData.expected_result,
        };
        if (templateId && varsResolvedFor !== formData.engagement_id) {
            const pending = Object.fromEntries(
                Object.entries(text).filter(([, v]) => hasTemplateTokens(v))) as TemplateTextFields;
            if (Object.keys(pending).length) {
                const resolved = await resolveVars(pending, formData.engagement_id);
                if (!resolved) return;
                text = { ...text, ...resolved };
                setFormData(prev => ({ ...prev, ...Object.fromEntries(Object.entries(resolved).map(([k, v]) => [k, v ?? ''])) }));
            }
        }

        try {
            const submitData = {
                ...formData,
                title: text.title || '',
                description: text.description || '',
                steps: text.steps || '',
                expected_result: text.expected_result || '',
                parent_id: formData.parent_id || null,
                tag_ids: formData.tag_ids || [],
                attack_technique_ids: formData.attack_technique_ids || [],
                template_id: templateId,
            };
            const newTC = await createTestCase.mutateAsync(submitData);
            router.push(`/testcases/${newTC.id}?engagementId=${formData.engagement_id}&tab=testcases`);
        } catch (error) {
            console.error('Failed to create test case:', error);
            toast.error(apiErrorMessage(error, 'Failed to create test case'));
        }
    };

    return (
        <DashboardLayout>
            <ConfirmDialog />
            <div className="flex flex-col min-h-full">
            {/* ── Sticky page header ── */}
            <div className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800/50">
                <div className="flex items-center justify-between px-6 pt-5 pb-4">
                <div className="flex items-center gap-4 min-w-0">
                    <Button aria-label="Back" variant="ghost" size="icon" onClick={() => {
                        const backPath = engagementIdParam
                            ? `/engagements/${engagementIdParam}?tab=testcases`
                            : '/testcases';
                        navigateWithGuard(backPath);
                    }} className="text-slate-400 hover:text-white hover:bg-slate-800">
                        <ArrowLeft className="h-5 w-5" />
                    </Button>
                    <div className="min-w-0">
                        <h1 className="text-2xl font-bold text-white tracking-tight">
                            {parentTestCase ? 'New Sub-Test Case' : 'New Test Case'}
                        </h1>
                        <div className="text-slate-400 text-sm mt-0.5 truncate">
                            {parentTestCase ? (
                                <span className="flex items-center gap-1.5">
                                    <CornerDownRight className="h-3.5 w-3.5" />
                                    Under: <span className="text-primary font-medium">{parentTestCase.title}</span>
                                </span>
                            ) : (
                                'Define a security test to be performed'
                            )}
                        </div>
                    </div>
                </div>

                <div className="flex items-center gap-3">
                    <Button
                        variant="outline"
                        onClick={() => setTemplateOpen(true)}
                        className="bg-slate-900/50 border-slate-800 text-slate-300 hover:bg-slate-800 hover:text-white"
                    >
                        <BookOpen className="h-4 w-4 mr-2" />
                        Use Template...
                    </Button>
                    <TemplatePickerDialog
                        open={templateOpen}
                        onOpenChange={setTemplateOpen}
                        resource="testcase"
                        onSelect={applyTemplate}
                        title="Select Test Case Template"
                        description="Search and select a template to populate test case fields."
                    />
                </div>
                </div>
            </div>
            <div className="p-6 space-y-6 w-full">
                <TemplateNotesCallout notes={templateNotes?.notes} templateTitle={templateNotes?.title} />
                <form onSubmit={handleSubmit} className="grid gap-6 lg:grid-cols-4">
                    <div className="lg:col-span-3">
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader>
                                <CardTitle className="text-white">Definition</CardTitle>
                            </CardHeader>
                            <CardContent className="space-y-6">
                                <div className="space-y-2">
                                    <Label htmlFor="engagement_id" className="text-slate-200">Engagement *</Label>
                                    <Select
                                        value={formData.engagement_id}
                                        onValueChange={(val) => handleChange('engagement_id', val)}
                                        disabled={!!engagementIdParam}
                                    >
                                        <SelectTrigger id="engagement_id" className="bg-slate-800/50 border-slate-700 text-white">
                                            <SelectValue placeholder="Select an engagement..." />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                            {isLoadingEngagements ? (
                                                <PageLoader size="md" className="p-2" />
                                            ) : (
                                                engagements.map((eng) => (
                                                    <SelectItem key={eng.id} value={eng.id}>{eng.name}</SelectItem>
                                                ))
                                            )}
                                        </SelectContent>
                                    </Select>
                                </div>

                                <div className="space-y-2">
                                    <Label htmlFor="title" className="text-slate-200">Title *</Label>
                                    <Input
                                        id="title"
                                        value={formData.title}
                                        onChange={(e) => handleChange('title', e.target.value)}
                                        placeholder="e.g., SQL Injection on Login Page"
                                        required
                                        className="bg-slate-800/50 border-slate-700 text-white"
                                    />
                                </div>

                                <div className="space-y-2">
                                    <Label htmlFor="category" className="text-slate-200">Category *</Label>
                                    <Select value={categorySelect.value} onValueChange={(val) => handleChange('category', val)}>
                                        <SelectTrigger id="category" className="bg-slate-800/50 border-slate-700 text-white">
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                            {categorySelect.options.map((name) => <SelectItem key={name} value={name}>{name}</SelectItem>)}
                                        </SelectContent>
                                    </Select>
                                </div>

                                <div className="space-y-4">
                                    <Label htmlFor="description" className="text-slate-200">Description *</Label>
                                    <MarkdownEditor
                                        value={formData.description}
                                        onChange={(val) => handleChange('description', val)}
                                        placeholder="Goal of this test case..."
                                        minHeight="250px"
                                        fieldContext={{ resourceType: 'testcase', fieldName: 'Description', entityContext: buildTestcaseContext(formData), draft: { resourceType: 'testcase', field: 'description', recordContext: buildTestcaseDraftContext(formData, 'description') } }} engagementId={formData.engagement_id}
                                    />
                                </div>

                                <div className="space-y-4">
                                    <Label htmlFor="steps" className="text-slate-200">Execution Steps</Label>
                                    <MarkdownEditor
                                        value={formData.steps}
                                        onChange={(val) => handleChange('steps', val)}
                                        placeholder="1. Navigate to /login\n2. Enter ' OR 1=1 -- in the username field..."
                                        minHeight="350px"
                                        fieldContext={{ resourceType: 'testcase', fieldName: 'Execution Steps', entityContext: buildTestcaseContext(formData), draft: { resourceType: 'testcase', field: 'steps', recordContext: buildTestcaseDraftContext(formData, 'steps') } }} engagementId={formData.engagement_id}
                                    />
                                </div>

                                <div className="space-y-4">
                                    <Label htmlFor="expected_result" className="text-slate-200">Expected Result</Label>
                                    <MarkdownEditor
                                        value={formData.expected_result}
                                        onChange={(val) => handleChange('expected_result', val)}
                                        placeholder="The application should reject the input..."
                                        minHeight="200px"
                                        fieldContext={{ resourceType: 'testcase', fieldName: 'Expected Result', entityContext: buildTestcaseContext(formData), draft: { resourceType: 'testcase', field: 'expected_result', recordContext: buildTestcaseDraftContext(formData, 'expected_result') } }} engagementId={formData.engagement_id}
                                    />
                                </div>

                                <div className="flex justify-end gap-3 pt-4">
                                    <Button type="button" variant="outline" onClick={() => {
                                        const backPath = engagementIdParam
                                            ? `/engagements/${engagementIdParam}?tab=testcases`
                                            : '/testcases';
                                        navigateWithGuard(backPath);
                                    }} className="border-slate-700 text-slate-300">
                                        Cancel
                                    </Button>
                                    {cannotCreateHere && (
                                        <span className="text-xs text-muted-foreground">You need testcase_create on this engagement.</span>
                                    )}
                                    <Button type="submit" disabled={cannotCreateHere || createTestCase.isPending} className="bg-primary hover:bg-primary/90 text-white">
                                        {createTestCase.isPending ? <Spinner className="mr-2" /> : <Save className="h-4 w-4 mr-2" />}
                                        Create Test Case
                                    </Button>
                                </div>
                            </CardContent>
                        </Card>
                    </div>

                    {/* Sidebar with Tags */}
                    {/* The whole column pins, not the first card — a `sticky`
                        Tags card with ATT&CK below it stayed put while its
                        siblings scrolled up and painted over it. Matches the
                        sidebar on testcases/[id]/edit. */}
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

                        <CustomFieldsForm
                            entity="testcase"
                            value={formData.custom_fields}
                            onChange={(cf) => setFormData(prev => ({ ...prev, custom_fields: cf }))}
                        />
                    </div>
                </form>
            </div>
            </div>
        </DashboardLayout>
    );
}
