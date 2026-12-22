'use client';

import { useState, useCallback, useEffect, useMemo, useRef } from 'react';
import { useSearchParams } from 'next/navigation';
import { apiErrorMessage } from '@/lib/api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import {
    FileText, Download, AlertTriangle, CheckCircle, LayoutTemplate, Palette, Package, Network,
    Eye, EyeOff, Paperclip, X, Archive, ShieldAlert, FileType2, Lock, Stamp,
    FileSpreadsheet, Hash, Cpu, Layers,
} from 'lucide-react';
import { cn, pluralize, formatBytes } from '@/lib/utils';
import { useGenerateReport, useReportPreflight, useSaveReportToEngagement, type GenerateReportResult, type PdfEngine, type ReportFormat, type ReportPreflight } from '@/lib/hooks/use-reports';
import Link from 'next/link';
import { useReportDocxTemplates } from '@/lib/hooks/use-report-docx-templates';
import { usePermission, useEngagementViewGate } from '@/lib/hooks/use-permissions';
import { useEngagementReports } from '@/lib/hooks/use-engagement-reports';
import { suggestReportIdentity } from '@/lib/report-identity';
import { useCollaboration } from '@/lib/hooks/use-collaboration';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import { useReportThemes } from '@/lib/hooks/use-report-themes';
import { useMarkingProfiles } from '@/lib/hooks/use-marking-profiles';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { toast } from 'sonner';
import { useFindings } from '@/lib/hooks/use-findings';
import { useTestCases } from '@/lib/hooks/use-testcases';
import { useCleanupArtifacts } from '@/lib/hooks/use-cleanup-artifacts';
import dynamic from 'next/dynamic';
import { downloadBlob } from '@/lib/download';
import { Spinner, PageLoader } from '@/components/ui/spinner';
import { Skeleton } from '@/components/ui/skeleton';
import { formatTime } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { EngagementReportsPanel } from '@/components/engagements/engagement-reports';
import type { EngagementReport } from '@/lib/hooks/use-engagement-reports';
import type { ReportConfiguration } from '@/lib/hooks/use-reports';
import { ReportLayoutBuilder } from '@/components/reports/report-layout-builder';
import { ReportItemPicker } from '@/components/reports/report-item-picker';
import { useReportLayoutEditor } from '@/components/reports/use-report-layout-editor';
import { ReportBundlePicker, ReportJobPanel, type MissingLayout } from '@/components/reports/report-job-panel';
import {
    downloadReportJobFile, fetchReportJobFile, useCreateReportJob, useDeleteReportJob, useReportJobs,
    type ReportJobFile, type ReportJobRequest,
} from '@/lib/hooks/use-report-jobs';
import {
    BUNDLE_EXTRAS, DEFAULT_BUNDLE_CHOICES, buildBundle, effectiveExtras, isActive, isJobFormat,
    releaseForeground, showInForeground, type BundleChoices, type BundleExtraKey,
} from '@/lib/report-jobs';
import { useReportLayoutTemplates } from '@/lib/hooks/use-report-layout-templates';
import { useImportLayoutFromTemplate } from '@/lib/hooks/use-report-layouts';
import { isAxiosError } from 'axios';

const AttackGraph = dynamic(
    () => import('@/components/engagements/attack-graph').then(m => ({ default: m.AttackGraph })),
    { ssr: false, loading: () => <PageLoader size="lg" /> }
);

// The Word-template picker's "no explicit template" choice (the server's default).
const DOCX_DEFAULT = '_default';

// ═══════════════════════════════════════════════════════════════════
// Main Reporting Tab
// ═══════════════════════════════════════════════════════════════════
interface ReportingTabProps {
    engagementId: string;
    engagementName: string;
}

export function ReportingTab({ engagementId, engagementName }: ReportingTabProps) {
    // ── Permissions & collaboration ──
    const canGenerateReport = usePermission(engagementId, 'report_generate');
    const { activeUsers } = useCollaboration({ resourceType: 'report', resourceId: engagementId });

    // ── Report generation ──
    const [format, setFormat] = useState<ReportFormat>('pdf');
    // Word template: the user's pick, else the newest one linked to this
    // engagement's client (the list puts those first), else the server's
    // default (the default template, or the built-in starter).
    const [docxChoice, setDocxChoice] = useState<string | null>(null);
    const { data: docxTemplates = [] } = useReportDocxTemplates({ engagement_id: engagementId }, format === 'docx');
    const docxTemplateId = docxChoice ?? docxTemplates.find(t => t.client_linked)?.id ?? DOCX_DEFAULT;
    const [isGenerating, setIsGenerating] = useState(false);
    const [lastGenerated, setLastGenerated] = useState<string | null>(null);
    const [includeEvidence, setIncludeEvidence] = useState(true);
    // Draft copy (watermark / banner): on until the version to be issued.
    const [draft, setDraft] = useState(true);
    // PDF only, optional. Sent with the generate request, never saved.
    const [pdfPassword, setPdfPassword] = useState('');
    const [showPdfPassword, setShowPdfPassword] = useState(false);
    // PDF only, while both engines exist: null = the site default (the new
    // engine unless an administrator switched back); 'reportlab' = Classic,
    // the per-generation fallback.
    const [pdfEngine, setPdfEngine] = useState<PdfEngine | null>(null);
    const pdfPasswordError = pdfPassword && !/^[\x20-\x7e]{1,32}$/.test(pdfPassword)
        ? (pdfPassword.length > 32 ? 'At most 32 characters.' : 'Letters, digits, punctuation and spaces only (no accented letters).')
        : null;
    const generateReport = useGenerateReport();
    const saveToEngagement = useSaveReportToEngagement();

    // ── Render jobs: Generate queues a job (built in the background, one
    // render at a time across the server); the JSON exports stay synchronous.
    const createJob = useCreateReportJob();
    const deleteJob = useDeleteReportJob();
    const { data: myJobs } = useReportJobs(canGenerateReport);
    const [jobId, setJobId] = useState<string | null>(null);
    // The job's request, when it was started here (its settings are saved
    // with the previewed file), and whether to open the preview when done.
    const jobConfigs = useRef(new Map<string, ReportConfiguration>());
    const previewWhenDone = useRef<string | null>(null);
    const job = useMemo(() => {
        const mine = (myJobs ?? []).filter(j => j.engagement_id === engagementId);
        return (jobId ? mine.find(j => j.id === jobId) : mine[0]) ?? null;
    }, [myJobs, jobId, engagementId]);
    const jobActive = !!job && isActive(job);
    // "Several files": the full report plus an executive brief, the findings
    // spreadsheet and an attestation letter, from one click.
    const canSaveEvidence = usePermission(engagementId, 'evidence_create');
    const [several, setSeveral] = useState(false);
    const [bundleChoices, setBundleChoices] = useState<BundleChoices>(DEFAULT_BUNDLE_CHOICES);
    const [bundleZip, setBundleZip] = useState(true);
    const [bundleSave, setBundleSave] = useState(false);
    const [bundlePin, setBundlePin] = useState(false);
    const [creatingLayout, setCreatingLayout] = useState<BundleExtraKey | null>(null);
    const { data: layoutTemplates = [] } = useReportLayoutTemplates();
    const importLayout = useImportLayoutFromTemplate();
    // The format the open preview shows (the format select may have moved on).
    const [previewFormat, setPreviewFormat] = useState<ReportFormat>('pdf');

    // ── Report preview state ──
    const [previewOpen, setPreviewOpen] = useState(false);
    const [previewResult, setPreviewResult] = useState<GenerateReportResult | null>(null);
    const [previewBlobUrl, setPreviewBlobUrl] = useState<string | null>(null);
    const [isSaving, setIsSaving] = useState(false);
    // The request the previewed report was made with, saved with it so it
    // can be regenerated with the same settings.
    const [previewConfig, setPreviewConfig] = useState<ReportConfiguration | null>(null);
    const [pinOnSave, setPinOnSave] = useState(false);
    // This preview is already saved (a second click would save a duplicate).
    const [savedPreview, setSavedPreview] = useState(false);
    const generatorRef = useRef<HTMLDivElement>(null);
    const builderRef = useRef<HTMLDivElement>(null);

    // ── Report Themes ──
    const { data: themes = [] } = useReportThemes();
    const [selectedThemeId, setSelectedThemeId] = useState<string | null>(null);

    // ── Marking Profiles ──
    const { data: markingProfiles = [] } = useMarkingProfiles();
    const { data: engagement } = useEngagement(engagementId);
    const engagementHasMarking = !!engagement?.marking_profile_id;

    // ── Reference / version (per report; the theme's are only the fallback) ──
    // null = not typed: the suggestion (the last report's reference, its
    // version bumped once issued, else the engagement's reference).
    const canViewReports = useEngagementViewGate(engagementId, 'evidence_view');
    const { data: engagementReports } = useEngagementReports(engagementId, canViewReports);
    const suggestedIdentity = useMemo(
        () => suggestReportIdentity(engagementReports, engagement?.report_reference),
        [engagementReports, engagement?.report_reference]);
    const [reportReference, setReportReference] = useState<string | null>(null);
    const [reportVersion, setReportVersion] = useState<string | null>(null);
    const referenceValue = reportReference ?? suggestedIdentity.reference;
    const versionValue = reportVersion ?? suggestedIdentity.version;
    // null = inherit (engagement's profile, else default). '_off' = no marking.
    const [selectedMarkingProfileId, setSelectedMarkingProfileId] = useState<string | null>(null);

    // Auto-select default theme
    useEffect(() => {
        if (themes.length > 0 && !selectedThemeId) {
            const defaultTheme = themes.find(t => t.is_default);
            if (defaultTheme) setSelectedThemeId(defaultTheme.id);
        }
    }, [themes, selectedThemeId]);

    // ── The open layout (the builder edits it; the generator reads it) ──
    const searchParams = useSearchParams();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const layoutEditor = useReportLayoutEditor(engagementId, {
        confirm, focusSectionId: searchParams?.get('sectionId') || null,
        // A layout made from a template that names a theme: generate with it.
        onImported: (layout) => {
            const themeId = layout.settings?.default_theme_id;
            if (themeId && themes.some(t => t.id === themeId)) setSelectedThemeId(themeId);
        },
    });
    const { selectedLayoutId, layoutName, sections, isDirty, layouts } = layoutEditor;
    const templateNames = useMemo(() => Object.fromEntries(layoutTemplates.filter(t => t.slug).map(t => [t.slug!, t.name])),
        [layoutTemplates]);
    const bundleExtras = useMemo(() => effectiveExtras(bundleChoices, layouts, templateNames, selectedLayoutId),
        [bundleChoices, layouts, templateNames, selectedLayoutId]);
    const missingLayouts: MissingLayout[] = BUNDLE_EXTRAS.filter(e => e.slug && !bundleExtras[e.key].layoutId)
        .map(e => ({ key: e.key, templateId: layoutTemplates.find(t => t.slug === e.slug)?.id ?? null }));
    const bundleCount = 1 + BUNDLE_EXTRAS.filter(e => bundleExtras[e.key].on && bundleExtras[e.key].layoutId).length;
    const handleCreateBundleLayout = async (key: BundleExtraKey, templateId: string) => {
        setCreatingLayout(key);
        try {
            const made = await importLayout.mutateAsync({ engagementId, templateId });
            setBundleChoices(c => ({ ...c, [key]: { ...c[key], layoutId: made.id } }));
            toast.success(`Layout “${made.name}” created from the starting layout`);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Could not create the layout'));
        } finally {
            setCreatingLayout(null);
        }
    };

    // ── Temporary item selection (not saved in layout) ──
    const { data: allFindings = [] } = useFindings({ engagement_id: engagementId });
    const { data: allTestCases = [] } = useTestCases(engagementId);
    const { data: allCleanup = [] } = useCleanupArtifacts(engagementId);
    const [selectedFindingIds, setSelectedFindingIds] = useState<Set<string> | null>(null); // null = all
    const [selectedTestcaseIds, setSelectedTestcaseIds] = useState<Set<string> | null>(null);
    const [selectedCleanupIds, setSelectedCleanupIds] = useState<Set<string> | null>(null);
    const preflightFindingIds = useMemo(() => (selectedFindingIds ? Array.from(selectedFindingIds).sort() : undefined), [selectedFindingIds]);
    const preflight = useReportPreflight(engagementId, selectedLayoutId, preflightFindingIds, canGenerateReport,
        format === 'pdf' ? pdfEngine ?? undefined : undefined, format);
    // Blocks the chosen format leaves out (shown under the format, not as warnings).
    const blockNotes = (preflight.data?.warnings ?? []).filter(w => w.kind === 'block_unsupported');
    // The engine used when none is chosen, and whether the server forces one
    // (PDF_ENGINE_FORCE: then the choice changes nothing).
    const pdfEngineDefault: PdfEngine = preflight.data?.pdf_engine_default ?? 'weasyprint';
    const pdfEngineForced = !!preflight.data?.pdf_engine_forced;

    // Clean up blob URL on unmount or when preview closes
    const cleanupPreview = useCallback(() => {
        if (previewBlobUrl) {
            window.URL.revokeObjectURL(previewBlobUrl);
            setPreviewBlobUrl(null);
        }
    }, [previewBlobUrl]);

    const handleGenerateReport = async () => {
        if (!selectedLayoutId) {
            toast.error('Please select a report layout first');
            return;
        }
        // The server builds the report from the *saved* layout, so unsaved
        // edits in the builder would silently be left out of it.
        if (isDirty) {
            const save = await confirm({
                title: 'Save layout changes first?',
                description: 'Reports are built from the saved layout, so your unsaved changes to this layout would not be in it. Save them and generate?',
                confirmLabel: 'Save & generate',
            });
            if (!save || !(await layoutEditor.save())) return;
        }
        const config: ReportConfiguration = {
            engagement_id: engagementId,
            layout_id: selectedLayoutId,
            report_format: format,
            exclude_severities: [],
            theme_id: selectedThemeId || undefined,
            marking_profile_id: selectedMarkingProfileId || undefined,
            include_evidence: (format === 'json_zip' || format === 'json_layout_zip') ? includeEvidence : undefined,
            finding_ids: selectedFindingIds ? Array.from(selectedFindingIds) : undefined,
            testcase_ids: selectedTestcaseIds ? Array.from(selectedTestcaseIds) : undefined,
            cleanup_ids: selectedCleanupIds ? Array.from(selectedCleanupIds) : undefined,
            docx_template_id: format === 'docx' && docxTemplateId !== DOCX_DEFAULT ? docxTemplateId : undefined,
            reference: referenceValue.trim() || undefined,
            version: versionValue.trim() || undefined,
            draft,
            pdf_password: format === 'pdf' && pdfPassword ? pdfPassword : undefined,
            pdf_engine: format === 'pdf' && pdfEngine ? pdfEngine : undefined,
        };
        if (!isJobFormat(format)) return generateNow(config);
        const request: ReportJobRequest = { ...config };
        if (several) {
            const { items, skipped } = buildBundle({ layoutId: selectedLayoutId, format, extras: bundleExtras });
            request.bundle = items;
            request.zip = bundleZip && items.length > 1;
            request.save_to_engagement = canSaveEvidence && bundleSave;
            request.pin = request.save_to_engagement && bundlePin;
            // The password protects the PDF files among them.
            if (pdfPassword && items.some(i => (i.report_format ?? format) === 'pdf')) request.pdf_password = pdfPassword;
            if (skipped.length) toast.warning(`Left out: ${skipped.join(', ')} (no layout in this engagement)`);
        }
        setIsGenerating(true);
        try {
            const created = await createJob.mutateAsync(request);
            jobConfigs.current.set(created.id, config);
            previewWhenDone.current = several ? null : created.id;
            setJobId(created.id);
        } catch (error) {
            // Jobs need Redis: without it, one file is still made the old way.
            if (!several && isAxiosError(error) && error.response?.status === 503) {
                setIsGenerating(false);
                return generateNow(config);
            }
            toast.error(apiErrorMessage(error, 'Could not start the report job'));
        } finally {
            setIsGenerating(false);
        }
    };

    /** The synchronous path (POST /reports/generate): the JSON exports, and
     *  any report when jobs are unavailable. */
    const generateNow = async (config: ReportConfiguration) => {
        setIsGenerating(true);
        try {
            const result = await generateReport.mutateAsync(config);
            setPreviewConfig(config);
            setSavedPreview(false);
            setLastGenerated(formatTime(new Date()));

            if (result.markingWarnings && result.markingWarnings > 0) {
                toast.warning(`${result.markingWarnings} ${pluralize(result.markingWarnings, 'portion')} ${result.markingWarnings === 1 ? 'is' : 'are'} using the inherited default classification`, {
                    description: 'Marking profile enforcement is set to WARN. Mark them explicitly to silence this.',
                });
            }
            if (result.reportWarning) toast.warning(result.reportWarning);

            openPreview(result, config.report_format);
        } catch (error) {
            const fallback = 'Failed to generate report. Please check if findings exist.';
            let msg = fallback;
            try {
                // responseType is 'blob', so an error body arrives as a Blob.
                const data = (error as { response?: { data?: unknown } } | null)?.response?.data;
                let parsed: unknown = data;
                if (data instanceof Blob) {
                    parsed = JSON.parse(await data.text());
                }
                // Synthesize an axios-shaped error so apiErrorMessage can
                // flatten either a string detail or a Pydantic 422 array.
                msg = apiErrorMessage({ response: { data: parsed } }, fallback);
            } catch { /* keep the default message */ }
            toast.error(msg);
        } finally {
            setIsGenerating(false);
        }
    };

    const openPreview = (result: GenerateReportResult, fmt: ReportFormat) => {
        setPreviewFormat(fmt);
        setPreviewResult(result);
        cleanupPreview();
        setPreviewBlobUrl(window.URL.createObjectURL(result.blob));
        setPreviewOpen(true);
    };

    /** A job's file in the preview dialog (Download and Save work as for any
     *  generated report; Save records the job's settings when it was started here). */
    const previewJobFile = async (file: ReportJobFile, jobIdOf: string) => {
        try {
            const blob = await fetchReportJobFile(file);
            setPreviewConfig(jobConfigs.current.get(jobIdOf) ?? null);
            setSavedPreview(!!file.saved_report_id);
            openPreview({ blob, filename: file.filename, mimeType: file.media_type,
                markingWarnings: file.marking_warnings, reportWarning: file.warning ?? undefined },
                (file.report_format ?? 'pdf'));
        } catch (err) {
            toast.error(getErrorMessage(err, 'Could not fetch the report'));
        }
    };

    // The job this tab shows is announced here (not by the app-wide watcher).
    useEffect(() => {
        if (!job) return;
        showInForeground(job.id);
        return () => releaseForeground(job.id);
    }, [job]);

    // A one-file job started here: open the preview when it is ready.
    useEffect(() => {
        if (!job || previewWhenDone.current !== job.id || isActive(job)) return;
        previewWhenDone.current = null;
        if (job.state === 'failed') { toast.error(job.error ?? 'The report could not be built'); return; }
        if (job.state !== 'done') return;
        setLastGenerated(formatTime(new Date()));
        const file = job.files.find(f => f.kind === 'report');
        if (!file) return;
        if (file.marking_warnings > 0) {
            toast.warning(`${file.marking_warnings} ${pluralize(file.marking_warnings, 'portion')} ${file.marking_warnings === 1 ? 'is' : 'are'} using the inherited default classification`, {
                description: 'Marking profile enforcement is set to WARN. Mark them explicitly to silence this.',
            });
        }
        if (file.warning) toast.warning(file.warning);
        void previewJobFile(file, job.id);
        // previewJobFile reads refs and setters only.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [job]);

    const handleDownloadJobFile = (file: ReportJobFile) => {
        downloadReportJobFile(file).catch(err => toast.error(getErrorMessage(err, 'Download failed')));
    };

    const handlePreviewDownload = () => {
        if (previewResult) {
            downloadBlob(previewResult.blob, previewResult.filename);
            toast.success('Report downloaded');
        }
    };

    const handleSaveToEngagement = async () => {
        if (!previewResult) return;
        setIsSaving(true);
        try {
            await saveToEngagement.mutateAsync({
                blob: previewResult.blob,
                filename: previewResult.filename,
                engagementId,
                settings: previewConfig ?? undefined,
                pin: pinOnSave,
            });
            toast.success(pinOnSave ? 'Report saved and pinned as the current report' : 'Report saved to the engagement', {
                description: 'It is listed with this engagement’s reports above and stored in Evidence.',
            });
            setPinOnSave(false);
            setSavedPreview(true);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to save report to engagement'));
        } finally {
            setIsSaving(false);
        }
    };

    // "Regenerate with the same settings": fill the generator (and the item
    // pickers) from a saved report's request, then bring the generator into view.
    const handleRegenerate = async (r: EngagementReport) => {
        const st = r.settings;
        if (!st) return;
        const layoutGone = !layouts.some(l => l.id === st.layout_id);
        if (!layoutGone && st.layout_id !== selectedLayoutId) {
            if (isDirty) {
                const discard = await confirm({
                    title: 'Switch layout?',
                    description: 'This report was made from another layout. Switching discards your unsaved changes to the open layout.',
                    confirmLabel: 'Switch layout',
                    variant: 'destructive',
                });
                if (!discard) return;
            }
            layoutEditor.loadLayout(st.layout_id);
        }
        setFormat(st.report_format);
        setSelectedThemeId(st.theme_id ?? null);
        setSelectedMarkingProfileId(st.marking_profile_id ?? null);
        setDocxChoice(st.docx_template_id ?? DOCX_DEFAULT);
        setReportReference(st.reference ?? r.reference ?? '');
        setReportVersion(st.version ?? r.version ?? '');
        // Reports saved before the draft option count as drafts (the default).
        setDraft(st.draft ?? true);
        // The engine the report asked for: an explicit Classic stays Classic,
        // the default (or a report saved before the choice existed) the default.
        setPdfEngine(st.pdf_engine_requested ?? null);
        if (st.include_evidence !== undefined && st.include_evidence !== null) setIncludeEvidence(st.include_evidence);
        setSelectedFindingIds(st.finding_ids ? new Set(st.finding_ids) : null);
        setSelectedTestcaseIds(st.testcase_ids ? new Set(st.testcase_ids) : null);
        setSelectedCleanupIds(st.cleanup_ids ? new Set(st.cleanup_ids) : null);
        // After the menu has closed (it returns focus to its trigger) and the
        // layout has rendered.
        setTimeout(() => generatorRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 400);
        if (layoutGone) toast.warning('The layout this report used no longer exists: pick one, the other settings are filled in.');
        else toast.success('Generator filled with the report’s settings', { description: 'Check them and press Generate & Preview.' });
    };

    const handleClosePreview = () => {
        setPreviewOpen(false);
        cleanupPreview();
        setPreviewResult(null);
        setPreviewConfig(null);
        setPinOnSave(false);
        setSavedPreview(false);
    };

    return (
        <div className="space-y-6">
            <Tabs defaultValue="report" className="space-y-4">
                <SubTabsList>
                    <SubTabsTrigger value="report" tone="cyan" icon={LayoutTemplate}>Report</SubTabsTrigger>
                    <SubTabsTrigger value="graph" tone="cyan" icon={Network}>Attack Graph</SubTabsTrigger>
                </SubTabsList>

            {/* ─── Attack Graph (its own sub-tab, mounted only when open) ─── */}
            <TabsContent value="graph" className="mt-0">
                <AttackGraph engagementId={engagementId} />
            </TabsContent>

            <TabsContent value="report" className="mt-0 space-y-6">
            {/* ─── Current report + previous reports ─── */}
            <EngagementReportsPanel
                engagementId={engagementId}
                canEdit={canGenerateReport}
                onRegenerate={canGenerateReport ? handleRegenerate : undefined}
                onSelectLayout={(id) => {
                    if (id === selectedLayoutId) return;
                    if (isDirty) { toast.warning('Save or discard your layout changes first'); return; }
                    layoutEditor.loadLayout(id);
                }}
            />

            {/* ─── Report Builder ─── */}
            <ReportLayoutBuilder
                ref={builderRef}
                engagementId={engagementId}
                editor={layoutEditor}
                canEdit={canGenerateReport}
                confirm={confirm}
                activeUsers={activeUsers}
                themeId={selectedThemeId}
                markingProfileId={selectedMarkingProfileId}
                renderItemPicker={(kind) => kind === 'findings'
                    ? <ReportItemPicker kind={kind} items={allFindings} selectedIds={selectedFindingIds} onChange={setSelectedFindingIds} />
                    : kind === 'testcases'
                        ? <ReportItemPicker kind={kind} items={allTestCases} selectedIds={selectedTestcaseIds} onChange={setSelectedTestcaseIds} />
                        : <ReportItemPicker kind={kind} items={allCleanup} selectedIds={selectedCleanupIds} onChange={setSelectedCleanupIds} />}
            />

            {/* ─── Report Generation (existing) ─── */}
            <div ref={generatorRef} className="grid gap-6 md:grid-cols-3 scroll-mt-24">
                <Card className="md:col-span-2 border-slate-800 bg-slate-900/40 backdrop-blur-md overflow-hidden relative">
                    <div className="absolute top-0 right-0 w-64 h-64 bg-primary/5 rounded-full blur-3xl -mr-32 -mt-32" />
                    <CardHeader>
                        <div className="flex items-center gap-3">
                            <div className="p-2 rounded-lg bg-primary/10 border border-primary/20">
                                <FileText className="h-5 w-5 text-primary" />
                            </div>
                            <div>
                                <CardTitle className="text-xl font-bold text-white">Generate Report</CardTitle>
                                <CardDescription className="text-slate-400">Configure and download your assessment report</CardDescription>
                            </div>
                        </div>
                    </CardHeader>
                    <CardContent className="space-y-6 relative">
                        <div className="space-y-2">
                            <label className="text-sm font-medium text-slate-300">Report Format</label>
                            <Select value={format} onValueChange={(v) => setFormat(v as typeof format)}>
                                <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-11">
                                    <SelectValue placeholder="Select format" />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    <SelectItem value="pdf" className="focus:bg-primary/20 focus:text-primary">PDF Document (.pdf)</SelectItem>
                                    <SelectItem value="markdown" className="focus:bg-primary/20 focus:text-primary">Markdown File (.md)</SelectItem>
                                    <SelectItem value="html" className="focus:bg-primary/20 focus:text-primary">HTML Document (.html)</SelectItem>
                                    <SelectItem value="docx" className="focus:bg-primary/20 focus:text-primary">Word Document (.docx)</SelectItem>
                                    <SelectItem value="xlsx" className="focus:bg-primary/20 focus:text-primary">Findings Spreadsheet (.xlsx)</SelectItem>
                                    <SelectItem value="json_zip" className="focus:bg-primary/20 focus:text-primary">
                                        JSON Export (.zip)
                                    </SelectItem>
                                    <SelectItem value="json_layout_zip" className="focus:bg-primary/20 focus:text-primary">
                                        JSON Export with Layout (.zip)
                                    </SelectItem>
                                </SelectContent>
                            </Select>
                            <p className="text-xs text-slate-500">
                                {format === 'json_zip'
                                    ? 'Exports engagement data as JSON with evidence attachments in a ZIP archive'
                                    : format === 'json_layout_zip'
                                    ? 'Same as JSON Export, plus the selected layout (section order and custom text content) so consumers can render the report in the same structure as the PDF/Markdown formats'
                                    : format === 'docx'
                                    ? 'An editable Word document built from a Word template (Templates → Word Templates)'
                                    : format === 'xlsx'
                                    ? 'One row per finding the report includes (same selection, order and numbers), for remediation teams'
                                    : 'PDF is recommended for final delivery'}
                            </p>
                            {blockNotes.length > 0 && (
                                <div role="note" aria-label="Blocks this format leaves out"
                                    className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 space-y-1">
                                    <p className="text-xs font-medium text-amber-400 flex items-center gap-1.5">
                                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                                        {blockNotes.length} {pluralize(blockNotes.length, 'block')} of this layout {blockNotes.length === 1 ? 'is' : 'are'} left out of this format
                                    </p>
                                    <ul className="space-y-0.5 text-xs text-slate-400">
                                        {blockNotes.map((w, i) => (
                                            <li key={`${w.section_id ?? ''}-${i}`}>
                                                {w.section_id ? (
                                                    <button type="button" className="text-left hover:text-white hover:underline"
                                                        onClick={() => {
                                                            if (layoutEditor.openSection(w.section_id!)) builderRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                                                        }}>{w.message}</button>
                                                ) : w.message}
                                            </li>
                                        ))}
                                    </ul>
                                    {isDirty && <p className="text-[11px] text-amber-400/80">Checked against the saved layout.</p>}
                                </div>
                            )}
                        </div>

                        {format === 'docx' && (
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
                                    <FileType2 className="h-3.5 w-3.5 text-primary" /> Word Template
                                </label>
                                <Select value={docxTemplateId} onValueChange={setDocxChoice}>
                                    <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-11">
                                        <SelectValue placeholder="Default template" />
                                    </SelectTrigger>
                                    <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                        <SelectItem value={DOCX_DEFAULT} className="focus:bg-primary/20 focus:text-primary">
                                            {docxTemplates.find(t => t.is_default)
                                                ? `Default (${docxTemplates.find(t => t.is_default)?.name})`
                                                : 'Default (built-in starter)'}
                                        </SelectItem>
                                        {docxTemplates.map(t => (
                                            <SelectItem key={t.id} value={t.id} className="focus:bg-primary/20 focus:text-primary">
                                                <span className="flex items-center gap-2">
                                                    {t.name}
                                                    {t.client_linked && <span className="text-[10px] text-primary">{t.client_name ?? 'client'}</span>}
                                                    {t.validation_status === 'warning' && <AlertTriangle className="h-3 w-3 text-amber-400" aria-label="Has validation warnings" />}
                                                </span>
                                            </SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                                <p className="text-xs text-slate-500">
                                    Templates linked to this engagement&apos;s client are listed first. The theme still supplies the title and severity colours.
                                </p>
                            </div>
                        )}

                        {(format === 'json_zip' || format === 'json_layout_zip') && (
                            <div className="flex items-center gap-3 p-3 rounded-lg bg-slate-950/30 border border-slate-800/50">
                                <label className="flex items-center gap-2.5 cursor-pointer group">
                                    <div className="relative">
                                        <input
                                            type="checkbox"
                                            checked={includeEvidence}
                                            onChange={e => setIncludeEvidence(e.target.checked)}
                                            className="peer sr-only"
                                        />
                                        <div className="w-9 h-5 rounded-full bg-slate-700 peer-checked:bg-primary transition-colors" />
                                        <div className="absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white shadow-sm peer-checked:translate-x-4 transition-transform" />
                                    </div>
                                    <div>
                                        <span className="text-sm font-medium text-slate-300 group-hover:text-white transition-colors flex items-center gap-1.5">
                                            <Package className="h-3.5 w-3.5 text-primary" />
                                            Include Evidence Files
                                        </span>
                                        <p className="text-xs text-slate-500">Bundle evidence files marked for report inclusion</p>
                                    </div>
                                </label>
                            </div>
                        )}

                        {(format === 'pdf' || format === 'html' || format === 'docx') && (
                            <div className="flex items-start gap-3 p-3 rounded-lg bg-slate-950/30 border border-slate-800/50">
                                <Switch id="report-draft" checked={draft} onCheckedChange={setDraft} className="mt-0.5" />
                                <div>
                                    <Label htmlFor="report-draft" className="text-sm font-medium text-slate-300 flex items-center gap-1.5 cursor-pointer">
                                        <Stamp className="h-3.5 w-3.5 text-primary" /> Draft (watermark)
                                    </Label>
                                    <p className="text-xs text-slate-500 mt-0.5">
                                        {format === 'pdf' ? 'A diagonal DRAFT watermark on every page.' : 'A DRAFT banner at the top of the report.'} Turn off for the version you&apos;ll issue.
                                    </p>
                                </div>
                            </div>
                        )}

                        {format === 'pdf' && (
                            <div className="space-y-2">
                                <label htmlFor="report-pdf-engine" className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
                                    <Cpu className="h-3.5 w-3.5 text-primary" /> PDF Engine
                                </label>
                                <Select
                                    value={pdfEngineForced ? pdfEngineDefault : (pdfEngine ?? pdfEngineDefault)}
                                    onValueChange={(v) => setPdfEngine(v === pdfEngineDefault ? null : v as PdfEngine)}
                                    disabled={pdfEngineForced}
                                >
                                    <SelectTrigger id="report-pdf-engine" aria-describedby="report-pdf-engine-help" className="bg-slate-950/50 border-slate-800 text-white h-11">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                        <SelectItem value="weasyprint" className="focus:bg-primary/20 focus:text-primary">
                                            {pdfEngineDefault === 'weasyprint' ? 'New (default)' : 'New'}
                                        </SelectItem>
                                        <SelectItem value="reportlab" className="focus:bg-primary/20 focus:text-primary">
                                            {pdfEngineDefault === 'reportlab' ? 'Classic (default)' : 'Classic (fallback)'}
                                        </SelectItem>
                                    </SelectContent>
                                </Select>
                                <p id="report-pdf-engine-help" className="text-xs text-slate-500">
                                    {pdfEngineForced
                                        ? `The server is set to build every PDF with the ${pdfEngineDefault === 'weasyprint' ? 'new' : 'Classic'} engine.`
                                        : 'Classic is the previous engine, kept for one release in case the new one gets something wrong.'}
                                </p>
                            </div>
                        )}

                        {format === 'pdf' && (
                            <div className="space-y-2">
                                <label htmlFor="report-pdf-password" className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
                                    <Lock className="h-3.5 w-3.5 text-primary" /> PDF Password
                                </label>
                                <div className="relative">
                                    <Input
                                        id="report-pdf-password"
                                        type={showPdfPassword ? 'text' : 'password'}
                                        value={pdfPassword}
                                        onChange={e => setPdfPassword(e.target.value)}
                                        autoComplete="new-password"
                                        maxLength={64}
                                        placeholder="No password"
                                        aria-invalid={!!pdfPasswordError}
                                        aria-describedby="report-pdf-password-help"
                                        className="bg-slate-950/50 border-slate-800 text-white h-11 pr-11"
                                    />
                                    <Button
                                        type="button"
                                        variant="ghost"
                                        size="icon"
                                        onClick={() => setShowPdfPassword(v => !v)}
                                        aria-label={showPdfPassword ? 'Hide password' : 'Show password'}
                                        aria-pressed={showPdfPassword}
                                        className="absolute right-1 top-1/2 -translate-y-1/2 h-9 w-9 text-slate-400 hover:text-white"
                                    >
                                        {showPdfPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                                    </Button>
                                </div>
                                <p id="report-pdf-password-help" className={cn('text-xs', pdfPasswordError ? 'text-red-400' : 'text-slate-500')}>
                                    {pdfPasswordError ?? 'Needed to open the file. It is not stored: the saved report only records that it is protected, so send the password separately.'}
                                </p>
                            </div>
                        )}

                        {!(format === 'json_zip' || format === 'json_layout_zip') && (
                            <div className="grid gap-4 sm:grid-cols-[1fr_9rem]">
                                <div className="space-y-2">
                                    <label htmlFor="report-reference" className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
                                        <Hash className="h-3.5 w-3.5 text-primary" /> Reference
                                    </label>
                                    <Input id="report-reference" value={referenceValue} maxLength={120}
                                        onChange={e => setReportReference(e.target.value)}
                                        placeholder={themes.find(t => t.id === selectedThemeId)?.report_reference || 'e.g. RT-2026-014'}
                                        className="bg-slate-950/50 border-slate-800 text-white h-11" />
                                </div>
                                <div className="space-y-2">
                                    <label htmlFor="report-version" className="text-sm font-medium text-slate-300 flex items-center gap-1.5">Version</label>
                                    <Input id="report-version" value={versionValue} maxLength={40}
                                        onChange={e => setReportVersion(e.target.value)}
                                        placeholder={themes.find(t => t.id === selectedThemeId)?.report_version || 'e.g. 1.0'}
                                        className="bg-slate-950/50 border-slate-800 text-white h-11" />
                                </div>
                                <p className="text-xs text-slate-500 sm:col-span-2">
                                    Printed on the cover and in the file name. Prefilled from this engagement&apos;s last report (its version raised once it was issued); left blank, the theme&apos;s applies.
                                </p>
                            </div>
                        )}

                        <div className="space-y-2">
                            <label className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
                                <Palette className="h-3.5 w-3.5 text-primary" /> Report Theme
                            </label>
                            <Select value={selectedThemeId || '_none'} onValueChange={(v) => setSelectedThemeId(v === '_none' ? null : v)}>
                                <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-11">
                                    <SelectValue placeholder="No theme (defaults)" />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    <SelectItem value="_none" className="focus:bg-primary/20 focus:text-primary">No theme (defaults)</SelectItem>
                                    {themes.map(t => (
                                        <SelectItem key={t.id} value={t.id} className="focus:bg-primary/20 focus:text-primary">
                                            <span className="flex items-center gap-2">
                                                <span className="inline-block w-3 h-3 rounded-full border border-slate-700" style={{ backgroundColor: t.primary_color }} />
                                                {t.name}
                                            </span>
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                            <p className="text-xs text-slate-500">Controls colors, fonts, logo, and page settings</p>
                        </div>

                        {engagementHasMarking && (
                        <div className="space-y-2">
                            <label className="text-sm font-medium text-slate-300 flex items-center gap-1.5">
                                <ShieldAlert className="h-3.5 w-3.5 text-red-400" /> Classification Marking
                            </label>
                            <Select value={selectedMarkingProfileId || '_inherit'} onValueChange={(v) => setSelectedMarkingProfileId(v === '_inherit' ? null : v)}>
                                <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-11">
                                    <SelectValue placeholder="Inherit from engagement" />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    <SelectItem value="_inherit" className="focus:bg-red-500/20 focus:text-red-400">Inherit from engagement</SelectItem>
                                    {markingProfiles.map(p => (
                                        <SelectItem key={p.id} value={p.id} className="focus:bg-red-500/20 focus:text-red-400">
                                            {p.name}{p.is_builtin ? ' (built-in)' : ''}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                            <p className="text-xs text-slate-500">Portion marking + banner. Marks only render where a classification level is set (engagement default or per item).</p>
                        </div>
                        )}

                        {selectedLayoutId ? (
                            <div className="bg-slate-950/30 rounded-xl p-4 border border-slate-800/50 space-y-2">
                                <p className="text-xs text-slate-400">
                                    <span className="font-medium text-slate-300">Layout:</span> {layoutName}
                                </p>
                                <p className="text-xs text-slate-500">
                                    {sections.length} {pluralize(sections.length, 'block')} will be printed in order
                                </p>
                            </div>
                        ) : (
                            <div className="bg-amber-500/5 rounded-xl p-4 border border-amber-500/20 flex items-center gap-2">
                                <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                                <p className="text-xs text-amber-400/80">Select or create a layout above to generate a report.</p>
                            </div>
                        )}

                        {/* One click, several files (render jobs) */}
                        {isJobFormat(format) && selectedLayoutId && (
                            <div className="space-y-3">
                                <label className="flex items-center justify-between gap-3 text-sm text-slate-300">
                                    <span>
                                        <span className="font-medium">Several files</span>
                                        <span className="block text-xs text-slate-500">The full report plus an executive brief, the findings spreadsheet and an attestation letter, in one go.</span>
                                    </span>
                                    <Switch checked={several} onCheckedChange={setSeveral} aria-label="Several files" />
                                </label>
                                {several && (
                                    <ReportBundlePicker
                                        format={format}
                                        layouts={layouts}
                                        choices={bundleChoices}
                                        effective={bundleExtras}
                                        onChange={(key, change) => setBundleChoices(c => ({ ...c, [key]: { ...c[key], ...change } }))}
                                        onCreate={handleCreateBundleLayout}
                                        creating={creatingLayout}
                                        zip={bundleZip} onZip={setBundleZip}
                                        save={bundleSave} onSave={setBundleSave}
                                        pin={bundlePin} onPin={setBundlePin}
                                        canSave={canSaveEvidence}
                                        missing={missingLayouts}
                                    />
                                )}
                            </div>
                        )}

                        <div className="flex items-center justify-between pt-4 border-t border-slate-800/50">
                            <div className="text-xs text-slate-500">
                                {lastGenerated && (
                                    <span className="flex items-center gap-1.5">
                                        <CheckCircle className="h-3 w-3 text-emerald-500" />
                                        Last generated at {lastGenerated}
                                    </span>
                                )}
                            </div>
                            <Button
                                onClick={handleGenerateReport}
                                disabled={isGenerating || jobActive || !canGenerateReport || !selectedLayoutId || (format === 'pdf' && !!pdfPasswordError)}
                                {...(format === 'pdf' ? track('report.generate.pdf') : format === 'html' ? track('report.generate.html') : format === 'markdown' ? track('report.generate.markdown') : format === 'docx' ? track('report.generate.docx') : format === 'xlsx' ? track('report.generate.xlsx') : format === 'json_zip' || format === 'json_layout_zip' ? track('report.generate.json') : {})}
                                className={cn(
                                    'bg-primary hover:bg-primary/90 text-white min-w-[160px] h-11 rounded-lg transition-all duration-300 shadow-lg shadow-primary/20',
                                    (!canGenerateReport || !selectedLayoutId) && 'opacity-50 cursor-not-allowed',
                                )}
                            >
                                {isGenerating || jobActive ? (
                                    <><Spinner className="mr-2" /> Generating…</>
                                ) : several && isJobFormat(format) ? (
                                    <><Layers className="h-4 w-4 mr-2" /> Generate {bundleCount} files</>
                                ) : (
                                    <><Eye className="h-4 w-4 mr-2" /> Generate &amp; Preview</>
                                )}
                            </Button>
                        </div>

                        {job && (
                            <ReportJobPanel
                                job={job}
                                busy={deleteJob.isPending}
                                onCancel={() => deleteJob.mutate(job.id, { onError: (e) => toast.error(getErrorMessage(e, 'Could not cancel the job')) })}
                                onClear={() => deleteJob.mutate(job.id, {
                                    onSuccess: () => setJobId(null),
                                    onError: (e) => toast.error(getErrorMessage(e, 'Could not delete the files')),
                                })}
                                onDownload={handleDownloadJobFile}
                                onPreview={job.items.length === 1 ? (file) => previewJobFile(file, job.id) : undefined}
                            />
                        )}
                    </CardContent>
                </Card>

                {/* Pre-flight: computed from what the report will hold */}
                <PreflightCard
                    data={selectedLayoutId ? preflight.data : undefined}
                    loading={!!selectedLayoutId && preflight.isLoading}
                    failed={preflight.isError}
                    isDirty={isDirty}
                    engagementId={engagementId}
                    onOpenSection={(sectionId) => {
                        if (!layoutEditor.openSection(sectionId)) return;
                        builderRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                    }}
                />
            </div>

            </TabsContent>
            </Tabs>

            <ConfirmDialog />

            {/* ─── Report Preview Dialog ─── */}
            <Dialog open={previewOpen} onOpenChange={(open) => { if (!open) handleClosePreview(); }}>
                <DialogContent className="max-w-5xl max-h-[90vh] flex flex-col">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Eye className="h-5 w-5 text-primary" /> Report Preview
                        </DialogTitle>
                        <DialogDescription asChild>
                            <div className="text-sm text-slate-400 flex items-center gap-3">
                            {previewResult && (
                                <>
                                    <span className="font-medium text-slate-300">{previewResult.filename}</span>
                                    <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-400">
                                        {formatBytes(previewResult.blob.size)}
                                    </Badge>
                                    <Badge variant="outline" className={cn(
                                        'text-[10px]',
                                        previewFormat === 'pdf' ? 'border-red-500/30 text-red-400' :
                                        previewFormat === 'markdown' ? 'border-blue-500/30 text-blue-400' :
                                        previewFormat === 'html' ? 'border-emerald-500/30 text-emerald-400' :
                                        previewFormat === 'docx' ? 'border-sky-500/30 text-sky-400' :
                                        previewFormat === 'xlsx' ? 'border-lime-500/30 text-lime-400' :
                                        'border-amber-500/30 text-amber-400'
                                    )}>
                                        {previewFormat === 'pdf' ? 'PDF' : previewFormat === 'markdown' ? 'Markdown' : previewFormat === 'html' ? 'HTML' : previewFormat === 'docx' ? 'Word' : previewFormat === 'xlsx' ? 'Spreadsheet' : previewFormat === 'json_layout_zip' ? 'JSON+Layout ZIP' : 'JSON ZIP'}
                                    </Badge>
                                    {lastGenerated && (
                                        <span className="text-[10px] text-slate-500 flex items-center gap-1">
                                            <CheckCircle className="h-3 w-3 text-emerald-500" />
                                            Generated at {lastGenerated}
                                        </span>
                                    )}
                                </>
                            )}
                            </div>
                        </DialogDescription>
                    </DialogHeader>

                    {/* A protected PDF previews as itself: the viewer asks for the password,
                        and what is downloaded or saved is this same file. */}
                    {previewConfig?.report_format === 'pdf' && previewConfig.pdf_password && (
                        <div role="note" className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-300">
                            <Lock className="h-3.5 w-3.5 shrink-0" />
                            This PDF is password-protected: the preview asks for the password you set. Download and Save keep the protection.
                        </div>
                    )}
                    {previewConfig && previewConfig.draft !== false && ['pdf', 'html', 'docx'].includes(previewConfig.report_format) && (
                        <div role="note" className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-950/40 px-3 py-2 text-xs text-slate-400">
                            <Stamp className="h-3.5 w-3.5 shrink-0" />
                            Draft copy (watermarked). Generate with Draft off for the version you&apos;ll issue.
                        </div>
                    )}

                    {/* Preview Area */}
                    <div className="flex-1 min-h-0 rounded-lg border border-slate-800 bg-slate-950/50 overflow-hidden">
                        {(previewFormat === 'pdf' || previewFormat === 'html') && previewBlobUrl ? (
                            <iframe
                                src={previewBlobUrl}
                                className="w-full h-full min-h-[60vh]"
                                title="Report Preview"
                                // The interactive HTML report is a self-contained app: allow its
                                // own scripts to run, but withhold allow-same-origin so it stays a
                                // null origin (no app-origin access). Author markdown is rebuilt
                                // from an allowlist server-side, and the file carries its own CSP
                                // that pins its one script by hash and blocks every network load,
                                // so authored content can neither run nor phone home here.
                                sandbox={previewFormat === 'html' ? 'allow-scripts' : undefined}
                            />
                        ) : previewFormat === 'markdown' && previewResult ? (
                            <MarkdownReportPreview blob={previewResult.blob} />
                        ) : previewFormat === 'docx' && previewResult ? (
                            <div className="flex items-center justify-center h-full min-h-[300px]">
                                <div className="text-center space-y-4">
                                    <div className="p-4 rounded-2xl bg-sky-500/10 border border-sky-500/20 inline-block">
                                        <FileType2 className="h-12 w-12 text-sky-400" />
                                    </div>
                                    <div>
                                        <p className="text-lg font-bold text-white">Word Document</p>
                                        <p className="text-sm text-slate-400 mt-1">
                                            {previewResult.filename} · {formatBytes(previewResult.blob.size)}
                                        </p>
                                        <p className="text-xs text-slate-500 mt-2 max-w-sm">
                                            Word documents can&apos;t be previewed here. Download it, or save it to the engagement.
                                            Word asks to update fields on opening so the table of contents fills in.
                                        </p>
                                    </div>
                                </div>
                            </div>
                        ) : previewFormat === 'xlsx' && previewResult ? (
                            <div className="flex items-center justify-center h-full min-h-[300px]">
                                <div className="text-center space-y-4">
                                    <div className="p-4 rounded-2xl bg-lime-500/10 border border-lime-500/20 inline-block">
                                        <FileSpreadsheet className="h-12 w-12 text-lime-400" />
                                    </div>
                                    <div>
                                        <p className="text-lg font-bold text-white">Findings Spreadsheet</p>
                                        <p className="text-sm text-slate-400 mt-1">
                                            {previewResult.filename} · {formatBytes(previewResult.blob.size)}
                                        </p>
                                        <p className="text-xs text-slate-500 mt-2 max-w-sm">
                                            One row per finding in the report. Spreadsheets can&apos;t be previewed here: download it, or save it to the engagement.
                                        </p>
                                    </div>
                                </div>
                            </div>
                        ) : (previewFormat === 'json_zip' || previewFormat === 'json_layout_zip') && previewResult ? (
                            <div className="flex items-center justify-center h-full min-h-[300px]">
                                <div className="text-center space-y-4">
                                    <div className="p-4 rounded-2xl bg-amber-500/10 border border-amber-500/20 inline-block">
                                        <Archive className="h-12 w-12 text-amber-400" />
                                    </div>
                                    <div>
                                        <p className="text-lg font-bold text-white">JSON Export Archive</p>
                                        <p className="text-sm text-slate-400 mt-1">
                                            {previewResult.filename} · {formatBytes(previewResult.blob.size)}
                                        </p>
                                        <p className="text-xs text-slate-500 mt-2 max-w-sm">
                                            ZIP archive containing engagement data as JSON with evidence attachments.
                                            Download or save to engagement to access the contents.
                                        </p>
                                    </div>
                                </div>
                            </div>
                        ) : (
                            <div className="flex items-center justify-center h-full min-h-[300px]">
                                <Spinner size="xl" className="text-slate-500" />
                            </div>
                        )}
                    </div>

                    {/* Action Buttons */}
                    <DialogFooter className="flex items-center justify-between sm:justify-between gap-2 pt-2">
                        <Button
                            variant="ghost"
                            onClick={handleClosePreview}
                            className="text-slate-400 hover:text-white"
                        >
                            <X className="h-4 w-4 mr-1.5" /> Close
                        </Button>
                        <div className="flex flex-wrap items-center justify-end gap-2">
                            {canGenerateReport && !savedPreview && (
                                <label className="flex items-center gap-2 text-xs text-slate-400 mr-1" title="Make it the engagement's current report even when newer ones are saved">
                                    <Switch checked={pinOnSave} onCheckedChange={setPinOnSave} />
                                    Pin as current
                                </label>
                            )}
                            <Button
                                variant="outline"
                                onClick={handleSaveToEngagement}
                                disabled={isSaving || savedPreview}
                                className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                            >
                                {isSaving ? (
                                    <Spinner />
                                ) : savedPreview ? (
                                    <CheckCircle className="h-4 w-4 text-emerald-500" />
                                ) : (
                                    <Paperclip className="h-4 w-4" />
                                )}
                                {savedPreview ? 'Saved' : 'Save to Engagement'}
                            </Button>
                            <Button type="submit"
                                onClick={handlePreviewDownload}
                                className="bg-primary hover:bg-primary/90 text-white gap-1.5 shadow-lg shadow-primary/20"
                            >
                                <Download className="h-4 w-4" /> Download
                            </Button>
                        </div>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div >
    );
}

const Separator = ({ className }: { className?: string }) => (
    <div className={cn("h-px w-full", className)} />
);


/** How many pre-flight warnings show before "N more". */
const PREFLIGHT_SHOWN = 8;

/** The Reporting tab's pre-flight check: which findings the report will hold
 *  (by status) and what is left out, then cheap content warnings, each linked
 *  to the record. Computed by POST /reports/preflight from the saved layout
 *  and the current finding selection, with the same rules as generation. */
function PreflightCard({ data, loading, failed, isDirty, engagementId, onOpenSection }: {
    data?: ReportPreflight;
    loading: boolean;
    failed: boolean;
    isDirty: boolean;
    engagementId: string;
    onOpenSection: (sectionId: string) => void;
}) {
    const [showAll, setShowAll] = useState(false);
    // Block notes are shown under the format choice instead.
    const warnings = (data?.warnings ?? []).filter(w => w.kind !== 'block_unsupported');
    const shown = showAll ? warnings : warnings.slice(0, PREFLIGHT_SHOWN);
    const leftOut = data
        ? data.excluded_by_status.reduce((n, x) => n + x.count, 0) + data.excluded_by_selection + data.excluded_by_layout
        : 0;
    return (
        <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-md border-l-4 border-l-amber-500/40">
            <CardHeader>
                <CardTitle className="text-sm font-bold text-amber-500 uppercase tracking-tight flex items-center gap-2">
                    <AlertTriangle className="h-4 w-4" /> Pre-flight Check
                </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
                {!data && !loading && !failed && (
                    <p className="text-slate-400">Select a layout to see what the report will hold.</p>
                )}
                {loading && <div className="space-y-2"><Skeleton className="h-4 w-3/4" /><Skeleton className="h-4 w-1/2" /><Skeleton className="h-4 w-2/3" /></div>}
                {failed && !data && <p className="text-red-400">Couldn’t run the pre-flight check.</p>}
                {data && (
                    <>
                        {isDirty && (
                            <p className="text-amber-400/80">Checks the saved layout. Save your changes to check them too.</p>
                        )}
                        {data.has_findings_section ? (
                        <div className="space-y-1.5">
                            <p className="text-slate-300">
                                <span className="font-semibold text-white">{data.included}</span> {pluralize(data.included, 'finding')} will be included
                            </p>
                            {data.included_by_status.length > 0 && (
                                <ul className="space-y-0.5 text-slate-400">
                                    {data.included_by_status.map(x => (
                                        <li key={x.status} className="flex justify-between gap-2"><span>{x.label}</span><span className="tabular-nums">{x.count}</span></li>
                                    ))}
                                </ul>
                            )}
                        </div>
                        ) : (
                        <div className="space-y-1.5">
                            <p className="text-slate-300">
                                <span className="font-semibold text-white">{data.counted ?? 0}</span> {pluralize(data.counted ?? 0, 'finding')} will be counted
                            </p>
                            {!!data.counted_by_status?.length && (
                                <ul className="space-y-0.5 text-slate-400">
                                    {data.counted_by_status.map(x => (
                                        <li key={x.status} className="flex justify-between gap-2"><span>{x.label}</span><span className="tabular-nums">{x.count}</span></li>
                                    ))}
                                </ul>
                            )}
                            <p className="text-slate-400">
                                This layout has no Findings summary or Finding details block: key facts, the risk overview and counts in text give numbers only. No finding title, asset or evidence is printed, and issuing it fixes no finding numbers.
                            </p>
                        </div>
                        )}
                        {data.numbers_fixed && data.included > 0 && (
                            <p className="text-slate-400" title="A finding keeps the number from the first issued report that held it. Findings are still listed most severe first, so numbers can read out of order.">
                                <span className="font-semibold text-slate-200">{data.numbers_permanent ?? 0}</span> {pluralize(data.numbers_permanent ?? 0, 'finding')} {(data.numbers_permanent ?? 0) === 1 ? 'has a' : 'have'} permanent {pluralize(data.numbers_permanent ?? 0, 'number')}
                                {(data.numbers_new ?? 0) > 0 && (<>
                                    ; <span className="font-semibold text-slate-200">{data.numbers_new}</span> new {pluralize(data.numbers_new ?? 0, 'finding')} will get{' '}
                                    <span className="font-mono text-slate-200">{data.numbers_new_first}{data.numbers_new_last !== data.numbers_new_first ? `–${data.numbers_new_last}` : ''}</span>
                                </>)}
                                .
                            </p>
                        )}
                        {leftOut > 0 && (
                            <div className="space-y-1.5">
                                <p className="text-slate-300">
                                    <span className="font-semibold text-white">{leftOut}</span> left out
                                </p>
                                <ul className="space-y-0.5 text-slate-400">
                                    {data.excluded_by_status.map(x => (
                                        <li key={x.status} className="flex justify-between gap-2"><span>{x.label}</span><span className="tabular-nums">{x.count}</span></li>
                                    ))}
                                    {data.excluded_by_selection > 0 && (
                                        <li className="flex justify-between gap-2"><span>Not selected</span><span className="tabular-nums">{data.excluded_by_selection}</span></li>
                                    )}
                                    {data.excluded_by_layout > 0 && (
                                        <li className="flex justify-between gap-2"><span>No finding block</span><span className="tabular-nums">{data.excluded_by_layout}</span></li>
                                    )}
                                </ul>
                            </div>
                        )}
                        <Separator className="bg-slate-800/50" />
                        {warnings.length === 0 ? (
                            <p className="flex items-start gap-2 text-slate-400">
                                <CheckCircle className="h-3 w-3 text-emerald-500 mt-0.5 shrink-0" />
                                No placeholder text, and every included finding has a description and a remediation; Critical and High ones have evidence.
                            </p>
                        ) : (
                            <div className="space-y-2">
                                <h5 className="text-[10px] font-bold text-slate-500 uppercase">{warnings.length} {pluralize(warnings.length, 'warning')}</h5>
                                <ul className="space-y-1.5">
                                    {shown.map((w, i) => (
                                        <li key={`${w.kind}-${w.finding_id ?? w.section_id ?? ''}-${i}`} className="flex items-start gap-2 text-slate-400">
                                            <AlertTriangle className="h-3 w-3 text-amber-500 mt-0.5 shrink-0" />
                                            {w.finding_id ? (
                                                <Link href={`/findings/${w.finding_id}?engagementId=${engagementId}&tab=reporting`} className="hover:text-white hover:underline">
                                                    {w.message}
                                                </Link>
                                            ) : w.section_id ? (
                                                <button type="button" onClick={() => onOpenSection(w.section_id!)} className="text-left hover:text-white hover:underline">
                                                    {w.message}
                                                </button>
                                            ) : <span>{w.message}</span>}
                                        </li>
                                    ))}
                                </ul>
                                {warnings.length > PREFLIGHT_SHOWN && (
                                    <button type="button" onClick={() => setShowAll(v => !v)} className="text-slate-500 hover:text-white">
                                        {showAll ? 'Show fewer' : `Show ${warnings.length - PREFLIGHT_SHOWN} more`}
                                    </button>
                                )}
                            </div>
                        )}
                    </>
                )}
            </CardContent>
        </Card>
    );
}


// ── Markdown Preview Component ──────────────────────────────────
// Reads the blob as text and renders it in a styled scrollable container.
// Uses a simple HTML conversion approach (no external dependency).
function MarkdownReportPreview({ blob }: { blob: Blob }) {
    const [content, setContent] = useState<string>('');

    useEffect(() => {
        blob.text().then(setContent);
    }, [blob]);

    if (!content) {
        return (
            <div className="flex items-center justify-center h-full min-h-[300px]">
                <Spinner size="xl" className="text-slate-500" />
            </div>
        );
    }

    return (
        <div className="overflow-auto max-h-[60vh] p-6">
            <pre className="whitespace-pre-wrap font-mono text-sm text-slate-300 leading-relaxed">
                {content}
            </pre>
        </div>
    );
}
