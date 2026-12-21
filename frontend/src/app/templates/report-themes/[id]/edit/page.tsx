/**
 * templates/report-themes/[id]/edit/page.tsx — Report Theme Editor
 *
 * A theme is five choices plus optional token overrides
 * (docs/report-engine-weasyprint.md section 8):
 *
 * **Left column**
 *  - Basic info: name, description, "set as default".
 *  - Look: logo, brand colour, font pair, cover style, density.
 *  - Page: cover title / subtitle, page size, header and footer zones,
 *    page numbers and the sections the theme switches on or off.
 *  - Advanced: token overrides (name + value), each with its contrast
 *    warning from the backend.
 *  - Legacy (old engine), collapsed: the Classic (ReportLab) engine's colour,
 *    font and cover fields. They are kept while that engine exists (selectable
 *    per generation for one release); the new engine never reads them.
 *
 * **Right column** — real pages: the backend renders a built-in fictional
 * sample through the new PDF engine with the unsaved values
 * (`POST /report-themes/preview`, 800 ms after the last change; an
 * overtaken request is cancelled) and returns page images.
 */
'use client';

import { useFormFromQuery } from '@/lib/hooks/use-form-from-query';
import { useMemo, useRef, useState } from 'react';
import { useRouter, useParams } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { Slider } from '@/components/ui/slider';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import {
    ArrowLeft, Save, Palette, X, Upload, Eye, Copy, Plus, AlertTriangle, SlidersHorizontal, History,
} from 'lucide-react';
import { useTemplateDuplicate } from '@/lib/hooks/use-template-duplicate';
import { toast } from 'sonner';
import { apiErrorMessage } from '@/lib/api';
import {
    useReportTheme,
    useCreateReportTheme,
    useUpdateReportTheme,
    useThemeDerive,
    useThemePreview,
    type CoverStyle,
    type Density,
    type FontPair,
    type ReportThemeCreate,
    type ThemePreviewValues,
    type ThemeWarning,
} from '@/lib/hooks/use-report-themes';
import { useMarkingProfiles } from '@/lib/hooks/use-marking-profiles';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useNavigationGuard } from '@/lib/hooks/use-navigation-guard';
import { useSnapshotDirty } from '@/lib/hooks/use-snapshot-dirty';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { EditLockBanner } from '@/components/collaboration/edit-lock-banner';
import { useEditPresence } from '@/lib/hooks/use-collaboration';
import { useAuthStore } from '@/stores/auth-store';
import { cn } from '@/lib/utils';

// ── v2 choices ──────────────────────────────────────────────────────────

const DEFAULT_BRAND = '#b3202a';

const BRAND_PRESETS: { name: string; value: string }[] = [
    { name: 'RedWire red', value: '#b3202a' },
    { name: 'Navy', value: '#1e3a8a' },
    { name: 'Blue', value: '#1d4ed8' },
    { name: 'Teal', value: '#0f766e' },
    { name: 'Green', value: '#15803d' },
    { name: 'Purple', value: '#6d28d9' },
    { name: 'Orange', value: '#c2410c' },
    { name: 'Graphite', value: '#334155' },
];

const FONT_PAIRS: { value: FontPair; label: string; detail: string; sample: string }[] = [
    { value: 'modern', label: 'Modern', detail: 'IBM Plex Sans and Plex Mono', sample: '"IBM Plex Sans", ui-sans-serif, sans-serif' },
    { value: 'classic', label: 'Classic', detail: 'Liberation Sans (Arial metrics)', sample: 'Arial, "Liberation Sans", sans-serif' },
    { value: 'formal', label: 'Formal', detail: 'Sans headings, serif body', sample: '"Liberation Serif", "Times New Roman", serif' },
];

const COVER_STYLES: { value: CoverStyle; label: string; detail: string }[] = [
    { value: 'dark', label: 'Dark', detail: 'Dark page, white title' },
    { value: 'light', label: 'Light', detail: 'White page, brand bar' },
    { value: 'band', label: 'Band', detail: 'Brand band across the top' },
    { value: 'image', label: 'Image', detail: 'Your picture, full bleed' },
];

const DENSITIES: { value: Density; label: string; detail: string }[] = [
    { value: 'compact', label: 'Compact', detail: '8.8 pt, tighter spacing' },
    { value: 'normal', label: 'Normal', detail: '9.6 pt' },
    { value: 'spacious', label: 'Spacious', detail: '10.6 pt, more air' },
];

const FONT_TOKENS = new Set(['rw-font-head', 'rw-font-body', 'rw-font-mono']);
const HEX_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;
const PREVIEW_DEBOUNCE_MS = 800;
const NO_PROFILE = '__none__';

// ── legacy (ReportLab) presets ──────────────────────────────────────────

// Professional coordinated palettes for the old engine's colour fields.
const PALETTES: {
    name: string; primary: string; secondary: string; headerText: string;
    bodyText: string; tableHeaderBg: string; tableHeaderText: string;
}[] = [
    { name: 'Red Team (default)', primary: '#DC2626', secondary: '#1E293B', headerText: '#0F172A', bodyText: '#334155', tableHeaderBg: '#1E293B', tableHeaderText: '#FFFFFF' },
    { name: 'Corporate Blue', primary: '#2563EB', secondary: '#1E3A8A', headerText: '#1E293B', bodyText: '#334155', tableHeaderBg: '#1E3A8A', tableHeaderText: '#FFFFFF' },
    { name: 'Slate Monochrome', primary: '#475569', secondary: '#0F172A', headerText: '#0F172A', bodyText: '#334155', tableHeaderBg: '#334155', tableHeaderText: '#FFFFFF' },
    { name: 'Forest Green', primary: '#059669', secondary: '#064E3B', headerText: '#0F172A', bodyText: '#334155', tableHeaderBg: '#065F46', tableHeaderText: '#FFFFFF' },
    { name: 'Royal Purple', primary: '#7C3AED', secondary: '#3B0764', headerText: '#1E1B4B', bodyText: '#334155', tableHeaderBg: '#4C1D95', tableHeaderText: '#FFFFFF' },
    { name: 'Teal', primary: '#0D9488', secondary: '#134E4A', headerText: '#0F172A', bodyText: '#334155', tableHeaderBg: '#115E59', tableHeaderText: '#FFFFFF' },
    { name: 'Amber Gold', primary: '#D97706', secondary: '#451A03', headerText: '#1C1917', bodyText: '#44403C', tableHeaderBg: '#78350F', tableHeaderText: '#FFFFFF' },
    { name: 'Crimson', primary: '#BE123C', secondary: '#4C0519', headerText: '#1C1917', bodyText: '#3F3F46', tableHeaderBg: '#881337', tableHeaderText: '#FFFFFF' },
    { name: 'Indigo', primary: '#4F46E5', secondary: '#312E81', headerText: '#1E1B4B', bodyText: '#334155', tableHeaderBg: '#3730A3', tableHeaderText: '#FFFFFF' },
    { name: 'Ocean Navy', primary: '#0EA5E9', secondary: '#0C4A6E', headerText: '#0F172A', bodyText: '#334155', tableHeaderBg: '#075985', tableHeaderText: '#FFFFFF' },
];

// ── small parts ─────────────────────────────────────────────────────────

const inputCls = 'bg-background border-border text-foreground';

interface ColorFieldProps {
    label: string;
    value: string;
    onChange: (v: string) => void;
    description?: string;
}

function ColorField({ label, value, onChange, description }: ColorFieldProps) {
    const swatch = HEX_RE.test(value) ? value : undefined;
    return (
        <div className="space-y-1.5">
            <Label className="text-sm text-muted-foreground">{label}</Label>
            <div className="flex items-center gap-2">
                <label className="relative cursor-pointer">
                    <span
                        className="block w-10 h-10 rounded-lg border-2 border-border hover:border-slate-500 transition-colors"
                        style={{ backgroundColor: swatch }}
                    />
                    <input
                        type="color"
                        aria-label={`${label} colour`}
                        value={swatch && swatch.length === 7 ? swatch : '#000000'}
                        onChange={e => onChange(e.target.value)}
                        className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
                    />
                </label>
                <Input
                    value={value}
                    onChange={e => onChange(e.target.value)}
                    aria-label={label}
                    className={cn(inputCls, 'w-28 font-mono text-sm')}
                    maxLength={11}
                />
            </div>
            {description && <p className="text-xs text-muted-foreground">{description}</p>}
        </div>
    );
}

/** A row of mutually exclusive choice buttons. */
function ChoiceGroup<T extends string>({ label, value, options, onChange, render }: {
    label: string;
    value: T;
    options: { value: T; label: string; detail: string }[];
    onChange: (v: T) => void;
    render?: (o: { value: T; label: string; detail: string }) => React.ReactNode;
}) {
    return (
        <div className="space-y-1.5">
            <Label className="text-sm text-muted-foreground">{label}</Label>
            <div role="radiogroup" aria-label={label} className={cn('grid gap-2', options.length === 4 ? 'grid-cols-2 sm:grid-cols-4' : 'grid-cols-1 sm:grid-cols-3')}>
                {options.map(o => (
                    <button
                        key={o.value}
                        type="button"
                        role="radio"
                        aria-checked={value === o.value}
                        onClick={() => onChange(o.value)}
                        className={cn(
                            'rounded-lg border px-3 py-2 text-left transition-colors',
                            value === o.value
                                ? 'border-primary bg-primary/10 text-foreground'
                                : 'border-border bg-background hover:bg-accent text-muted-foreground',
                        )}
                    >
                        {render ? render(o) : <span className="block text-sm font-medium text-foreground">{o.label}</span>}
                        <span className="block text-xs text-muted-foreground">{o.detail}</span>
                    </button>
                ))}
            </div>
        </div>
    );
}

function WarningLine({ w }: { w: ThemeWarning }) {
    return (
        <p className="flex items-start gap-1.5 text-xs text-amber-600">
            <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            <span>{w.message}</span>
        </p>
    );
}

type Override = { key: number; name: string; value: string };

/** ``advanced`` → editable rows (stable keys for React). */
function toRows(advanced: Record<string, string | number> | null | undefined): Override[] {
    return Object.entries(advanced || {}).map(([name, value], i) => ({ key: i + 1, name, value: String(value) }));
}

export default function ReportThemeEditPage() {
    const router = useRouter();
    const params = useParams();
    const themeId = params?.id as string;
    const isNew = themeId === 'new';

    const { data: existing, isLoading, isError: loadFailed, error: loadError, refetch: refetchRecord } = useReportTheme(isNew ? null : themeId);
    const createMutation = useCreateReportTheme();
    const updateMutation = useUpdateReportTheme();
    // Making a theme the platform default is for administrators only (the
    // API refuses anyone else); others see the flag but don't send it.
    const canSetDefault = !!useAuthStore((s) => s.user)?.holds_every_global_permission;
    const { data: markingProfiles } = useMarkingProfiles();

    const fileInputRef = useRef<HTMLInputElement>(null);
    const coverInputRef = useRef<HTMLInputElement>(null);

    // Basic
    const [name, setName] = useState('');
    const [description, setDescription] = useState('');
    const [isDefault, setIsDefault] = useState(false);
    // The five choices (v2)
    const [logoBase64, setLogoBase64] = useState<string | null>(null);
    const [logoScale, setLogoScale] = useState(100);
    const [brandColor, setBrandColor] = useState(DEFAULT_BRAND);
    const [fontPair, setFontPair] = useState<FontPair>('modern');
    const [coverStyle, setCoverStyle] = useState<CoverStyle>('dark');
    const [coverBackground, setCoverBackground] = useState<string | null>(null);
    const [density, setDensity] = useState<Density>('normal');
    const [overrides, setOverrides] = useState<Override[]>([]);
    const nextKey = useRef(1000);
    // Page (both engines)
    const [showPageNumbers, setShowPageNumbers] = useState(true);
    const [showPageXOfY, setShowPageXOfY] = useState(false);
    const [showCoverPage, setShowCoverPage] = useState(true);
    const [coverTitle, setCoverTitle] = useState('Security Assessment Report');
    const [coverSubtitle, setCoverSubtitle] = useState('');
    const [headerText, setHeaderText] = useState('');
    const [footerText, setFooterText] = useState('CONFIDENTIAL');
    const [pageSize, setPageSize] = useState('letter');
    const [headerLeft, setHeaderLeft] = useState('');
    const [headerCenter, setHeaderCenter] = useState('');
    const [headerRight, setHeaderRight] = useState('');
    const [footerLeft, setFooterLeft] = useState('');
    const [footerCenter, setFooterCenter] = useState('');
    const [footerRight, setFooterRight] = useState('');
    const [showEvidenceFilenames, setShowEvidenceFilenames] = useState(true);
    const [showRiskOverview, setShowRiskOverview] = useState(true);
    const [showAttackGraph, setShowAttackGraph] = useState(true);
    // Legacy (old engine only)
    const [primaryColor, setPrimaryColor] = useState('#4F46E5');
    const [secondaryColor, setSecondaryColor] = useState('#7C3AED');
    const [headerTextColor, setHeaderTextColor] = useState('#1E293B');
    const [bodyTextColor, setBodyTextColor] = useState('#334155');
    const [tableHeaderBg, setTableHeaderBg] = useState('#4F46E5');
    const [tableHeaderText, setTableHeaderText] = useState('#FFFFFF');
    const [fontFamily, setFontFamily] = useState('Helvetica');
    const [fontSizeBody, setFontSizeBody] = useState(10);
    const [fontSizeHeading, setFontSizeHeading] = useState(20);
    const [sevCritical, setSevCritical] = useState('#DC2626');
    const [sevHigh, setSevHigh] = useState('#EA580C');
    const [sevMedium, setSevMedium] = useState('#D97706');
    const [sevLow, setSevLow] = useState('#2563EB');
    const [sevInfo, setSevInfo] = useState('#64748B');
    const [tableZebra, setTableZebra] = useState(true);
    const [tableAltRowBg, setTableAltRowBg] = useState('#F8FAFC');
    const [tableGridColor, setTableGridColor] = useState('#CBD5E1');
    const [showFindingSeverityBar, setShowFindingSeverityBar] = useState(true);
    const [showSectionTitleBackground, setShowSectionTitleBackground] = useState(true);
    const [coverTemplate, setCoverTemplate] = useState('banded');
    const [reportReference, setReportReference] = useState('');
    const [reportVersion, setReportVersion] = useState('');
    // Preview only
    const [previewProfile, setPreviewProfile] = useState(NO_PROFILE);
    const [seeded, setSeeded] = useState(false);

    // Load existing theme once per theme: a refetch mustn't replace edits.
    useFormFromQuery(existing, (existing) => {
        setName(existing.name);
        setDescription(existing.description || '');
        setIsDefault(existing.is_default);
        setLogoBase64(existing.logo_base64 || null);
        setLogoScale(existing.logo_scale ?? 100);
        setBrandColor(existing.brand_color || DEFAULT_BRAND);
        setFontPair(existing.font_pair || 'modern');
        setCoverStyle(existing.cover_style || 'dark');
        setCoverBackground(existing.cover_background_base64 || null);
        setDensity(existing.density || 'normal');
        setOverrides(toRows(existing.advanced));
        setShowPageNumbers(existing.show_page_numbers);
        setShowPageXOfY(existing.show_page_x_of_y ?? false);
        setShowCoverPage(existing.show_cover_page);
        setCoverTitle(existing.cover_title);
        setCoverSubtitle(existing.cover_subtitle || '');
        setHeaderText(existing.header_text || '');
        setFooterText(existing.footer_text || '');
        setPageSize(existing.page_size);
        setHeaderLeft(existing.header_left || '');
        setHeaderCenter(existing.header_center || '');
        setHeaderRight(existing.header_right || '');
        setFooterLeft(existing.footer_left || '');
        setFooterCenter(existing.footer_center || '');
        setFooterRight(existing.footer_right || '');
        setShowEvidenceFilenames(existing.show_evidence_filenames ?? true);
        setShowRiskOverview(existing.show_risk_overview ?? true);
        setShowAttackGraph(existing.show_attack_graph ?? true);
        setPrimaryColor(existing.primary_color);
        setSecondaryColor(existing.secondary_color);
        setHeaderTextColor(existing.header_text_color);
        setBodyTextColor(existing.body_text_color);
        setTableHeaderBg(existing.table_header_bg);
        setTableHeaderText(existing.table_header_text);
        setFontFamily(existing.font_family);
        setFontSizeBody(existing.font_size_body);
        setFontSizeHeading(existing.font_size_heading);
        setSevCritical(existing.severity_critical_color || '#DC2626');
        setSevHigh(existing.severity_high_color || '#EA580C');
        setSevMedium(existing.severity_medium_color || '#D97706');
        setSevLow(existing.severity_low_color || '#2563EB');
        setSevInfo(existing.severity_info_color || '#64748B');
        setTableZebra(existing.table_zebra_enabled ?? true);
        setTableAltRowBg(existing.table_alt_row_bg || '#F8FAFC');
        setTableGridColor(existing.table_grid_color || '#CBD5E1');
        setShowFindingSeverityBar(existing.show_finding_severity_bar ?? true);
        setShowSectionTitleBackground(existing.show_section_title_background ?? true);
        setCoverTemplate(existing.cover_template || 'banded');
        setReportReference(existing.report_reference || '');
        setReportVersion(existing.report_version || '');
        setSeeded(true);
    }, { key: themeId });

    const readImage = (maxBytes: number, what: string, set: (v: string) => void) =>
        (e: React.ChangeEvent<HTMLInputElement>) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (!file) return;
            if (file.size > maxBytes) {
                toast.error(`${what} must be under ${Math.round(maxBytes / 1000)} KB`);
                return;
            }
            const reader = new FileReader();
            reader.onload = () => set(reader.result as string);
            reader.readAsDataURL(file);
        };

    // Overrides with a name, as the API takes them. Numbers stay strings
    // (the API accepts both); empty values are left out.
    const advanced = useMemo(() => {
        const out: Record<string, string> = {};
        for (const o of overrides) if (o.name && o.value.trim()) out[o.name] = o.value.trim();
        return out;
    }, [overrides]);
    const brandValid = HEX_RE.test(brandColor);

    // What the preview and the derivation see (unsaved values).
    const previewValues: ThemePreviewValues = useMemo(() => ({
        brand_color: brandValid ? brandColor : null,
        font_pair: fontPair,
        cover_style: coverStyle,
        density,
        advanced,
        logo_base64: logoBase64,
        logo_scale: logoScale,
        cover_background_base64: coverStyle === 'image' ? coverBackground : null,
        cover_title: coverTitle || null,
        cover_subtitle: coverSubtitle || null,
        page_size: pageSize === 'a4' ? 'a4' : 'letter',
        show_cover_page: showCoverPage,
        show_page_numbers: showPageNumbers,
        show_page_x_of_y: showPageXOfY,
        footer_text: footerText || null,
        header_left: headerLeft || null,
        header_center: headerCenter || null,
        header_right: headerRight || null,
        footer_left: footerLeft || null,
        footer_center: footerCenter || null,
        footer_right: footerRight || null,
        marking_profile_id: previewProfile === NO_PROFILE ? null : previewProfile,
    }), [brandValid, brandColor, fontPair, coverStyle, density, advanced, logoBase64, logoScale, coverBackground,
        coverTitle, coverSubtitle, pageSize, showCoverPage, showPageNumbers, showPageXOfY, footerText,
        headerLeft, headerCenter, headerRight, footerLeft, footerCenter, footerRight, previewProfile]);
    const ready = isNew || seeded;
    const debounced = useDebounce(previewValues, PREVIEW_DEBOUNCE_MS);
    const settled = debounced === previewValues;
    const derive = useThemeDerive(ready ? debounced : null);
    const preview = useThemePreview(ready ? debounced : null);
    const tokens = derive.data?.tokens ?? {};
    const tokenNames = Object.keys(tokens);
    const warnings = derive.data?.warnings ?? [];

    const saving = createMutation.isPending || updateMutation.isPending;

    // What Save sends; also the leave-page guard's dirty snapshot.
    const payload: ReportThemeCreate = {
        name: name.trim(),
        description: description.trim() || null,  // null clears on update
        brand_color: brandColor,
        font_pair: fontPair,
        cover_style: coverStyle,
        density,
        advanced,
        // Clearable text/image fields send their raw value (incl. '' / null)
        // so emptying a field actually clears it on update — `|| undefined`
        // would drop the key and leave the old value in place.
        logo_base64: logoBase64,
        logo_scale: logoScale,
        cover_background_base64: coverBackground,
        show_page_numbers: showPageNumbers,
        show_page_x_of_y: showPageXOfY,
        show_cover_page: showCoverPage,
        cover_title: coverTitle,
        cover_subtitle: coverSubtitle,
        header_text: headerText,
        footer_text: footerText,
        page_size: pageSize,
        ...(canSetDefault ? { is_default: isDefault } : {}),
        header_left: headerLeft,
        header_center: headerCenter,
        header_right: headerRight,
        footer_left: footerLeft,
        footer_center: footerCenter,
        footer_right: footerRight,
        show_evidence_filenames: showEvidenceFilenames,
        show_risk_overview: showRiskOverview,
        show_attack_graph: showAttackGraph,
        // Legacy (old engine)
        primary_color: primaryColor,
        secondary_color: secondaryColor,
        header_text_color: headerTextColor,
        body_text_color: bodyTextColor,
        table_header_bg: tableHeaderBg,
        table_header_text: tableHeaderText,
        font_family: fontFamily,
        font_size_body: fontSizeBody,
        font_size_heading: fontSizeHeading,
        severity_critical_color: sevCritical,
        severity_high_color: sevHigh,
        severity_medium_color: sevMedium,
        severity_low_color: sevLow,
        severity_info_color: sevInfo,
        table_zebra_enabled: tableZebra,
        table_alt_row_bg: tableAltRowBg,
        table_grid_color: tableGridColor,
        show_finding_severity_bar: showFindingSeverityBar,
        show_section_title_background: showSectionTitleBackground,
        cover_template: coverTemplate,
        report_reference: reportReference,
        report_version: reportVersion,
    };
    const isDirty = useSnapshotDirty(payload, isNew || seeded);
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const { navigateWithGuard } = useNavigationGuard(isDirty, confirm);
    const { duplicate, isPending: duplicating } = useTemplateDuplicate();
    /** A copy of the saved theme, opened here (unsaved edits aren't copied). */
    const handleDuplicate = async () => {
        if (!existing) return;
        if (isDirty && !(await confirm({
            title: 'Duplicate the saved version?',
            description: 'The copy is made from the last saved version; your unsaved changes here are discarded.',
            confirmLabel: 'Duplicate',
            variant: 'warning',
        }))) return;
        await duplicate({ kind: 'report-theme', record: existing });
    };

    const handleSave = async () => {
        if (!name.trim()) {
            toast.error('Theme name is required');
            return;
        }
        if (!brandValid) {
            toast.error('Brand colour must be a hex colour such as #b3202a');
            return;
        }
        try {
            const saved = isNew
                ? await createMutation.mutateAsync(payload)
                : await updateMutation.mutateAsync({ id: themeId, ...payload });
            toast.success(isNew ? 'Report theme created' : 'Report theme updated');
            if (saved.warnings?.length) {
                toast.warning(`Saved with ${saved.warnings.length} contrast warning${saved.warnings.length === 1 ? '' : 's'}`);
            }
            router.push('/templates?tab=report-themes');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to save theme'));
        }
    };

    // Others with this theme open in the editor (presence only; not co-edited).
    const otherEditors = useEditPresence('report_theme', isNew ? undefined : themeId, { enabled: !!existing });

    // ── overrides ──
    const usedNames = new Set(overrides.map(o => o.name));
    const addOverride = () => {
        const first = tokenNames.find(n => !usedNames.has(n)) ?? '';
        setOverrides(rows => [...rows, { key: nextKey.current++, name: first, value: first ? tokens[first] ?? '' : '' }]);
    };
    const setOverride = (key: number, patch: Partial<Override>) =>
        setOverrides(rows => rows.map(r => (r.key === key ? { ...r, ...patch } : r)));
    const removeOverride = (key: number) => setOverrides(rows => rows.filter(r => r.key !== key));

    // A failed load must not fall through to an empty form (Save would
    // overwrite the template with it).
    if (!isNew && loadFailed) {
        return (
            <DashboardLayout>
                <QueryError title="Couldn't load this report theme" error={loadError} onRetry={() => { void refetchRecord(); }}
                    action={<Button variant="outline" size="sm" onClick={() => router.push('/templates?tab=report-themes')}>Back to templates</Button>} />
            </DashboardLayout>
        );
    }

    if (!isNew && isLoading) {
        return (
            <DashboardLayout>
                <div className="flex items-center justify-center h-80">
                    <Spinner size="xl" className="text-muted-foreground" />
                </div>
            </DashboardLayout>
        );
    }

    const previewError = preview.isError ? apiErrorMessage(preview.error, 'The preview could not be built') : null;
    const previewBusy = preview.isFetching || !settled;

    return (
        <DashboardLayout>
            <ConfirmDialog />
            <div className="flex flex-col min-h-full">
            {/* ── Sticky page header ── */}
            <div className="sticky top-0 z-20 bg-background/90 backdrop-blur-md border-b border-border">
                <div className="flex items-center justify-between gap-3 px-6 pt-5 pb-4">
                    <div className="flex items-center gap-4 min-w-0">
                        <Button aria-label="Back" variant="ghost" size="icon" className="text-muted-foreground hover:text-foreground hover:bg-accent" onClick={() => navigateWithGuard('/templates?tab=report-themes')}>
                            <ArrowLeft className="h-5 w-5" />
                        </Button>
                        <div className="min-w-0">
                            <h1 className="text-2xl font-bold text-foreground tracking-tight flex items-center gap-2">
                                <Palette className="h-6 w-6 text-primary" />
                                {isNew ? 'Create' : 'Edit'} Report Theme
                            </h1>
                            <p className="text-muted-foreground text-sm mt-0.5 truncate">The look of PDF reports: logo, brand colour, fonts, cover and spacing</p>
                        </div>
                    </div>
                    <div className="flex items-center gap-2">
                        {!isNew && existing && (
                            <Button variant="outline" className="gap-2" disabled={duplicating} onClick={handleDuplicate}>
                                <Copy className="h-4 w-4" /> Duplicate
                            </Button>
                        )}
                        <Button onClick={handleSave} disabled={saving || !name.trim()} className="gap-2">
                            {saving ? <Spinner /> : <Save className="h-4 w-4" />}
                            {isNew ? 'Create Theme' : 'Save Changes'}
                        </Button>
                    </div>
                </div>
            </div>
            <div className="p-6 max-w-7xl mx-auto w-full space-y-6">
                <EditLockBanner otherEditors={otherEditors} className="" />
                <div className="grid grid-cols-1 xl:grid-cols-5 gap-6">
                    {/* Left column — settings */}
                    <div className="xl:col-span-3 space-y-6 min-w-0">
                        {/* Basic Info */}
                        <Card className="border-border bg-card">
                            <CardHeader>
                                <CardTitle className="text-foreground text-lg">Basic Info</CardTitle>
                            </CardHeader>
                            <CardContent className="space-y-4">
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                                    <div className="space-y-1.5">
                                        <Label htmlFor="theme-name" className="text-muted-foreground">Theme Name*</Label>
                                        <Input id="theme-name" value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Corporate Blue" className={inputCls} />
                                    </div>
                                    <div className="space-y-1.5">
                                        <Label htmlFor="theme-description" className="text-muted-foreground">Description</Label>
                                        <Input id="theme-description" value={description} onChange={e => setDescription(e.target.value)} placeholder="Optional" className={inputCls} />
                                    </div>
                                </div>
                                <div className="flex items-center gap-3">
                                    <Switch id="theme-default" checked={isDefault} onCheckedChange={setIsDefault} disabled={!canSetDefault} />
                                    <Label htmlFor="theme-default" className="text-muted-foreground">Set as default theme</Label>
                                    {!canSetDefault && <span className="text-xs text-muted-foreground">Only administrators can change the default theme.</span>}
                                </div>
                            </CardContent>
                        </Card>

                        {/* Look — the five choices */}
                        <Card className="border-border bg-card">
                            <CardHeader>
                                <CardTitle className="text-foreground text-lg">Look</CardTitle>
                                <CardDescription>Five choices make the whole look. Everything else is derived from them, with readable contrast.</CardDescription>
                            </CardHeader>
                            <CardContent className="space-y-6">
                                {/* Logo */}
                                <div className="space-y-1.5">
                                    <Label className="text-sm text-muted-foreground">Logo</Label>
                                    <input ref={fileInputRef} type="file" accept="image/png,image/jpeg" className="hidden" onChange={readImage(500_000, 'Logo', setLogoBase64)} />
                                    {logoBase64 ? (
                                        <div className="flex flex-col sm:flex-row sm:items-center gap-4">
                                            <div className="relative rounded-lg border border-border bg-slate-100 p-3 flex items-center justify-center min-h-16 sm:w-48">
                                                <img src={logoBase64} alt="Logo" className="object-contain max-w-full" style={{ height: `${Math.max(20, 0.4 * logoScale)}px` }} />
                                                <Button aria-label="Remove logo" variant="ghost" size="icon" className="absolute top-1 right-1 h-6 w-6 text-muted-foreground hover:text-destructive" onClick={() => setLogoBase64(null)}>
                                                    <X className="h-3.5 w-3.5" />
                                                </Button>
                                            </div>
                                            <div className="flex-1 space-y-1.5">
                                                <div className="flex items-center justify-between">
                                                    <Label className="text-sm text-muted-foreground">Logo scale</Label>
                                                    <span className="text-xs text-muted-foreground font-mono">{logoScale}%</span>
                                                </div>
                                                <Slider value={[logoScale]} onValueChange={(v) => setLogoScale(v[0])} min={25} max={300} step={5} aria-label="Logo scale" />
                                            </div>
                                        </div>
                                    ) : (
                                        <button type="button" onClick={() => fileInputRef.current?.click()}
                                            className="w-full border-2 border-dashed border-border rounded-lg py-5 flex flex-col items-center gap-1 hover:bg-accent transition-colors">
                                            <Upload className="h-5 w-5 text-muted-foreground" />
                                            <span className="text-sm text-muted-foreground">Upload a logo (PNG or JPEG, under 500 KB)</span>
                                        </button>
                                    )}
                                </div>

                                {/* Brand colour */}
                                <div className="space-y-2">
                                    <ColorField label="Brand colour" value={brandColor} onChange={setBrandColor}
                                        description="Chapter bars, the cover accent and links. Link text is darkened automatically until it is readable." />
                                    {!brandValid && <p className="text-xs text-destructive">Enter a hex colour such as #b3202a.</p>}
                                    <div className="flex flex-wrap gap-1.5" aria-label="Brand colour presets">
                                        {BRAND_PRESETS.map(p => (
                                            <button key={p.value} type="button" title={p.name} aria-label={p.name}
                                                onClick={() => setBrandColor(p.value)}
                                                className={cn('h-6 w-6 rounded-md border-2 transition-transform hover:scale-110',
                                                    brandColor.toLowerCase() === p.value ? 'border-foreground' : 'border-border')}
                                                style={{ backgroundColor: p.value }} />
                                        ))}
                                    </div>
                                </div>

                                <ChoiceGroup label="Font pair" value={fontPair} options={FONT_PAIRS} onChange={setFontPair}
                                    render={(o) => (
                                        <span className="block text-sm font-medium text-foreground"
                                            style={{ fontFamily: FONT_PAIRS.find(f => f.value === o.value)?.sample }}>{o.label}</span>
                                    )} />

                                <div className="space-y-2">
                                    <ChoiceGroup label="Cover style" value={coverStyle} options={COVER_STYLES} onChange={setCoverStyle} />
                                    {coverStyle === 'image' && (
                                        <div className="flex items-center gap-2">
                                            <input ref={coverInputRef} type="file" accept="image/png,image/jpeg" className="hidden" onChange={readImage(2_000_000, 'Cover image', setCoverBackground)} />
                                            <Button type="button" variant="outline" size="sm" onClick={() => coverInputRef.current?.click()}>
                                                <Upload className="h-3.5 w-3.5 mr-1" /> {coverBackground ? 'Replace cover picture' : 'Upload cover picture'}
                                            </Button>
                                            {coverBackground && (
                                                <Button aria-label="Remove cover picture" type="button" variant="ghost" size="sm" className="text-muted-foreground hover:text-destructive" onClick={() => setCoverBackground(null)}>
                                                    <X className="h-3.5 w-3.5" />
                                                </Button>
                                            )}
                                            <span className="text-xs text-muted-foreground">{coverBackground ? 'Darkened so the title stays readable.' : 'Without a picture the cover is dark.'}</span>
                                        </div>
                                    )}
                                </div>

                                <ChoiceGroup label="Density" value={density} options={DENSITIES} onChange={setDensity} />
                            </CardContent>
                        </Card>

                        {/* Page */}
                        <Card className="border-border bg-card">
                            <CardHeader>
                                <CardTitle className="text-foreground text-lg">Page</CardTitle>
                                <CardDescription>Used by both PDF engines</CardDescription>
                            </CardHeader>
                            <CardContent className="space-y-4">
                                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                                    <div className="space-y-1.5 sm:col-span-2">
                                        <Label htmlFor="theme-cover-title" className="text-muted-foreground">Cover title</Label>
                                        <Input id="theme-cover-title" value={coverTitle} onChange={e => setCoverTitle(e.target.value)} className={inputCls} />
                                    </div>
                                    <div className="space-y-1.5">
                                        <Label className="text-muted-foreground">Page size</Label>
                                        <Select value={pageSize} onValueChange={setPageSize}>
                                            <SelectTrigger className={inputCls}><SelectValue /></SelectTrigger>
                                            <SelectContent>
                                                <SelectItem value="letter">US Letter</SelectItem>
                                                <SelectItem value="a4">A4</SelectItem>
                                            </SelectContent>
                                        </Select>
                                    </div>
                                </div>
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                                    <div className="space-y-1.5">
                                        <Label htmlFor="theme-cover-subtitle" className="text-muted-foreground">Cover subtitle</Label>
                                        <Input id="theme-cover-subtitle" value={coverSubtitle} onChange={e => setCoverSubtitle(e.target.value)} placeholder="Optional" className={inputCls} />
                                    </div>
                                    <div className="space-y-1.5">
                                        <Label htmlFor="theme-footer-text" className="text-muted-foreground">Classification label</Label>
                                        <Input id="theme-footer-text" value={footerText} onChange={e => setFooterText(e.target.value)} placeholder="e.g. CONFIDENTIAL" className={inputCls} />
                                    </div>
                                </div>
                                <div className="flex flex-wrap gap-x-6 gap-y-3 pt-1">
                                    {[
                                        { id: 'cover', label: 'Cover page', checked: showCoverPage, set: setShowCoverPage },
                                        { id: 'numbers', label: 'Page numbers', checked: showPageNumbers, set: setShowPageNumbers },
                                        { id: 'xofy', label: 'Show “of N” total', checked: showPageXOfY, set: setShowPageXOfY, disabled: !showPageNumbers },
                                        { id: 'filenames', label: 'Evidence filenames', checked: showEvidenceFilenames, set: setShowEvidenceFilenames },
                                        { id: 'overview', label: 'Risk overview', checked: showRiskOverview, set: setShowRiskOverview },
                                        { id: 'graph', label: 'Attack graph', checked: showAttackGraph, set: setShowAttackGraph },
                                    ].map(t => (
                                        <div key={t.id} className="flex items-center gap-2">
                                            <Switch id={`theme-${t.id}`} checked={t.checked} onCheckedChange={t.set} disabled={t.disabled} />
                                            <Label htmlFor={`theme-${t.id}`} className="text-muted-foreground">{t.label}</Label>
                                        </div>
                                    ))}
                                </div>
                                <p className="text-xs text-muted-foreground">
                                    Risk overview and attack graph appear only when the layout has a Findings section.
                                </p>
                                <div className="pt-1 space-y-2">
                                    <Label className="text-sm font-semibold text-muted-foreground">Header (left / center / right)</Label>
                                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                                        <Input aria-label="Header left" value={headerLeft} onChange={e => setHeaderLeft(e.target.value)} placeholder="Left: engagement name" className={inputCls} />
                                        <Input aria-label="Header center" value={headerCenter} onChange={e => setHeaderCenter(e.target.value)} placeholder="Center" className={inputCls} />
                                        <Input aria-label="Header right" value={headerRight} onChange={e => setHeaderRight(e.target.value)} placeholder="Right: reference and version" className={inputCls} />
                                    </div>
                                    <Label className="text-sm font-semibold text-muted-foreground pt-1 block">Footer (left / center / right)</Label>
                                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                                        <Input aria-label="Footer left" value={footerLeft} onChange={e => setFooterLeft(e.target.value)} placeholder="Left: classification label" className={inputCls} />
                                        <Input aria-label="Footer center" value={footerCenter} onChange={e => setFooterCenter(e.target.value)} placeholder="Center" className={inputCls} />
                                        <Input aria-label="Footer right" value={footerRight} onChange={e => setFooterRight(e.target.value)} placeholder="Right: page number" className={inputCls} />
                                    </div>
                                    <p className="text-xs text-muted-foreground">With a marking profile, its banner carries the classification and the label is left out.</p>
                                </div>
                            </CardContent>
                        </Card>

                        {/* Advanced — token overrides */}
                        <Card className="border-border bg-card">
                            <CardHeader>
                                <div className="flex items-start justify-between gap-3">
                                    <div>
                                        <CardTitle className="text-foreground text-lg flex items-center gap-2">
                                            <SlidersHorizontal className="h-4 w-4 text-muted-foreground" /> Advanced
                                        </CardTitle>
                                        <CardDescription>Override a single design token when a brand guide insists. Low contrast is allowed, with a warning.</CardDescription>
                                    </div>
                                    <Button type="button" variant="outline" size="sm" className="gap-1 shrink-0" onClick={addOverride} disabled={!tokenNames.length}>
                                        <Plus className="h-3.5 w-3.5" /> Add override
                                    </Button>
                                </div>
                            </CardHeader>
                            <CardContent className="space-y-3">
                                {overrides.length === 0 && <p className="text-sm text-muted-foreground">No overrides: the look is derived from the choices above.</p>}
                                {overrides.map(o => {
                                    const isFont = FONT_TOKENS.has(o.name);
                                    const derived = tokens[o.name];
                                    const isColour = !isFont && (derived?.startsWith('#') || derived === 'transparent');
                                    const rowWarnings = warnings.filter(w => w.token === o.name);
                                    return (
                                        <div key={o.key} className="rounded-lg border border-border p-3 space-y-2">
                                            <div className="flex flex-wrap items-center gap-2">
                                                <Select value={o.name || undefined} onValueChange={(n) => setOverride(o.key, { name: n, value: tokens[n] ?? '' })}>
                                                    <SelectTrigger aria-label="Token" className={cn(inputCls, 'w-52 font-mono text-xs')}><SelectValue placeholder="Token" /></SelectTrigger>
                                                    <SelectContent>
                                                        {tokenNames.map(n => (
                                                            <SelectItem key={n} value={n} disabled={n !== o.name && usedNames.has(n)} className="font-mono text-xs">--{n}</SelectItem>
                                                        ))}
                                                    </SelectContent>
                                                </Select>
                                                {isFont ? (
                                                    <Select value={o.value} onValueChange={(v) => setOverride(o.key, { value: v })}>
                                                        <SelectTrigger aria-label="Font pair" className={cn(inputCls, 'w-40')}><SelectValue placeholder="Font pair" /></SelectTrigger>
                                                        <SelectContent>
                                                            {FONT_PAIRS.map(f => <SelectItem key={f.value} value={f.value}>{f.label}</SelectItem>)}
                                                        </SelectContent>
                                                    </Select>
                                                ) : isColour ? (
                                                    <ColorField label="Override colour" value={o.value} onChange={(v) => setOverride(o.key, { value: v })} />
                                                ) : (
                                                    <Input aria-label="Value" value={o.value} onChange={e => setOverride(o.key, { value: e.target.value })}
                                                        className={cn(inputCls, 'w-32 font-mono text-sm')} maxLength={12} />
                                                )}
                                                <Button aria-label="Remove override" type="button" variant="ghost" size="icon" className="ml-auto h-8 w-8 text-muted-foreground hover:text-destructive" onClick={() => removeOverride(o.key)}>
                                                    <X className="h-4 w-4" />
                                                </Button>
                                            </div>
                                            {rowWarnings.map((w, i) => <WarningLine key={i} w={w} />)}
                                        </div>
                                    );
                                })}
                            </CardContent>
                        </Card>

                        {/* Legacy — old engine only */}
                        <Card className="border-border bg-card">
                            <CardContent className="pt-4">
                                <CollapsibleSection title="Legacy (old engine)" icon={History} iconColor="text-muted-foreground" defaultOpen={false}>
                                    <div className="space-y-6 pt-3">
                                        <p className="text-xs text-muted-foreground">
                                            For PDFs these only affect the Classic engine (the previous engine, selectable per report for one release as a fallback); the new engine and the preview ignore them. The HTML and Word reports still take their brand and severity colours from here.
                                        </p>
                                        <div className="space-y-1.5">
                                            <Label className="text-sm text-muted-foreground">Preset palette</Label>
                                            <Select value="" onValueChange={(n) => {
                                                const p = PALETTES.find(p => p.name === n);
                                                if (!p) return;
                                                setPrimaryColor(p.primary); setSecondaryColor(p.secondary);
                                                setHeaderTextColor(p.headerText); setBodyTextColor(p.bodyText);
                                                setTableHeaderBg(p.tableHeaderBg); setTableHeaderText(p.tableHeaderText);
                                            }}>
                                                <SelectTrigger className={inputCls}><SelectValue placeholder="Choose a palette…" /></SelectTrigger>
                                                <SelectContent>
                                                    {PALETTES.map(p => (
                                                        <SelectItem key={p.name} value={p.name}>
                                                            <span className="flex items-center gap-2">
                                                                <span className="flex gap-0.5">
                                                                    {[p.primary, p.secondary, p.tableHeaderBg].map((c, i) => (
                                                                        <span key={i} className="inline-block w-3 h-3 rounded-sm border border-border" style={{ backgroundColor: c }} />
                                                                    ))}
                                                                </span>
                                                                {p.name}
                                                            </span>
                                                        </SelectItem>
                                                    ))}
                                                </SelectContent>
                                            </Select>
                                        </div>
                                        <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-6 gap-y-5">
                                            <ColorField label="Primary / Accent" value={primaryColor} onChange={setPrimaryColor} />
                                            <ColorField label="Secondary" value={secondaryColor} onChange={setSecondaryColor} />
                                            <ColorField label="Section Headings" value={headerTextColor} onChange={setHeaderTextColor} />
                                            <ColorField label="Body Text" value={bodyTextColor} onChange={setBodyTextColor} />
                                            <ColorField label="Table Header BG" value={tableHeaderBg} onChange={setTableHeaderBg} />
                                            <ColorField label="Table Header Text" value={tableHeaderText} onChange={setTableHeaderText} />
                                            <ColorField label="Critical" value={sevCritical} onChange={setSevCritical} />
                                            <ColorField label="High" value={sevHigh} onChange={setSevHigh} />
                                            <ColorField label="Medium" value={sevMedium} onChange={setSevMedium} />
                                            <ColorField label="Low" value={sevLow} onChange={setSevLow} />
                                            <ColorField label="Info" value={sevInfo} onChange={setSevInfo} />
                                            <ColorField label="Alt Row Background" value={tableAltRowBg} onChange={setTableAltRowBg} />
                                            <ColorField label="Grid Lines" value={tableGridColor} onChange={setTableGridColor} />
                                        </div>
                                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                                            <div className="space-y-1.5">
                                                <Label className="text-muted-foreground">Font family</Label>
                                                <Select value={fontFamily} onValueChange={setFontFamily}>
                                                    <SelectTrigger className={inputCls}><SelectValue /></SelectTrigger>
                                                    <SelectContent>
                                                        <SelectItem value="Helvetica">Helvetica</SelectItem>
                                                        <SelectItem value="Times-Roman">Times Roman</SelectItem>
                                                        <SelectItem value="Courier">Courier</SelectItem>
                                                    </SelectContent>
                                                </Select>
                                            </div>
                                            <div className="space-y-1.5">
                                                <Label htmlFor="legacy-body-size" className="text-muted-foreground">Body size (pt)</Label>
                                                <Input id="legacy-body-size" type="number" min={8} max={16} value={fontSizeBody} onChange={e => setFontSizeBody(Number(e.target.value))} className={inputCls} />
                                            </div>
                                            <div className="space-y-1.5">
                                                <Label htmlFor="legacy-heading-size" className="text-muted-foreground">Heading size (pt)</Label>
                                                <Input id="legacy-heading-size" type="number" min={14} max={36} value={fontSizeHeading} onChange={e => setFontSizeHeading(Number(e.target.value))} className={inputCls} />
                                            </div>
                                        </div>
                                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                                            <div className="space-y-1.5">
                                                <Label className="text-muted-foreground">Cover template</Label>
                                                <Select value={coverTemplate} onValueChange={setCoverTemplate}>
                                                    <SelectTrigger className={inputCls}><SelectValue /></SelectTrigger>
                                                    <SelectContent>
                                                        <SelectItem value="banded">Banded (geometric accents)</SelectItem>
                                                        <SelectItem value="minimal">Minimal (clean)</SelectItem>
                                                        <SelectItem value="full_bleed_image">Full-bleed image</SelectItem>
                                                        <SelectItem value="classified">Classified (banner frame)</SelectItem>
                                                    </SelectContent>
                                                </Select>
                                            </div>
                                            <div className="space-y-1.5">
                                                <Label htmlFor="legacy-header-text" className="text-muted-foreground">Header text</Label>
                                                <Input id="legacy-header-text" value={headerText} onChange={e => setHeaderText(e.target.value)} placeholder="Superseded by the header zones" className={inputCls} />
                                            </div>
                                        </div>
                                        <div className="flex flex-wrap gap-x-6 gap-y-3">
                                            {[
                                                { id: 'zebra', label: 'Zebra striping', checked: tableZebra, set: setTableZebra },
                                                { id: 'titlebg', label: 'Title background block', checked: showSectionTitleBackground, set: setShowSectionTitleBackground },
                                                { id: 'sevbar', label: 'Finding severity bar', checked: showFindingSeverityBar, set: setShowFindingSeverityBar },
                                            ].map(t => (
                                                <div key={t.id} className="flex items-center gap-2">
                                                    <Switch id={`legacy-${t.id}`} checked={t.checked} onCheckedChange={t.set} />
                                                    <Label htmlFor={`legacy-${t.id}`} className="text-muted-foreground">{t.label}</Label>
                                                </div>
                                            ))}
                                        </div>
                                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                            <Input aria-label="Reference" value={reportReference} onChange={e => setReportReference(e.target.value)} placeholder="Reference #" className={inputCls} />
                                            <Input aria-label="Version" value={reportVersion} onChange={e => setReportVersion(e.target.value)} placeholder="Version" className={inputCls} />
                                        </div>
                                        <p className="text-xs text-muted-foreground">
                                            Reference and version are set per report now (in the generator and when issuing); these are only used by reports that set none. Deprecated: leave them blank.
                                        </p>
                                    </div>
                                </CollapsibleSection>
                            </CardContent>
                        </Card>
                    </div>

                    {/* Right column — real pages */}
                    <div className="xl:col-span-2 min-w-0">
                        <Card className="border-border bg-card xl:sticky xl:top-24">
                            <CardHeader className="pb-3">
                                <div className="flex items-start justify-between gap-3">
                                    <div>
                                        <CardTitle className="text-foreground text-lg flex items-center gap-2">
                                            <Eye className="h-4 w-4 text-muted-foreground" /> Preview
                                            {previewBusy && <Spinner className="text-muted-foreground" label="Rendering" />}
                                        </CardTitle>
                                        <CardDescription>Real pages from the new PDF engine, with a fictional sample report.</CardDescription>
                                    </div>
                                    <Select value={previewProfile} onValueChange={setPreviewProfile}>
                                        <SelectTrigger aria-label="Marking profile for the preview" className={cn(inputCls, 'w-40 text-xs')}><SelectValue /></SelectTrigger>
                                        <SelectContent>
                                            <SelectItem value={NO_PROFILE}>No marking</SelectItem>
                                            {(markingProfiles ?? []).map(p => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}
                                        </SelectContent>
                                    </Select>
                                </div>
                            </CardHeader>
                            <CardContent className="space-y-3">
                                <p className="text-xs text-muted-foreground">
                                    This look applies to reports built with the new PDF engine. The current engine keeps the legacy look until the switch.
                                </p>
                                {warnings.length > 0 && (
                                    <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 space-y-1" role="status">
                                        {warnings.map((w, i) => <WarningLine key={i} w={w} />)}
                                    </div>
                                )}
                                {previewError && (
                                    <p className="text-sm text-destructive" role="alert">{previewError}</p>
                                )}
                                <div className={cn('max-h-[calc(100vh-16rem)] overflow-y-auto rounded-lg bg-slate-800 p-3 space-y-3 transition-opacity',
                                    previewBusy && preview.data ? 'opacity-70' : '')}>
                                    {!preview.data && !previewError && (
                                        <div className="flex flex-col items-center justify-center h-80 gap-2 text-slate-300">
                                            <Spinner size="lg" />
                                            <span className="text-sm">Rendering pages…</span>
                                        </div>
                                    )}
                                    {preview.data?.pages.map(p => (
                                        <img key={p.number} src={p.image} width={p.width} height={p.height}
                                            alt={`Preview page ${p.number}`} className="w-full h-auto rounded-sm shadow-md bg-white" />
                                    ))}
                                </div>
                                {preview.data && (
                                    <p className="text-xs text-muted-foreground">
                                        Showing {preview.data.pages.length} of {preview.data.page_count} pages · rendered in {(preview.data.render_ms / 1000).toFixed(1)} s
                                    </p>
                                )}
                            </CardContent>
                        </Card>
                    </div>
                </div>
            </div>
            </div>
        </DashboardLayout>
    );
}
