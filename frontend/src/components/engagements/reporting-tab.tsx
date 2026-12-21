'use client';

import type { EditorChangeMeta } from '@/components/ui/tiptap-editor';
import { useState, useCallback, useEffect, useMemo, useRef, Fragment } from 'react';
import { useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiErrorMessage } from '@/lib/api';
import {
    DndContext,
    closestCenter,
    KeyboardSensor,
    PointerSensor,
    useSensor,
    useSensors,
    DragEndEvent,
} from '@dnd-kit/core';
import {
    arrayMove,
    SortableContext,
    sortableKeyboardCoordinates,
    useSortable,
    verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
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
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
    DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
    FileText, Download, AlertTriangle, CheckCircle, Plus, GripVertical, Trash2, Save, Import, Upload, Search,
    ClipboardList, Type, ChevronDown, LayoutTemplate, Palette, Sparkles, Package, Network, Maximize2,
    Minimize2, Eye, EyeOff, Paperclip, X, Archive, ShieldAlert, MessageSquare, FileType2, Lock, Stamp,
    FileSpreadsheet, Hash, Cpu,
} from 'lucide-react';
import { cn, pluralize, formatBytes } from '@/lib/utils';
import { useGenerateReport, useReportPreflight, useSaveReportToEngagement, type GenerateReportResult, type PdfEngine, type ReportFormat, type ReportPreflight } from '@/lib/hooks/use-reports';
import Link from 'next/link';
import { useReportDocxTemplates } from '@/lib/hooks/use-report-docx-templates';
import { usePermission, useEngagementViewGate } from '@/lib/hooks/use-permissions';
import { useEngagementReports } from '@/lib/hooks/use-engagement-reports';
import { suggestReportIdentity } from '@/lib/report-identity';
import { useCollaboration } from '@/lib/hooks/use-collaboration';
import { PresenceIndicator } from '@/components/collaboration/presence-indicator';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { SubTabsList, SubTabsTrigger } from '@/components/ui/sub-tabs';
import {
    useReportLayouts,
    useCreateReportLayout,
    useUpdateReportLayout,
    useDeleteReportLayout,
    useImportLayoutFromTemplate,
} from '@/lib/hooks/use-report-layouts';
import { useReportLayoutTemplates, useCreateReportLayoutTemplate } from '@/lib/hooks/use-report-layout-templates';
import { useReportThemes } from '@/lib/hooks/use-report-themes';
import { useMarkingProfiles } from '@/lib/hooks/use-marking-profiles';
import { useEngagement } from '@/lib/hooks/use-engagements';
import { EntityClassificationField } from '@/components/marking/entity-classification-field';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { SectionType, type EditorFieldContext, type ReportLayout } from '@/lib/types';
import { type LocalSection, toSectionPayload, toTemplateSectionPayload, adoptSavedSectionIds } from '@/lib/report-sections';
import { isAxiosError } from 'axios';
import { toast } from 'sonner';
import { useFindings } from '@/lib/hooks/use-findings';
import { useTestCases } from '@/lib/hooks/use-testcases';
import { useCleanupArtifacts } from '@/lib/hooks/use-cleanup-artifacts';
import { Checkbox } from '@/components/ui/checkbox';
import dynamic from 'next/dynamic';
import { SEVERITY_BADGE } from '@/lib/severity';
import { useThreads, type Thread } from '@/lib/hooks/use-discussions';
import { useAuthStore } from '@/stores/auth-store';
import { AnnotationSurface, type AnnotationSurfaceHandle } from '@/components/discussions/annotation-surface';
import { ReportSectionThreads } from '@/components/engagements/report-section-threads';
import { downloadBlob } from '@/lib/download';
import { cleanupStatusStyle } from '@/lib/cleanup-status';
import { Spinner, PageLoader } from '@/components/ui/spinner';
import { Skeleton } from '@/components/ui/skeleton';
import { submitOnEnter } from '@/lib/submit-on-enter';
import { formatTime } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { activate } from '@/lib/a11y';
import { QueryError } from '@/components/ui/query-error';
import { EngagementReportsPanel } from '@/components/engagements/engagement-reports';
import type { EngagementReport } from '@/lib/hooks/use-engagement-reports';
import type { ReportConfiguration } from '@/lib/hooks/use-reports';

const TiptapEditor = dynamic(() => import('@/components/ui/tiptap-editor'), { ssr: false });
const AttackGraph = dynamic(
    () => import('@/components/engagements/attack-graph').then(m => ({ default: m.AttackGraph })),
    { ssr: false, loading: () => <PageLoader size="lg" /> }
);

/** A finding, test case or cleanup artifact as the report's item pickers read it. */
interface ReportPickItem {
    id: string;
    title: string;
    category?: string | null;
    severity?: string;
    status?: string;
}

// The Word-template picker's "no explicit template" choice (the server's default).
const DOCX_DEFAULT = '_default';

function newLocalId() {
    return 'local_' + Math.random().toString(36).slice(2, 10);
}

// Shared type → label / color / icon meta for section cards.
function sectionTypeMeta(t: SectionType) {
    if (t === SectionType.TEXT) return { label: 'Text', color: 'bg-blue-500/10 text-blue-400 border-blue-500/20', icon: <Type className="h-3.5 w-3.5" /> };
    if (t === SectionType.FINDINGS) return { label: 'Findings', color: 'bg-amber-500/10 text-amber-400 border-amber-500/20', icon: <Search className="h-3.5 w-3.5" /> };
    if (t === SectionType.TESTCASES) return { label: 'Test Cases', color: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20', icon: <ClipboardList className="h-3.5 w-3.5" /> };
    return { label: 'Cleanup', color: 'bg-lime-500/10 text-lime-400 border-lime-500/20', icon: <Sparkles className="h-3.5 w-3.5" /> };
}

// ── Hover-to-insert zone between expanded section cards ──
function InsertZone({ at, onAdd, disabled }: {
    at: number;
    onAdd: (type: SectionType, at: number) => void;
    disabled?: boolean;
}) {
    if (disabled) return <div className="h-3" />;
    return (
        <div className="group relative h-6">
            <div className="absolute inset-x-0 top-1/2 -translate-y-1/2 h-px bg-primary/0 group-hover:bg-primary/40 transition-colors" />
            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <button aria-label="Add a section here"
                        className="absolute left-0 top-1/2 -translate-y-1/2 h-5 w-5 rounded-full bg-slate-800 border border-slate-700 text-slate-400 opacity-0 group-hover:opacity-100 hover:bg-primary/20 hover:text-primary hover:border-primary/40 flex items-center justify-center transition-all"
                        title="Add a section here"
                    >
                        <Plus className="h-3 w-3" />
                    </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="bg-slate-900 border-slate-800 text-slate-300">
                    <DropdownMenuItem onClick={() => onAdd(SectionType.TEXT, at)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><Type className="h-4 w-4 text-blue-400" /> Text Section</DropdownMenuItem>
                    <DropdownMenuSeparator className="bg-slate-800" />
                    <DropdownMenuItem onClick={() => onAdd(SectionType.FINDINGS, at)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><Search className="h-4 w-4 text-amber-400" /> Findings Placeholder</DropdownMenuItem>
                    <DropdownMenuItem onClick={() => onAdd(SectionType.TESTCASES, at)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><ClipboardList className="h-4 w-4 text-emerald-400" /> Test Cases Placeholder</DropdownMenuItem>
                    <DropdownMenuItem onClick={() => onAdd(SectionType.CLEANUP_ARTIFACTS, at)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><Sparkles className="h-4 w-4 text-lime-400" /> Cleanup Artifacts Placeholder</DropdownMenuItem>
                </DropdownMenuContent>
            </DropdownMenu>
        </div>
    );
}

// ── Expanded (full-editor) draggable section card ──
function ExpandedSectionCard({
    section, onDelete, disabled, collapsed, onToggleCollapse, openThreads = 0, children,
}: {
    section: LocalSection;
    openThreads?: number;
    onDelete: () => void;
    disabled?: boolean;
    collapsed?: boolean;
    onToggleCollapse: () => void;
    children: React.ReactNode;
}) {
    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: section.localId });
    const style = { transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.5 : 1 };
    const meta = sectionTypeMeta(section.section_type);
    return (
        <div ref={setNodeRef} style={style} className="rounded-lg border border-slate-800 bg-slate-950/30">
            <div className={cn('flex items-center gap-2 p-3', !collapsed && 'border-b border-slate-800/60')}>
                <button aria-label="Drag to reorder"
                    {...attributes}
                    {...listeners}
                    className="p-1 rounded hover:bg-slate-700/50 cursor-grab active:cursor-grabbing text-slate-500 hover:text-slate-300 touch-none"
                >
                    <GripVertical className="h-4 w-4" />
                </button>
                <button aria-label="Toggle section"
                    onClick={onToggleCollapse}
                    className="p-1 rounded hover:bg-slate-700/50 text-slate-400 hover:text-white"
                    title={collapsed ? 'Expand section' : 'Collapse section'}
                >
                    <ChevronDown className={cn('h-4 w-4 transition-transform', collapsed && '-rotate-90')} />
                </button>
                <p className="flex-1 min-w-0 text-sm font-medium text-white truncate cursor-pointer" onClick={onToggleCollapse}>{section.title || 'Untitled Section'}</p>
                {openThreads > 0 && (
                    <span className="flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300 shrink-0" title={`${openThreads} open review ${pluralize(openThreads, 'thread')}`}>
                        <MessageSquare className="h-3 w-3" /> {openThreads}
                    </span>
                )}
                <Badge variant="outline" className={cn('text-[10px] gap-1 shrink-0', meta.color)}>{meta.icon} {meta.label}</Badge>
                <Button aria-label="Delete"
                    variant="ghost" size="icon"
                    className="h-7 w-7 text-slate-500 hover:text-red-400 shrink-0"
                    onClick={onDelete} disabled={disabled}
                >
                    <Trash2 className="h-3.5 w-3.5" />
                </Button>
            </div>
            {!collapsed && <div className="p-4 space-y-4">{children}</div>}
        </div>
    );
}

// ── Sortable Section Card ──
function SortableSectionCard({
    section,
    isSelected,
    onClick,
    onDelete,
}: {
    section: LocalSection;
    isSelected: boolean;
    onClick: () => void;
    onDelete: () => void;
}) {
    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: section.localId });
    const style = {
        transform: CSS.Transform.toString(transform),
        transition,
        opacity: isDragging ? 0.5 : 1,
    };

    const typeLabel = section.section_type === SectionType.TEXT ? 'Text' : section.section_type === SectionType.FINDINGS ? 'Findings' : section.section_type === SectionType.TESTCASES ? 'Test Cases' : 'Cleanup';
    const typeColor = section.section_type === SectionType.TEXT
        ? 'bg-blue-500/10 text-blue-400 border-blue-500/20'
        : section.section_type === SectionType.FINDINGS
            ? 'bg-amber-500/10 text-amber-400 border-amber-500/20'
            : section.section_type === SectionType.TESTCASES
                ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                : 'bg-lime-500/10 text-lime-400 border-lime-500/20';
    const typeIcon = section.section_type === SectionType.TEXT
        ? <Type className="h-3.5 w-3.5" />
        : section.section_type === SectionType.FINDINGS
            ? <Search className="h-3.5 w-3.5" />
            : section.section_type === SectionType.TESTCASES
                ? <ClipboardList className="h-3.5 w-3.5" />
                : <Sparkles className="h-3.5 w-3.5" />;

    return (
        <div
            ref={setNodeRef}
            style={style}
            className={cn(
                'flex items-center gap-2 p-3 rounded-lg border transition-all cursor-pointer group',
                isSelected
                    ? 'border-primary/50 bg-primary/10 shadow-lg shadow-primary/5'
                    : 'border-slate-800 bg-slate-900/40 hover:border-slate-700 hover:bg-slate-800/40',
            )}
            onClick={onClick}
        >
            <button aria-label="Drag to reorder"
                {...attributes}
                {...listeners}
                className="p-1 rounded hover:bg-slate-700/50 cursor-grab active:cursor-grabbing text-slate-500 hover:text-slate-300 touch-none"
                onClick={e => e.stopPropagation()}
            >
                <GripVertical className="h-4 w-4" />
            </button>
            <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-white truncate">{section.title || 'Untitled Section'}</p>
            </div>
            <Badge variant="outline" className={cn('text-[10px] gap-1 shrink-0', typeColor)}>
                {typeIcon} {typeLabel}
            </Badge>
            <Button aria-label="Delete"
                variant="ghost"
                size="icon"
                className="h-7 w-7 text-slate-500 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-opacity shrink-0"
                onClick={e => { e.stopPropagation(); onDelete(); }}
            >
                <Trash2 className="h-3.5 w-3.5" />
            </Button>
        </div>
    );
}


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

    // ── Report layouts CRUD ──
    const { data: layouts = [], isLoading: layoutsLoading, isError: layoutsFailed, error: layoutsError, refetch: refetchLayouts } = useReportLayouts(engagementId);
    const createLayout = useCreateReportLayout();
    const updateLayout = useUpdateReportLayout();
    const deleteLayout = useDeleteReportLayout();
    const importFromTemplate = useImportLayoutFromTemplate();

    // ── Templates ──
    const { data: templates = [] } = useReportLayoutTemplates();
    const saveAsTemplate = useCreateReportLayoutTemplate();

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

    // ── Local state ──
    const [selectedLayoutId, setSelectedLayoutId] = useState<string | null>(null);
    const [layoutName, setLayoutName] = useState('');
    // updated_at of the layout as loaded: sent with Save so a stale copy
    // can't overwrite co-editors (the backend answers 409).
    const [layoutVersion, setLayoutVersion] = useState<string | null>(null);
    const [sections, setSections] = useState<LocalSection[]>([]);
    const [selectedSectionIdx, setSelectedSectionIdx] = useState<number | null>(null);
    const [expandedBuilder, setExpandedBuilder] = useState(false);
    const [collapsedSectionIds, setCollapsedSectionIds] = useState<Set<string>>(new Set());

    // ── Review threads on sections ──
    // One fetch + one socket for every section's threads; grouped client-side.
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
    // Annotation editors by section id, so a save can refresh drifted anchors.
    const surfaceRefs = useRef(new Map<string, AnnotationSurfaceHandle>());
    const [isDirty, setIsDirty] = useState(false);

    // ── Temporary item selection (not saved in layout) ──
    const { data: allFindings = [] } = useFindings({ engagement_id: engagementId });
    const { data: allTestCases = [] } = useTestCases(engagementId);
    const { data: allCleanup = [] } = useCleanupArtifacts(engagementId);
    const [selectedFindingIds, setSelectedFindingIds] = useState<Set<string> | null>(null); // null = all
    const [selectedTestcaseIds, setSelectedTestcaseIds] = useState<Set<string> | null>(null);
    const [selectedCleanupIds, setSelectedCleanupIds] = useState<Set<string> | null>(null);
    const preflightFindingIds = useMemo(() => (selectedFindingIds ? Array.from(selectedFindingIds).sort() : undefined), [selectedFindingIds]);
    const preflight = useReportPreflight(engagementId, selectedLayoutId, preflightFindingIds, canGenerateReport,
        format === 'pdf' ? pdfEngine ?? undefined : undefined);
    // The engine used when none is chosen, and whether the server forces one
    // (PDF_ENGINE_FORCE: then the choice changes nothing).
    const pdfEngineDefault: PdfEngine = preflight.data?.pdf_engine_default ?? 'weasyprint';
    const pdfEngineForced = !!preflight.data?.pdf_engine_forced;

    // ── Dialogs ──
    const [importDialogOpen, setImportDialogOpen] = useState(false);
    const [saveTemplateDialogOpen, setSaveTemplateDialogOpen] = useState(false);
    const [newLayoutDialogOpen, setNewLayoutDialogOpen] = useState(false);
    const [templateName, setTemplateName] = useState('');
    const [templateDescription, setTemplateDescription] = useState('');
    const [newLayoutName, setNewLayoutName] = useState('');

    const { confirm, ConfirmDialog } = useConfirmDialog();

    // ── DnD sensors ──
    const sensors = useSensors(
        useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
        useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
    );

    // ── Load layout into local state ──
    const applyLayout = useCallback((layout: ReportLayout) => {
        setSelectedLayoutId(layout.id);
        setLayoutVersion(layout.updated_at);
        setLayoutName(layout.name);
        setSections(
            layout.sections
                .sort((a, b) => a.sort_order - b.sort_order)
                .map(s => ({
                    localId: newLocalId(),
                    id: s.id,
                    section_type: s.section_type,
                    title: s.title,
                    content: s.content,
                    classification_level: s.classification_level ?? null,
                    classification_suffix: s.classification_suffix ?? null,
                    page_break_before: s.page_break_before ?? false,
                }))
        );
        setSelectedSectionIdx(null);
        setIsDirty(false);
    }, []);

    const loadLayout = useCallback((layoutId: string | null) => {
        if (!layoutId) {
            setSelectedLayoutId(null);
            setLayoutVersion(null);
            setLayoutName('');
            setSections([]);
            setSelectedSectionIdx(null);
            setIsDirty(false);
            return;
        }
        const layout = layouts.find(l => l.id === layoutId);
        if (layout) applyLayout(layout);
    }, [layouts, applyLayout]);

    // Someone else saved the open layout: pick up their version when we have
    // nothing unsaved (with unsaved edits, Save reports the conflict).
    useEffect(() => {
        if (!selectedLayoutId || isDirty || !layoutVersion) return;
        const latest = layouts.find(l => l.id === selectedLayoutId);
        if (latest && latest.updated_at !== layoutVersion) applyLayout(latest);
    }, [layouts, selectedLayoutId, isDirty, layoutVersion, applyLayout]);

    // Auto-select first layout on load
    // (or, for a ?sectionId= deep link, the layout holding that section).
    useEffect(() => {
        if (layouts.length > 0 && !selectedLayoutId) {
            const linked = focusSectionId && layouts.find(l => l.sections.some(s => s.id === focusSectionId));
            loadLayout((linked || layouts[0]).id);
        }
    }, [layouts, selectedLayoutId, loadLayout, focusSectionId]);
    // A deep link to a section's thread opens the all-sections view so the
    // section's thread list can expand and scroll into view.
    useEffect(() => {
        if (focusSectionId) setExpandedBuilder(true);
    }, [focusSectionId]);

    // Layouts loading, or loaded and the first not applied yet (the effect
    // above runs after the paint).
    const builderPending = layoutsLoading || (layouts.length > 0 && !selectedLayoutId);

    // ── Handlers ──
    const handleDragEnd = (event: DragEndEvent) => {
        const { active, over } = event;
        if (over && active.id !== over.id) {
            setSections(prev => {
                const oldIdx = prev.findIndex(s => s.localId === active.id);
                const newIdx = prev.findIndex(s => s.localId === over.id);
                const updated = arrayMove(prev, oldIdx, newIdx);
                return updated;
            });
            setIsDirty(true);
            // Adjust selected index
            if (selectedSectionIdx !== null) {
                const selectedLocalId = sections[selectedSectionIdx]?.localId;
                if (selectedLocalId) {
                    setSections(prev => {
                        const newIdx = prev.findIndex(s => s.localId === selectedLocalId);
                        setSelectedSectionIdx(newIdx >= 0 ? newIdx : null);
                        return prev;
                    });
                }
            }
        }
    };

    const addSection = (sectionType: SectionType, atIndex?: number) => {
        const title = sectionType === SectionType.TEXT
            ? 'New Section'
            : sectionType === SectionType.FINDINGS
                ? 'Findings'
                : sectionType === SectionType.TESTCASES
                    ? 'Test Cases'
                    : 'Cleanup Artifacts';
        const newSection: LocalSection = {
            localId: newLocalId(),
            section_type: sectionType,
            title,
            content: '',
        };
        setSections(prev => {
            if (atIndex == null || atIndex >= prev.length) return [...prev, newSection];
            const next = [...prev];
            next.splice(Math.max(0, atIndex), 0, newSection);
            return next;
        });
        setSelectedSectionIdx(atIndex == null ? sections.length : Math.min(atIndex, sections.length));
        setIsDirty(true);
    };

    const deleteSection = async (idx: number) => {
        const confirmed = await confirm({
            title: 'Remove Section',
            description: `Remove "${sections[idx]?.title || 'Untitled'}" from this layout?`,
            confirmLabel: 'Remove',
            variant: 'destructive',
        });
        if (!confirmed) return;
        setSections(prev => prev.filter((_, i) => i !== idx));
        if (selectedSectionIdx === idx) setSelectedSectionIdx(null);
        else if (selectedSectionIdx !== null && selectedSectionIdx > idx) setSelectedSectionIdx(selectedSectionIdx - 1);
        setIsDirty(true);
    };

    const updateSectionTitle = (idx: number, title: string) => {
        setSections(prev => prev.map((s, i) => i === idx ? { ...s, title } : s));
        setIsDirty(true);
    };

    // Live text sections auto-save themselves (meta.autosaved).
    const updateSectionContent = (idx: number, content: string, meta?: EditorChangeMeta) => {
        setSections(prev => prev.map((s, i) => i === idx ? { ...s, content } : s));
        if (!meta?.autosaved) setIsDirty(true);
    };

    const updateSectionClassification = (idx: number, level: string | null, suffix: string | null) => {
        setSections(prev => prev.map((s, i) => i === idx ? { ...s, classification_level: level, classification_suffix: suffix } : s));
        setIsDirty(true);
    };

    const updateSectionPageBreak = (idx: number, value: boolean) => {
        setSections(prev => prev.map((s, i) => i === idx ? { ...s, page_break_before: value } : s));
        setIsDirty(true);
    };

    // AI for a text section (Ask AI / Review, and Draft with AI). A saved
    // section is drafted by id; an unsaved one from its engagement.
    const sectionFieldContext = (section: LocalSection): EditorFieldContext => ({
        resourceType: 'report section',
        fieldName: section.title || 'Section',
        entityContext: { Section: section.title, Engagement: engagement?.name },
        draft: section.id
            ? { resourceType: 'report_section', field: 'content', resourceId: section.id, sectionTitle: section.title }
            : { resourceType: 'report_section', field: 'content', engagementId, sectionTitle: section.title },
    });

    // Text section body. Once the section is saved it's an annotation editor
    // (select text → review comment, highlights + comment rail); before that it
    // has no id for threads to attach to, so it's a plain editor.
    const renderTextContent = (section: LocalSection, idx: number) => section.id ? (
        <AnnotationSurface
            // Live co-editing with everyone on this layout; edits auto-save.
            // The room is fixed at mount, so key by section
            // to remount (and switch rooms) when the selected section changes.
            key={section.id}
            collaborative
            ref={(h) => {
                if (h) surfaceRefs.current.set(section.id!, h);
                else surfaceRefs.current.delete(section.id!);
            }}
            value={section.content}
            onChange={(val, m) => updateSectionContent(idx, val, m)}
            canEdit={canGenerateReport}
            engagementId={engagementId}
            resourceType="report_section"
            resourceId={section.id}
            field="content"
            fieldContext={sectionFieldContext(section)}
            minHeight="250px"
            placeholder="Write your section content here…"
            focusThreadId={focusSectionId === section.id ? targetThreadId : null}
        />
    ) : (
        <>
            <TiptapEditor
                value={section.content}
                onChange={val => updateSectionContent(idx, val)}
                placeholder="Write your section content here…"
                minHeight="250px"
                disabled={!canGenerateReport}
                engagementId={engagementId}
                fieldContext={sectionFieldContext(section)}
            />
            <p className="text-[11px] text-slate-500">Save the layout to enable review comments on this section.</p>
        </>
    );

    const renderSectionThreads = (section: LocalSection) => section.id ? (
        <ReportSectionThreads
            engagementId={engagementId}
            sectionId={section.id}
            threads={threadsBySection.get(section.id) ?? []}
            currentUserId={user?.id}
            users={engagement?.assigned_users}
            focus={focusSectionId === section.id}
            targetCommentId={focusSectionId === section.id ? targetCommentId : null}
            targetThreadId={focusSectionId === section.id ? targetThreadId : null}
        />
    ) : null;

    // Full editor for a single section — used by both the collapsed master-detail
    // panel and the expanded all-sections view.
    const renderSectionFields = (section: LocalSection, idx: number) => (
        <>
            <div className="space-y-1.5">
                <Label className="text-xs text-slate-400 uppercase tracking-wide">Section Title</Label>
                <Input
                    value={section.title}
                    onChange={e => updateSectionTitle(idx, e.target.value)}
                    className="bg-slate-950/50 border-slate-800 text-white h-9"
                    disabled={!canGenerateReport}
                />
            </div>

            <EntityClassificationField
                engagementId={engagementId}
                level={section.classification_level || null}
                suffix={section.classification_suffix || null}
                inheritLabel="Inherit (engagement default)"
                label="Classification Marking"
                onChange={(lvl, suf) => updateSectionClassification(idx, lvl, suf)}
            />
            <p className="text-xs text-slate-500 -mt-1">
                Marks the <span className="text-slate-400">section title</span> only.
                {section.section_type === SectionType.TEXT
                    ? ' Body paragraphs are not auto-marked — prefix each portion in the content yourself (e.g. “(U) …”), per best practice that each paragraph is marked individually.'
                    : ' Findings / test cases / cleanup entries are marked per the profile’s table-placement rules.'}
            </p>

            <div className="flex items-center gap-3">
                <Switch
                    checked={!!section.page_break_before}
                    onCheckedChange={(v) => updateSectionPageBreak(idx, v)}
                    disabled={!canGenerateReport}
                />
                <Label className="text-xs text-slate-400 uppercase tracking-wide">Start on a new page</Label>
            </div>

            {section.section_type === SectionType.TEXT ? (
                <div className="space-y-1.5">
                    <Label className="text-xs text-slate-400 uppercase tracking-wide">Content</Label>
                    {renderTextContent(section, idx)}
                </div>
            ) : (() => {
                const isFindings = section.section_type === SectionType.FINDINGS;
                const isTestcases = section.section_type === SectionType.TESTCASES;
                const items: ReportPickItem[] = isFindings ? allFindings : isTestcases ? allTestCases : allCleanup;
                const selectedIds = isFindings ? selectedFindingIds : isTestcases ? selectedTestcaseIds : selectedCleanupIds;
                const setSelectedIds = isFindings ? setSelectedFindingIds : isTestcases ? setSelectedTestcaseIds : setSelectedCleanupIds;
                const allSelected = selectedIds === null;
                const selectedCount = allSelected ? items.length : selectedIds.size;
                const colorClasses = isFindings
                    ? { icon: 'text-amber-400/70', badge: 'border-amber-500/30 text-amber-400' }
                    : isTestcases
                        ? { icon: 'text-emerald-400/70', badge: 'border-emerald-500/30 text-emerald-400' }
                        : { icon: 'text-lime-400/70', badge: 'border-lime-500/30 text-lime-400' };
                const Icon = isFindings ? Search : isTestcases ? ClipboardList : Sparkles;
                const label = isFindings ? 'Findings' : isTestcases ? 'Test Cases' : 'Cleanup Artifacts';

                const toggleItem = (id: string) => {
                    if (allSelected) {
                        const newSet = new Set(items.map((i) => i.id));
                        newSet.delete(id);
                        setSelectedIds(newSet);
                    } else {
                        const newSet = new Set(selectedIds);
                        if (newSet.has(id)) newSet.delete(id);
                        else newSet.add(id);
                        if (newSet.size === items.length) setSelectedIds(null);
                        else setSelectedIds(newSet);
                    }
                };
                const toggleAll = () => { if (allSelected) setSelectedIds(new Set()); else setSelectedIds(null); };
                const isItemSelected = (id: string) => allSelected || selectedIds.has(id);
                const severityBadge = (severity: string) => {
                    return <Badge className={cn('text-[9px] h-4 px-1.5 border-none', SEVERITY_BADGE[severity] || SEVERITY_BADGE.INFO)}>{severity}</Badge>;
                };
                const statusBadge = (status: string) => {
                    return <Badge className={cn('text-[9px] h-4 px-1.5 border', cleanupStatusStyle(status).badge)}>{cleanupStatusStyle(status).label}</Badge>;
                };
                return (
                    <div className="rounded-lg border border-slate-700 bg-slate-900/50 overflow-hidden">
                        <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-800 bg-slate-900/80">
                            <div className="flex items-center gap-2">
                                <Icon className={cn('h-4 w-4', colorClasses.icon)} />
                                <span className="text-xs font-semibold text-slate-300">{label} to Include</span>
                                <Badge variant="outline" className={cn('text-[10px] h-5 px-1.5', colorClasses.badge)}>{selectedCount}/{items.length}</Badge>
                            </div>
                            <Button size="sm" variant="ghost" className="h-6 px-2 text-[10px] text-slate-400 hover:text-white" onClick={toggleAll}>
                                {allSelected ? 'Deselect All' : 'Select All'}
                            </Button>
                        </div>
                        <div className="max-h-[300px] overflow-y-auto">
                            {items.length === 0 ? (
                                <div className="p-6 text-center"><p className="text-xs text-slate-500">No {label.toLowerCase()} found for this engagement</p></div>
                            ) : (
                                <div className="divide-y divide-slate-800/50">
                                    {items.map((item) => (
                                        <label key={item.id} className="flex items-center gap-3 px-4 py-2 hover:bg-slate-800/40 cursor-pointer transition-colors">
                                            <Checkbox
                                                checked={isItemSelected(item.id)}
                                                onCheckedChange={() => toggleItem(item.id)}
                                                className="border-slate-600 data-[state=checked]:bg-primary data-[state=checked]:border-primary"
                                            />
                                            <div className="flex-1 min-w-0">
                                                <p className="text-xs font-medium text-white truncate">{item.title}</p>
                                                {isFindings && item.category && (<p className="text-[10px] text-slate-500 truncate">{item.category}</p>)}
                                            </div>
                                            {isFindings && item.severity && severityBadge(item.severity)}
                                            {!isFindings && !isTestcases && item.status && statusBadge(item.status)}
                                            {isTestcases && item.category && (<span className="text-[10px] text-slate-500 shrink-0">{item.category}</span>)}
                                        </label>
                                    ))}
                                </div>
                            )}
                        </div>
                    </div>
                );
            })()}
        </>
    );

    /** Saves the layout; resolves true only when it was saved. */
    const handleSave = async (): Promise<boolean> => {
        if (!layoutName.trim()) {
            toast.error('Please enter a layout name');
            return false;
        }
        const sectionPayload = toSectionPayload(sections);
        try {
            let saved: { updated_at: string; sections: { id: string; sort_order: number }[] };
            if (selectedLayoutId) {
                saved = await updateLayout.mutateAsync({
                    engagementId,
                    layoutId: selectedLayoutId,
                    name: layoutName,
                    sections: sectionPayload,
                    expected_updated_at: layoutVersion ?? undefined,
                });
                toast.success('Layout saved');
            } else {
                saved = await createLayout.mutateAsync({
                    engagementId,
                    name: layoutName,
                    sections: sectionPayload,
                });
                setSelectedLayoutId((saved as unknown as { id: string }).id);
                toast.success('Layout created');
            }
            // Adopt server ids (new sections get one; existing ones keep theirs),
            // then re-anchor review highlights against the saved text.
            setLayoutVersion(saved.updated_at);
            setSections(prev => adoptSavedSectionIds(prev, saved.sections));
            await Promise.all([...surfaceRefs.current.values()].map(h => h.refreshAnchors().catch(() => undefined)));
            setIsDirty(false);
            return true;
        } catch (err) {
            if (isAxiosError(err) && err.response?.status === 409 && selectedLayoutId) {
                const reload = await confirm({
                    title: 'Layout changed by someone else',
                    description: 'Another user saved this layout after you opened it. Saving now would overwrite their changes and delete any sections they added, so it was not saved. Reload their version? Your unsaved changes will be lost — copy anything you need first.',
                    confirmLabel: 'Reload',
                    variant: 'destructive',
                });
                if (reload) {
                    const { data } = await refetchLayouts();
                    const latest = data?.find(l => l.id === selectedLayoutId);
                    if (latest) applyLayout(latest);
                }
                return false;
            }
            toast.error(getErrorMessage(err, 'Failed to save layout'));
            return false;
        }
    };

    const handleDeleteLayout = async () => {
        if (!selectedLayoutId) return;
        const confirmed = await confirm({
            title: 'Delete Layout',
            description: `Delete "${layoutName}"? This cannot be undone.`,
            confirmLabel: 'Delete',
            variant: 'destructive',
        });
        if (!confirmed) return;
        try {
            await deleteLayout.mutateAsync({ engagementId, layoutId: selectedLayoutId });
            setSelectedLayoutId(null);
            setLayoutName('');
            setSections([]);
            setSelectedSectionIdx(null);
            setIsDirty(false);
            toast.success('Layout deleted');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete layout'));
        }
    };

    const handleImportTemplate = async (templateId: string) => {
        try {
            const imported = await importFromTemplate.mutateAsync({ engagementId, templateId });
            loadLayout(imported.id);
            setImportDialogOpen(false);
            toast.success('Layout imported from template');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to import template'));
        }
    };

    const handleSaveAsTemplate = async () => {
        if (!templateName.trim()) {
            toast.error('Enter a template name');
            return;
        }
        try {
            await saveAsTemplate.mutateAsync({
                name: templateName,
                description: templateDescription || undefined,
                sections: toTemplateSectionPayload(sections),
            });
            setSaveTemplateDialogOpen(false);
            setTemplateName('');
            setTemplateDescription('');
            toast.success('Saved as template');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to save template'));
        }
    };

    const handleCreateNewLayout = async () => {
        if (!newLayoutName.trim()) {
            toast.error('Enter a layout name');
            return;
        }
        try {
            const created = await createLayout.mutateAsync({
                engagementId,
                name: newLayoutName,
                sections: [],
            });
            // Set state directly from the response (cache hasn't refetched yet)
            setSelectedLayoutId(created.id);
            setLayoutName(created.name);
            setSections([]);
            setSelectedSectionIdx(null);
            setIsDirty(false);
            setNewLayoutDialogOpen(false);
            setNewLayoutName('');
            toast.success('New layout created');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to create layout'));
        }
    };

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
            if (!save || !(await handleSave())) return;
        }
        setIsGenerating(true);
        try {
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

            // Store result and open preview
            setPreviewResult(result);
            // Create blob URL for iframe/preview
            cleanupPreview();
            const url = window.URL.createObjectURL(result.blob);
            setPreviewBlobUrl(url);
            setPreviewOpen(true);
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
            loadLayout(st.layout_id);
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

    const selectedSection = selectedSectionIdx !== null ? sections[selectedSectionIdx] : null;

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
                    loadLayout(id);
                }}
            />

            {/* ─── Report Builder ─── */}
            <Card ref={builderRef} className="border-slate-800 bg-slate-900/40 backdrop-blur-md overflow-hidden relative scroll-mt-24">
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
                                    Build your report layout with drag-and-drop sections
                                </CardDescription>
                            </div>
                        </div>
                        {activeUsers.length > 0 && <PresenceIndicator users={activeUsers} />}
                    </div>
                </CardHeader>
                <CardContent className="space-y-4 relative">
                    {/* Layout Selector Row */}
                    <div className="flex items-center gap-3 flex-wrap">
                        <div className="flex-1 min-w-[200px]">
                            {layoutsFailed ? (
                                <QueryError compact className="items-start py-0 text-left" title="Couldn't load the layouts"
                                    error={layoutsError} onRetry={() => { void refetchLayouts(); }} />
                            ) : (
                            <Select
                                value={selectedLayoutId || ''}
                                onValueChange={(v) => loadLayout(v)}
                            >
                                <SelectTrigger className="bg-slate-950/50 border-slate-800 text-white h-10">
                                    <SelectValue placeholder={layoutsLoading ? 'Loading…' : 'Select a layout'} />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    {layouts.map(l => (
                                        <SelectItem key={l.id} value={l.id} className="focus:bg-primary/20 focus:text-primary">
                                            {l.name}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                            )}
                        </div>
                        <Button
                            variant="outline"
                            size="sm"
                            className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                            onClick={() => setNewLayoutDialogOpen(true)}
                            disabled={!canGenerateReport}
                        >
                            <Plus className="h-3.5 w-3.5" /> New Layout
                        </Button>
                        <Button
                            variant="outline"
                            size="sm"
                            className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                            onClick={() => setImportDialogOpen(true)}
                            disabled={!canGenerateReport}
                        >
                            <Import className="h-3.5 w-3.5" /> Import Template
                        </Button>
                    </div>

                    {/* Until the layouts load and the first is applied: the
                        builder's shape, so Generate Report below doesn't get
                        pushed off screen when the sections fill in. */}
                    {builderPending && <ReportBuilderSkeleton />}

                    {/* Layout Name */}
                    {selectedLayoutId && (
                        <div className="space-y-1.5">
                            <Label className="text-xs text-slate-400 uppercase tracking-wide">Layout Name</Label>
                            <Input
                                value={layoutName}
                                onChange={e => { setLayoutName(e.target.value); setIsDirty(true); }}
                                className="bg-slate-950/50 border-slate-800 text-white h-9"
                                disabled={!canGenerateReport}
                            />
                        </div>
                    )}

                    {/* Two-column builder (collapsed / master-detail mode) */}
                    {(selectedLayoutId || sections.length > 0) && !expandedBuilder && (
                        <div className="grid grid-cols-1 lg:grid-cols-5 gap-4">
                            {/* Left: Section List */}
                            <div className="lg:col-span-2 space-y-3">
                                <div className="flex items-center justify-between">
                                    <h3 className="text-sm font-bold text-slate-400 uppercase tracking-wider">Sections</h3>
                                    <div className="flex items-center gap-2">
                                    <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5 h-8" onClick={() => setExpandedBuilder(true)}>
                                        <Maximize2 className="h-3.5 w-3.5" /> Expand all
                                    </Button>
                                    <DropdownMenu>
                                        <DropdownMenuTrigger asChild>
                                            <Button
                                                size="sm"
                                                variant="outline"
                                                className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5 h-8"
                                                disabled={!canGenerateReport}
                                            >
                                                <Plus className="h-3.5 w-3.5" /> Add <ChevronDown className="h-3 w-3" />
                                            </Button>
                                        </DropdownMenuTrigger>
                                        <DropdownMenuContent align="end" className="bg-slate-900 border-slate-800 text-slate-300">
                                            <DropdownMenuItem onClick={() => addSection(SectionType.TEXT)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2">
                                                <Type className="h-4 w-4 text-blue-400" /> Text Section
                                            </DropdownMenuItem>
                                            <DropdownMenuSeparator className="bg-slate-800" />
                                            <DropdownMenuItem onClick={() => addSection(SectionType.FINDINGS)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2">
                                                <Search className="h-4 w-4 text-amber-400" /> Findings Placeholder
                                            </DropdownMenuItem>
                                            <DropdownMenuItem onClick={() => addSection(SectionType.TESTCASES)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2">
                                                <ClipboardList className="h-4 w-4 text-emerald-400" /> Test Cases Placeholder
                                            </DropdownMenuItem>
                                            <DropdownMenuItem onClick={() => addSection(SectionType.CLEANUP_ARTIFACTS)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2">
                                                <Sparkles className="h-4 w-4 text-lime-400" /> Cleanup Artifacts Placeholder
                                            </DropdownMenuItem>
                                        </DropdownMenuContent>
                                    </DropdownMenu>
                                    </div>
                                </div>

                                {sections.length === 0 ? (
                                    <div className="text-center py-12 border border-dashed border-slate-800 rounded-lg">
                                        <LayoutTemplate className="h-10 w-10 mx-auto text-slate-700 mb-3" />
                                        <p className="text-sm text-slate-500">No sections yet</p>
                                        <p className="text-xs text-slate-600 mt-1">Click "Add" to build your report layout</p>
                                    </div>
                                ) : (
                                    <DndContext
                                        sensors={sensors}
                                        collisionDetection={closestCenter}
                                        onDragEnd={handleDragEnd}
                                    >
                                        <SortableContext items={sections.map(s => s.localId)} strategy={verticalListSortingStrategy}>
                                            <div className="space-y-2">
                                                {sections.map((section, idx) => (
                                                    <SortableSectionCard
                                                        key={section.localId}
                                                        section={section}
                                                        isSelected={selectedSectionIdx === idx}
                                                        onClick={() => setSelectedSectionIdx(idx)}
                                                        onDelete={() => deleteSection(idx)}
                                                    />
                                                ))}
                                            </div>
                                        </SortableContext>
                                    </DndContext>
                                )}
                            </div>

                            {/* Right: Section Editor */}
                            <div className="lg:col-span-3">
                                {selectedSection ? (
                                    <div className="space-y-4 p-4 rounded-lg border border-slate-800 bg-slate-950/30">
                                        <div className="space-y-1.5">
                                            <Label className="text-xs text-slate-400 uppercase tracking-wide">Section Title</Label>
                                            <Input
                                                value={selectedSection.title}
                                                onChange={e => updateSectionTitle(selectedSectionIdx!, e.target.value)}
                                                className="bg-slate-950/50 border-slate-800 text-white h-9"
                                                disabled={!canGenerateReport}
                                            />
                                        </div>

                                        <EntityClassificationField
                                            engagementId={engagementId}
                                            level={selectedSection.classification_level || null}
                                            suffix={selectedSection.classification_suffix || null}
                                            inheritLabel="Inherit (engagement default)"
                                            label="Classification Marking"
                                            onChange={(lvl, suf) => updateSectionClassification(selectedSectionIdx!, lvl, suf)}
                                        />
                                        <p className="text-xs text-slate-500 -mt-1">
                                            Marks the <span className="text-slate-400">section title</span> only.
                                            {selectedSection.section_type === SectionType.TEXT
                                                ? ' Body paragraphs are not auto-marked — prefix each portion in the content yourself (e.g. “(U) …”), per best practice that each paragraph is marked individually.'
                                                : ' Findings / test cases / cleanup entries are marked per the profile’s table-placement rules.'}
                                        </p>

                                        <div className="flex items-center gap-3">
                                            <Switch
                                                checked={!!selectedSection.page_break_before}
                                                onCheckedChange={(v) => updateSectionPageBreak(selectedSectionIdx!, v)}
                                                disabled={!canGenerateReport}
                                            />
                                            <Label className="text-xs text-slate-400 uppercase tracking-wide">Start on a new page</Label>
                                        </div>

                                        {selectedSection.section_type === SectionType.TEXT ? (
                                            <div className="space-y-1.5">
                                                <Label className="text-xs text-slate-400 uppercase tracking-wide">Content</Label>
                                                {renderTextContent(selectedSection, selectedSectionIdx!)}
                                            </div>
                                        ) : (() => {
                                            // Multi-select item lists for placeholder sections
                                            const isFindings = selectedSection.section_type === SectionType.FINDINGS;
                                            const isTestcases = selectedSection.section_type === SectionType.TESTCASES;
                                            const items: ReportPickItem[] = isFindings ? allFindings : isTestcases ? allTestCases : allCleanup;
                                            const selectedIds = isFindings ? selectedFindingIds : isTestcases ? selectedTestcaseIds : selectedCleanupIds;
                                            const setSelectedIds = isFindings ? setSelectedFindingIds : isTestcases ? setSelectedTestcaseIds : setSelectedCleanupIds;
                                            const allSelected = selectedIds === null;
                                            const selectedCount = allSelected ? items.length : selectedIds.size;
                                            const colorClasses = isFindings
                                                ? { icon: 'text-amber-400/70', badge: 'border-amber-500/30 text-amber-400' }
                                                : isTestcases
                                                    ? { icon: 'text-emerald-400/70', badge: 'border-emerald-500/30 text-emerald-400' }
                                                    : { icon: 'text-lime-400/70', badge: 'border-lime-500/30 text-lime-400' };
                                            const Icon = isFindings ? Search : isTestcases ? ClipboardList : Sparkles;
                                            const label = isFindings ? 'Findings' : isTestcases ? 'Test Cases' : 'Cleanup Artifacts';

                                            const toggleItem = (id: string) => {
                                                if (allSelected) {
                                                    // Switch from "all" to explicit set minus this item
                                                    const newSet = new Set(items.map((i) => i.id));
                                                    newSet.delete(id);
                                                    setSelectedIds(newSet);
                                                } else {
                                                    const newSet = new Set(selectedIds);
                                                    if (newSet.has(id)) newSet.delete(id);
                                                    else newSet.add(id);
                                                    // If all items are selected again, revert to null (all)
                                                    if (newSet.size === items.length) setSelectedIds(null);
                                                    else setSelectedIds(newSet);
                                                }
                                            };

                                            const toggleAll = () => {
                                                if (allSelected) setSelectedIds(new Set());
                                                else setSelectedIds(null);
                                            };

                                            const isItemSelected = (id: string) => allSelected || selectedIds.has(id);

                                            const severityBadge = (severity: string) => {
                                                return <Badge className={cn('text-[9px] h-4 px-1.5 border-none', SEVERITY_BADGE[severity] || SEVERITY_BADGE.INFO)}>{severity}</Badge>;
                                            };

                                            const statusBadge = (status: string) => {
                                                return <Badge className={cn('text-[9px] h-4 px-1.5 border', cleanupStatusStyle(status).badge)}>{cleanupStatusStyle(status).label}</Badge>;
                                            };

                                            return (
                                                <div className="rounded-lg border border-slate-700 bg-slate-900/50 overflow-hidden">
                                                    {/* Header */}
                                                    <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-800 bg-slate-900/80">
                                                        <div className="flex items-center gap-2">
                                                            <Icon className={cn('h-4 w-4', colorClasses.icon)} />
                                                            <span className="text-xs font-semibold text-slate-300">{label} to Include</span>
                                                            <Badge variant="outline" className={cn('text-[10px] h-5 px-1.5', colorClasses.badge)}>
                                                                {selectedCount}/{items.length}
                                                            </Badge>
                                                        </div>
                                                        <Button
                                                            size="sm"
                                                            variant="ghost"
                                                            className="h-6 px-2 text-[10px] text-slate-400 hover:text-white"
                                                            onClick={toggleAll}
                                                        >
                                                            {allSelected ? 'Deselect All' : 'Select All'}
                                                        </Button>
                                                    </div>
                                                    {/* Item list */}
                                                    <div className="max-h-[300px] overflow-y-auto">
                                                        {items.length === 0 ? (
                                                            <div className="p-6 text-center">
                                                                <p className="text-xs text-slate-500">No {label.toLowerCase()} found for this engagement</p>
                                                            </div>
                                                        ) : (
                                                            <div className="divide-y divide-slate-800/50">
                                                                {items.map((item) => (
                                                                    <label
                                                                        key={item.id}
                                                                        className="flex items-center gap-3 px-4 py-2 hover:bg-slate-800/40 cursor-pointer transition-colors"
                                                                    >
                                                                        <Checkbox
                                                                            checked={isItemSelected(item.id)}
                                                                            onCheckedChange={() => toggleItem(item.id)}
                                                                            className="border-slate-600 data-[state=checked]:bg-primary data-[state=checked]:border-primary"
                                                                        />
                                                                        <div className="flex-1 min-w-0">
                                                                            <p className="text-xs font-medium text-white truncate">{item.title}</p>
                                                                            {isFindings && item.category && (
                                                                                <p className="text-[10px] text-slate-500 truncate">{item.category}</p>
                                                                            )}
                                                                        </div>
                                                                        {isFindings && item.severity && severityBadge(item.severity)}
                                                                        {!isFindings && !isTestcases && item.status && statusBadge(item.status)}
                                                                        {isTestcases && item.category && (
                                                                            <span className="text-[10px] text-slate-500 shrink-0">{item.category}</span>
                                                                        )}
                                                                    </label>
                                                                ))}
                                                            </div>
                                                        )}
                                                    </div>
                                                </div>
                                            );
                                        })()}
                                        {renderSectionThreads(selectedSection)}
                                    </div>
                                ) : (
                                    <div className="flex items-center justify-center h-full min-h-[300px] rounded-lg border border-dashed border-slate-800">
                                        <div className="text-center">
                                            <FileText className="h-10 w-10 mx-auto text-slate-700 mb-3" />
                                            <p className="text-sm text-slate-500">Select a section to edit</p>
                                            <p className="text-xs text-slate-600 mt-1">Click on a section in the list to view and edit it</p>
                                        </div>
                                    </div>
                                )}
                            </div>
                        </div>
                    )}

                    {/* Expanded builder — all sections, full editors, drag to reorder */}
                    {(selectedLayoutId || sections.length > 0) && expandedBuilder && (
                        <div className="space-y-3">
                            <div className="flex items-center justify-between">
                                <h3 className="text-sm font-bold text-slate-400 uppercase tracking-wider">Sections — Expanded</h3>
                                <div className="flex items-center gap-2">
                                    {(() => {
                                        const allCollapsed = sections.length > 0 && sections.every(s => collapsedSectionIds.has(s.localId));
                                        return (
                                            <Button size="sm" variant="ghost" className="text-slate-400 hover:text-white gap-1.5 h-8"
                                                onClick={() => setCollapsedSectionIds(allCollapsed ? new Set() : new Set(sections.map(s => s.localId)))}>
                                                <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', allCollapsed && '-rotate-90')} />
                                                {allCollapsed ? 'Expand sections' : 'Collapse sections'}
                                            </Button>
                                        );
                                    })()}
                                    <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5 h-8" onClick={() => setExpandedBuilder(false)}>
                                        <Minimize2 className="h-3.5 w-3.5" /> Collapse view
                                    </Button>
                                    <DropdownMenu>
                                        <DropdownMenuTrigger asChild>
                                            <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5 h-8" disabled={!canGenerateReport}>
                                                <Plus className="h-3.5 w-3.5" /> Add <ChevronDown className="h-3 w-3" />
                                            </Button>
                                        </DropdownMenuTrigger>
                                        <DropdownMenuContent align="end" className="bg-slate-900 border-slate-800 text-slate-300">
                                            <DropdownMenuItem onClick={() => addSection(SectionType.TEXT)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><Type className="h-4 w-4 text-blue-400" /> Text Section</DropdownMenuItem>
                                            <DropdownMenuSeparator className="bg-slate-800" />
                                            <DropdownMenuItem onClick={() => addSection(SectionType.FINDINGS)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><Search className="h-4 w-4 text-amber-400" /> Findings Placeholder</DropdownMenuItem>
                                            <DropdownMenuItem onClick={() => addSection(SectionType.TESTCASES)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><ClipboardList className="h-4 w-4 text-emerald-400" /> Test Cases Placeholder</DropdownMenuItem>
                                            <DropdownMenuItem onClick={() => addSection(SectionType.CLEANUP_ARTIFACTS)} className="hover:bg-slate-800 focus:bg-slate-800 cursor-pointer gap-2"><Sparkles className="h-4 w-4 text-lime-400" /> Cleanup Artifacts Placeholder</DropdownMenuItem>
                                        </DropdownMenuContent>
                                    </DropdownMenu>
                                </div>
                            </div>

                            {sections.length === 0 ? (
                                <div className="text-center py-12 border border-dashed border-slate-800 rounded-lg">
                                    <LayoutTemplate className="h-10 w-10 mx-auto text-slate-700 mb-3" />
                                    <p className="text-sm text-slate-500">No sections yet</p>
                                    <p className="text-xs text-slate-600 mt-1">Click "Add" to build your report layout</p>
                                </div>
                            ) : (
                                <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
                                    <SortableContext items={sections.map(s => s.localId)} strategy={verticalListSortingStrategy}>
                                        <div>
                                            {sections.map((section, idx) => (
                                                <Fragment key={section.localId}>
                                                    {/* insert above this section (and between previous + this) */}
                                                    <InsertZone at={idx} onAdd={addSection} disabled={!canGenerateReport} />
                                                    <ExpandedSectionCard
                                                        section={section}
                                                        disabled={!canGenerateReport}
                                                        collapsed={collapsedSectionIds.has(section.localId)}
                                                        onToggleCollapse={() => setCollapsedSectionIds(prev => {
                                                            const next = new Set(prev);
                                                            if (next.has(section.localId)) next.delete(section.localId);
                                                            else next.add(section.localId);
                                                            return next;
                                                        })}
                                                        onDelete={() => deleteSection(idx)}
                                                        openThreads={section.id ? (threadsBySection.get(section.id) ?? []).filter(t => !t.is_resolved).length : 0}
                                                    >
                                                        {renderSectionFields(section, idx)}
                                                        {renderSectionThreads(section)}
                                                    </ExpandedSectionCard>
                                                </Fragment>
                                            ))}
                                            {/* insert below the last section */}
                                            <InsertZone at={sections.length} onAdd={addSection} disabled={!canGenerateReport} />
                                        </div>
                                    </SortableContext>
                                </DndContext>
                            )}
                        </div>
                    )}

                    {/* Action bar */}
                    {selectedLayoutId && (
                        <div className="flex items-center justify-between pt-4 border-t border-slate-800/50">
                            <div className="flex items-center gap-2">
                                <Button
                                    size="sm"
                                    variant="outline"
                                    className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                                    onClick={() => {
                                        setTemplateName(layoutName);
                                        setSaveTemplateDialogOpen(true);
                                    }}
                                    disabled={sections.length === 0}
                                >
                                    <Upload className="h-3.5 w-3.5" /> Save as Template
                                </Button>
                                <Button
                                    size="sm"
                                    variant="ghost"
                                    className="text-red-400 hover:text-red-300 hover:bg-red-500/10 gap-1.5"
                                    onClick={handleDeleteLayout}
                                    disabled={!canGenerateReport}
                                >
                                    <Trash2 className="h-3.5 w-3.5" /> Delete Layout
                                </Button>
                            </div>
                            <Button
                                onClick={handleSave}
                                disabled={!isDirty || !canGenerateReport || updateLayout.isPending || createLayout.isPending}
                                className={cn(
                                    'bg-primary hover:bg-primary/90 text-white gap-1.5 h-9 px-4 rounded-lg transition-all shadow-lg shadow-primary/20',
                                    !isDirty && 'opacity-50',
                                )}
                            >
                                {(updateLayout.isPending || createLayout.isPending) ? (
                                    <Spinner />
                                ) : (
                                    <Save className="h-4 w-4" />
                                )}
                                Save Layout
                            </Button>
                        </div>
                    )}
                </CardContent>
            </Card>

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
                                    {sections.length} {pluralize(sections.length, 'section')} will be rendered in order
                                </p>
                            </div>
                        ) : (
                            <div className="bg-amber-500/5 rounded-xl p-4 border border-amber-500/20 flex items-center gap-2">
                                <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                                <p className="text-xs text-amber-400/80">Select or create a layout above to generate a report.</p>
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
                                disabled={isGenerating || !canGenerateReport || !selectedLayoutId || (format === 'pdf' && !!pdfPasswordError)}
                                {...(format === 'pdf' ? track('report.generate.pdf') : format === 'html' ? track('report.generate.html') : format === 'markdown' ? track('report.generate.markdown') : format === 'docx' ? track('report.generate.docx') : format === 'xlsx' ? track('report.generate.xlsx') : format === 'json_zip' || format === 'json_layout_zip' ? track('report.generate.json') : {})}
                                className={cn(
                                    'bg-primary hover:bg-primary/90 text-white min-w-[160px] h-11 rounded-lg transition-all duration-300 shadow-lg shadow-primary/20',
                                    (!canGenerateReport || !selectedLayoutId) && 'opacity-50 cursor-not-allowed',
                                )}
                            >
                                {isGenerating ? (
                                    <><Spinner className="mr-2" /> Generating…</>
                                ) : (
                                    <><Eye className="h-4 w-4 mr-2" /> Generate &amp; Preview</>
                                )}
                            </Button>
                        </div>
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
                        const idx = sections.findIndex(x => x.id === sectionId);
                        if (idx < 0) return;
                        setExpandedBuilder(false);
                        setSelectedSectionIdx(idx);
                        builderRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                    }}
                />
            </div>

            </TabsContent>
            </Tabs>

            {/* ─── Import Template Dialog ─── */}
            <Dialog open={importDialogOpen} onOpenChange={setImportDialogOpen}>
                <DialogContent className="max-w-lg">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Import className="h-5 w-5 text-primary" /> Import from Template
                        </DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Select a report layout template to import as a new layout for this engagement.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-2 max-h-[300px] overflow-y-auto py-2">
                        {templates.length === 0 ? (
                            <p className="text-sm text-slate-500 text-center py-8">No templates available. Create one on the Templates page.</p>
                        ) : (
                            templates.map(t => (
                                <div
                                    key={t.id}
                                    className="flex items-center justify-between p-3 rounded-lg border border-slate-800 bg-slate-900/40 hover:bg-slate-800/50 cursor-pointer transition-colors"
                                    {...activate(() => handleImportTemplate(t.id))}
                                >
                                    <div>
                                        <p className="text-sm font-medium text-white">{t.name}</p>
                                        {t.description && <p className="text-xs text-slate-400 mt-0.5">{t.description}</p>}
                                    </div>
                                    <Badge variant="secondary" className="text-xs">{t.sections.length} sections</Badge>
                                </div>
                            ))
                        )}
                    </div>
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setImportDialogOpen(false)}>Cancel</Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* ─── Save as Template Dialog ─── */}
            <Dialog open={saveTemplateDialogOpen} onOpenChange={setSaveTemplateDialogOpen}>
                <DialogContent onKeyDown={submitOnEnter(handleSaveAsTemplate, !templateName.trim() || saveAsTemplate.isPending)} className="max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Upload className="h-5 w-5 text-primary" /> Save as Template
                        </DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Save this layout as a reusable template for other engagements.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4 py-2">
                        <div className="space-y-1.5">
                            <Label className="text-slate-300">Template Name *</Label>
                            <Input
                                value={templateName}
                                onChange={e => setTemplateName(e.target.value)}
                                placeholder="e.g. Standard Pentest Report"
                                className="bg-slate-950/50 border-slate-800 text-white"
                            />
                        </div>
                        <div className="space-y-1.5">
                            <Label className="text-slate-300">Description</Label>
                            <Input
                                value={templateDescription}
                                onChange={e => setTemplateDescription(e.target.value)}
                                placeholder="A brief description of this template"
                                className="bg-slate-950/50 border-slate-800 text-white"
                            />
                        </div>
                    </div>
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setSaveTemplateDialogOpen(false)}>Cancel</Button>
                        <Button type="submit"
                            onClick={handleSaveAsTemplate}
                            disabled={!templateName.trim() || saveAsTemplate.isPending}
                            className="bg-primary hover:bg-primary/90"
                        >
                            {saveAsTemplate.isPending ? <Spinner className="mr-2" /> : <Save className="h-4 w-4 mr-2" />}
                            Save Template
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* ─── New Layout Dialog ─── */}
            <Dialog open={newLayoutDialogOpen} onOpenChange={setNewLayoutDialogOpen}>
                <DialogContent className="max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-white">Create New Layout</DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Give your new report layout a name to get started.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="py-2">
                        <div className="space-y-1.5">
                            <Label className="text-slate-300">Layout Name</Label>
                            <Input
                                value={newLayoutName}
                                onChange={e => setNewLayoutName(e.target.value)}
                                placeholder="e.g. Final Report"
                                className="bg-slate-950/50 border-slate-800 text-white"
                                onKeyDown={e => { if (e.key === 'Enter') handleCreateNewLayout(); }}
                                autoFocus
                            />
                        </div>
                    </div>
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setNewLayoutDialogOpen(false)}>Cancel</Button>
                        <Button type="submit"
                            onClick={handleCreateNewLayout}
                            disabled={!newLayoutName.trim() || createLayout.isPending}
                            className="bg-primary hover:bg-primary/90"
                        >
                            {createLayout.isPending ? <Spinner className="mr-2" /> : <Plus className="h-4 w-4 mr-2" />}
                            Create
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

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
                                        format === 'pdf' ? 'border-red-500/30 text-red-400' :
                                        format === 'markdown' ? 'border-blue-500/30 text-blue-400' :
                                        format === 'html' ? 'border-emerald-500/30 text-emerald-400' :
                                        format === 'docx' ? 'border-sky-500/30 text-sky-400' :
                                        format === 'xlsx' ? 'border-lime-500/30 text-lime-400' :
                                        'border-amber-500/30 text-amber-400'
                                    )}>
                                        {format === 'pdf' ? 'PDF' : format === 'markdown' ? 'Markdown' : format === 'html' ? 'HTML' : format === 'docx' ? 'Word' : format === 'xlsx' ? 'Spreadsheet' : format === 'json_layout_zip' ? 'JSON+Layout ZIP' : 'JSON ZIP'}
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
                        {(format === 'pdf' || format === 'html') && previewBlobUrl ? (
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
                                sandbox={format === 'html' ? 'allow-scripts' : undefined}
                            />
                        ) : format === 'markdown' && previewResult ? (
                            <MarkdownReportPreview blob={previewResult.blob} />
                        ) : format === 'docx' && previewResult ? (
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
                        ) : format === 'xlsx' && previewResult ? (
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
                        ) : (format === 'json_zip' || format === 'json_layout_zip') && previewResult ? (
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

/** The builder while its layouts load: name field, section list, editor
 *  pane and action bar, at their loaded sizes. */
function ReportBuilderSkeleton() {
    return (
        <div role="status" aria-busy="true" className="space-y-4">
            <span className="sr-only">Loading report layouts</span>
            <div className="space-y-1.5">
                <Skeleton className="h-4 w-24 border-transparent" />
                <Skeleton className="h-9" />
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-5 gap-4">
                <div className="lg:col-span-2 space-y-3">
                    <div className="flex items-center justify-between">
                        <Skeleton className="h-5 w-20 border-transparent" />
                        <Skeleton className="h-8 w-40" />
                    </div>
                    <div className="space-y-2">
                        {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-[54px]" />)}
                    </div>
                </div>
                <Skeleton className="lg:col-span-3 min-h-[300px] border-dashed bg-transparent" />
            </div>
            <div className="flex items-center justify-between pt-4 border-t border-slate-800/50">
                <Skeleton className="h-8 w-64" />
                <Skeleton className="h-9 w-32" />
            </div>
        </div>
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
    const warnings = data?.warnings ?? [];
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
                        {!data.has_findings_section && (
                            <p className="text-amber-400/80">This layout has no Findings section, so the report holds no findings, risk overview or attack graph.</p>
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
                                        <li className="flex justify-between gap-2"><span>No Findings section</span><span className="tabular-nums">{data.excluded_by_layout}</span></li>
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
