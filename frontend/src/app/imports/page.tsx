/**
 * imports/page.tsx — Scanner Import Wizard
 *
 * Three-step import flow for ingesting scanner output files into
 * an engagement:
 *
 * **Step 1 — Upload**: Drag-and-drop zone with engagement selector
 * and supported format badges (Nessus, Burp, Nuclei, Nmap, httpx, NetExec).
 *
 * **Step 2 — Preview**: Two-tab view (Assets / Findings) showing
 * parsed results with duplicate indicators, severity badges, and
 * select/deselect checkboxes. Summary cards show counts and
 * severity distribution.
 *
 * **Step 3 — Results**: Animated counters for assets/findings
 * created/skipped, with links to the engagement, "View what this created"
 * and "Undo import" (also on every scan-history row).
 */
'use client';

import { activate } from '@/lib/a11y';
import { ListPagination } from '@/components/ui/list-pagination';
import { toSkipLimit } from '@/lib/list-params';
import { Fragment, useState, useRef, useCallback, useMemo, useEffect } from 'react';
import { UserName } from '@/components/ui/user-name';
import { useSearchParams } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { useEngagements } from '@/lib/hooks/use-engagements';
import { usePermission } from '@/lib/hooks/use-permissions';
import {
    usePreviewImport, useCommitImport, useScanImports, type PreviewResponse, type CommitResponse,
    type ScanImport, type PreviewAsset, type PreviewFinding,
} from '@/lib/hooks/use-imports';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { Switch } from '@/components/ui/switch';
import {
    Upload, FileUp, AlertTriangle, CheckCircle2, XCircle, ArrowRight, ArrowLeft, Server, Bug, Link2, Layers,
    RefreshCw, ChevronDown, Search, Terminal, Copy, Clock, History,
    type LucideIcon,
} from 'lucide-react';
import { cn, parseUTCDate, formatBytes } from '@/lib/utils';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { apiErrorMessage } from '@/lib/api';
import { SEVERITY_BADGE as SEV_COLORS } from '@/lib/severity';
import { copyText } from '@/lib/clipboard';
import { Spinner } from '@/components/ui/spinner';
import { formatDate, formatDateTime } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { ImportProvenance } from '@/components/imports/import-provenance';
import { QueryError } from '@/components/ui/query-error';

/* ── Severity badge helper ──────────────────────────────────────── */


function SeverityBadge({ severity }: { severity: string }) {
    return (
        <Badge className={cn('text-[10px] font-bold uppercase border', SEV_COLORS[severity] || SEV_COLORS.INFO)}>
            {severity}
        </Badge>
    );
}

/* ── Tool/format badges ─────────────────────────────────────────── */

const TOOL_BADGES: Record<string, { label: string; color: string }> = {
    nessus: { label: 'Nessus', color: 'bg-green-500/20 text-green-400 border-green-500/30' },
    burp: { label: 'Burp Suite', color: 'bg-orange-500/20 text-orange-400 border-orange-500/30' },
    nuclei: { label: 'Nuclei', color: 'bg-purple-500/20 text-purple-400 border-purple-500/30' },
    nmap: { label: 'Nmap', color: 'bg-cyan-500/20 text-cyan-400 border-cyan-500/30' },
    httpx: { label: 'httpx', color: 'bg-sky-500/20 text-sky-400 border-sky-500/30' },
    nxc: { label: 'NetExec', color: 'bg-rose-500/20 text-rose-400 border-rose-500/30' },
};

/* ── Supported format badges ────────────────────────────────────── */

const FORMATS = [
    { ext: '.nessus', tool: 'Nessus', color: 'text-green-400' },
    { ext: '.xml', tool: 'Burp Suite / Nmap', color: 'text-orange-400' },
    { ext: '.json / .jsonl', tool: 'Nuclei / httpx', color: 'text-purple-400' },
    { ext: '.txt / .log', tool: 'NetExec (nxc)', color: 'text-rose-400' },
];

/* ── Step Indicator ─────────────────────────────────────────────── */

function StepIndicator({ current }: { current: number }) {
    const steps = ['Upload', 'Preview', 'Results'];
    return (
        <div className="flex items-center gap-2">
            {steps.map((label, i) => (
                <div key={label} className="flex items-center gap-2">
                    <div className={cn(
                        'flex items-center gap-2 rounded-full px-3 py-1 text-xs font-bold transition-all duration-300',
                        i === current
                            ? 'bg-primary text-primary-foreground shadow-lg shadow-primary/20'
                            : i < current
                                ? 'bg-green-500/20 text-green-400'
                                : 'bg-slate-800 text-slate-500'
                    )}>
                        {i < current ? (
                            <CheckCircle2 className="h-3.5 w-3.5" />
                        ) : (
                            <span className="w-4 text-center">{i + 1}</span>
                        )}
                        {label}
                    </div>
                    {i < steps.length - 1 && (
                        <ArrowRight className={cn('h-3.5 w-3.5', i < current ? 'text-green-500' : 'text-slate-700')} />
                    )}
                </div>
            ))}
        </div>
    );
}

/* ═══════════════ Main Page ═══════════════ */

/* ── Scan metadata (command + provenance) ───────────────────────── */

interface ScanMetaFields {
    command?: string | null;
    scanner?: string | null;
    version?: string | null;
    started?: string | null;
    finished?: string | null;
    elapsed?: number | null;
    summary?: string | null;
    hostsUp?: number | null;
    hostsDown?: number | null;
    hostsTotal?: number | null;
}

function fmtElapsed(sec?: number | null): string | null {
    if (sec == null) return null;
    if (sec < 60) return `${sec.toFixed(sec < 10 ? 1 : 0)}s`;
    const m = Math.floor(sec / 60);
    const s = Math.round(sec % 60);
    return `${m}m ${s}s`;
}

function ScanMeta({ fields }: { fields: ScanMetaFields }) {
    const hosts = fields.hostsTotal != null
        ? `${fields.hostsUp ?? '?'} up / ${fields.hostsTotal} total`
        : (fields.hostsUp != null ? `${fields.hostsUp} up` : null);
    const scanner = [fields.scanner, fields.version].filter(Boolean).join(' ');
    const rows: [string, string | null][] = [
        ['Scanner', scanner || null],
        ['Started', fields.started || null],
        ['Finished', fields.finished || null],
        ['Elapsed', fmtElapsed(fields.elapsed)],
        ['Hosts', hosts],
    ];
    const hasAny = fields.command || rows.some(([, v]) => v) || fields.summary;
    if (!hasAny) return null;

    return (
        <div className="space-y-2">
            {fields.command && (
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
                    <div className="mb-1 flex items-center justify-between">
                        <span className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-widest text-slate-500">
                            <Terminal className="h-3 w-3" /> Command
                        </span>
                        <button
                            type="button"
                            onClick={async () => { if (await copyText(fields.command || '')) toast.success('Command copied'); }}
                            className="flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                        >
                            <Copy className="h-3 w-3" /> Copy
                        </button>
                    </div>
                    <code className="block overflow-x-auto whitespace-pre-wrap break-all font-mono text-[12px] text-cyan-300">
                        {fields.command}
                    </code>
                </div>
            )}
            <div className="grid grid-cols-2 gap-x-6 gap-y-1 sm:grid-cols-3">
                {rows.filter(([, v]) => v).map(([label, v]) => (
                    <div key={label} className="flex flex-col">
                        <span className="text-[10px] font-bold uppercase tracking-widest text-slate-600">{label}</span>
                        <span className="text-xs text-slate-300">{v}</span>
                    </div>
                ))}
            </div>
            {fields.summary && (
                <p className="text-[11px] italic text-slate-500">{fields.summary}</p>
            )}
        </div>
    );
}

function metaFromPreview(m: Record<string, unknown>): ScanMetaFields {
    const num = (v: unknown) => (typeof v === 'number' ? v : (typeof v === 'string' && v !== '' ? Number(v) : null));
    return {
        command: (m.args as string) || null,
        scanner: (m.scanner as string) || null,
        version: (m.version as string) || null,
        started: (m.start as string) || null,
        finished: (m.finished as string) || null,
        elapsed: num(m.elapsed),
        summary: (m.summary as string) || null,
        hostsUp: num(m.hosts_up),
        hostsDown: num(m.hosts_down),
        hostsTotal: num(m.hosts_total) ?? num(m.total_hosts),
    };
}

function metaFromScan(s: ScanImport): ScanMetaFields {
    return {
        command: s.command,
        scanner: s.scanner,
        version: s.scanner_version,
        started: s.started_at,
        finished: s.finished_at,
        elapsed: s.elapsed_seconds,
        summary: s.summary,
        hostsUp: s.hosts_up,
        hostsDown: s.hosts_down,
        hostsTotal: s.hosts_total,
    };
}

/* ── Scan history (past imports for the engagement) ─────────────── */

function ScanHistoryRow({ scan }: { scan: ScanImport }) {
    const [open, setOpen] = useState(false);
    const tool = TOOL_BADGES[scan.source_tool];
    const counts = [
        scan.assets_created ? `${scan.assets_created} assets` : null,
        scan.assets_merged ? `${scan.assets_merged} merged` : null,
        scan.findings_created ? `${scan.findings_created} findings` : null,
        scan.ports_added ? `${scan.ports_added} ports` : null,
    ].filter(Boolean).join(' · ') || 'no new records';

    return (
        <div className="rounded-lg border border-slate-800 bg-slate-900/40">
            <button
                type="button"
                onClick={() => setOpen((o) => !o)}
                className="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-slate-800/30"
            >
                <ChevronDown className={cn('h-4 w-4 shrink-0 text-slate-500 transition-transform', open && 'rotate-180')} />
                <Badge className={cn('text-[10px] font-bold border', tool?.color || 'bg-slate-700 text-slate-300')}>
                    {tool?.label || scan.source_tool.toUpperCase()}
                </Badge>
                <span className="truncate text-xs text-slate-300" title={scan.filename || undefined}>{scan.filename || 'scan'}</span>
                <span className="ml-auto shrink-0 text-[11px] text-slate-500">{counts}</span>
                {scan.undone_at && (
                    <Badge variant="secondary" className="shrink-0 text-[10px]">Undone</Badge>
                )}
                {scan.created_at && (
                    <span className="hidden shrink-0 items-center gap-1 text-[11px] text-slate-600 sm:flex" title={formatDateTime(parseUTCDate(scan.created_at))}>
                        <Clock className="h-3 w-3" />
                        {formatDate(parseUTCDate(scan.created_at))}
                    </span>
                )}
            </button>
            {open && (
                <div className="border-t border-slate-800/60 p-3">
                    <ScanMeta fields={metaFromScan(scan)} />
                    <div className="mt-2 text-[11px] text-slate-600">
                        Imported by <UserName name={scan.created_by_full_name} username={scan.created_by_username} fallback="unknown" />
                        {scan.created_at && ` · ${formatDateTime(parseUTCDate(scan.created_at))}`}
                        {scan.undone_at && (
                            <> · undone by <UserName name={scan.undone_by_full_name} username={scan.undone_by_username} fallback="unknown" /></>
                        )}
                    </div>
                    <div className="mt-3 border-t border-slate-800/60 pt-3">
                        <ImportProvenance scanImportId={scan.id} engagementId={scan.engagement_id} undoneAt={scan.undone_at} />
                    </div>
                </div>
            )}
        </div>
    );
}

function ScanHistory({ engagementId }: { engagementId: string }) {
    const [scanPage, setScanPage] = useState(1);
    const [scanSize, setScanSize] = useState(25);
    useEffect(() => { setScanPage(1); }, [engagementId]);
    const { data, isLoading, isFetching, isError, error, refetch } = useScanImports(engagementId, toSkipLimit(scanPage, scanSize));
    const scans = data?.rows ?? [];
    const total = data?.total ?? 0;
    if (isError) {
        return (
            <Card className="border-slate-800 bg-slate-900/50">
                <CardContent className="p-4">
                    <QueryError compact title="Couldn't load the scan history" error={error} onRetry={() => { void refetch(); }} />
                </CardContent>
            </Card>
        );
    }
    if (isLoading || total === 0) return null;
    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardContent className="p-4">
                <div className="mb-3 flex items-center gap-2">
                    <History className="h-4 w-4 text-slate-400" />
                    <h3 className="text-sm font-semibold text-white">Scan history</h3>
                    <Badge variant="secondary" className="ml-1 h-4 border-none bg-slate-800 px-1.5 text-[10px] text-slate-400">{total}</Badge>
                </div>
                <div className="space-y-1.5">
                    {scans.map((s) => <ScanHistoryRow key={s.id} scan={s} />)}
                </div>
                <ListPagination
                    page={scanPage} pageSize={scanSize} total={total} isFetching={isFetching}
                    onPageChange={setScanPage} onPageSizeChange={(n) => { setScanSize(n); setScanPage(1); }}
                />
            </CardContent>
        </Card>
    );
}

export default function ImportsPage() {
    const router = useRouter();
    const searchParams = useSearchParams();
    // Pre-scope the wizard to a specific engagement when the URL carries
    // ``?engagement=<id>``. This is how the "Import" button on the
    // engagement detail page opens the wizard scoped — no more picking
    // your way through the engagement dropdown. When set, the wizard
    // hides the selector and shows a back link to the engagement.
    const preScopedEngagementId = searchParams?.get('engagement') || '';

    const { data: engagements = [] } = useEngagements();
    const previewMutation = usePreviewImport();
    const commitMutation = useCommitImport();

    // Wizard state
    const [step, setStep] = useState(0);
    const [selectedEngagement, setSelectedEngagement] = useState(preScopedEngagementId);
    // Importing needs asset_create on the target engagement (the API's check).
    const canImportHere = usePermission(selectedEngagement || undefined, 'asset_create');

    // Sync from URL if it changes after mount (unlikely in practice, but keeps
    // the state honest if a link handler pushes a new ?engagement= param).
    useEffect(() => {
        if (preScopedEngagementId && preScopedEngagementId !== selectedEngagement) {
            setSelectedEngagement(preScopedEngagementId);
        }
        // Intentionally only depends on preScopedEngagementId — we don't want
        // to reset state on every internal selectedEngagement change.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [preScopedEngagementId]);
    const [selectedFile, setSelectedFile] = useState<File | null>(null);
    const [preview, setPreview] = useState<PreviewResponse | null>(null);
    const [result, setResult] = useState<CommitResponse | null>(null);

    // Preview options
    const [importAssets, setImportAssets] = useState(true);
    const [importFindings, setImportFindings] = useState(true);
    const [previewTab, setPreviewTab] = useState<'assets' | 'findings'>('findings');
    const [selectedAssets, setSelectedAssets] = useState<Set<number>>(new Set());
    const [selectedFindings, setSelectedFindings] = useState<Set<number>>(new Set());
    const [searchAssets, setSearchAssets] = useState('');
    const [searchFindings, setSearchFindings] = useState('');
    // Severity filter of the findings tab (empty = all) and expanded rows.
    const [sevFilter, setSevFilter] = useState<Set<string>>(new Set());
    const [expandedAssets, setExpandedAssets] = useState<Set<number>>(new Set());
    const [expandedFindings, setExpandedFindings] = useState<Set<number>>(new Set());

    // Drag state
    const [isDragOver, setIsDragOver] = useState(false);
    const fileInputRef = useRef<HTMLInputElement>(null);

    // ── Handlers ────────────────────────────────────────────────

    const handleFile = useCallback(async (file: File) => {
        setSelectedFile(file);

        // Auto-preview
        try {
            const data = await previewMutation.mutateAsync({
                file,
                engagementId: selectedEngagement || undefined,
            });
            setPreview(data);
            // Select all by default
            setSelectedAssets(new Set(data.assets.map((_, i) => i)));
            setSelectedFindings(new Set(data.findings.map((_, i) => i)));
            // Auto-switch to findings tab if no assets but has findings
            if (data.findings.length > 0 && data.assets.length === 0) {
                setPreviewTab('findings');
            } else if (data.assets.length > 0 && data.findings.length === 0) {
                setPreviewTab('assets');
            } else {
                setPreviewTab('findings');
            }
            setStep(1);
        } catch (err) {
            toast.error('Parse failed', {
                description: apiErrorMessage(err, 'Unknown error'),
            });
        }
    }, [previewMutation, selectedEngagement]);

    // Changing the target engagement on the preview step re-runs the
    // duplicate check against the new engagement. The file parses the same,
    // so the row selections still line up; only the duplicate flags change.
    const previewSeq = useRef(0);
    const changePreviewEngagement = useCallback(async (engagementId: string) => {
        setSelectedEngagement(engagementId);
        if (!selectedFile) return;
        const seq = ++previewSeq.current;
        try {
            const data = await previewMutation.mutateAsync({
                file: selectedFile,
                engagementId: engagementId || undefined,
            });
            if (seq === previewSeq.current) setPreview(data);
        } catch (err) {
            if (seq === previewSeq.current) {
                toast.error('Could not re-check duplicates', {
                    description: apiErrorMessage(err, 'Unknown error'),
                });
            }
        }
    }, [previewMutation, selectedFile]);

    const handleDrop = useCallback((e: React.DragEvent) => {
        e.preventDefault();
        setIsDragOver(false);
        const file = e.dataTransfer.files?.[0];
        if (file) handleFile(file);
    }, [handleFile]);

    const handleCommit = useCallback(async () => {
        if (!selectedFile || !selectedEngagement) return;

        try {
            const data = await commitMutation.mutateAsync({
                file: selectedFile,
                engagementId: selectedEngagement,
                importAssets,
                importFindings,
                assetIndices: importAssets ? Array.from(selectedAssets) : [],
                findingIndices: importFindings ? Array.from(selectedFindings) : [],
            });
            setResult(data);
            setStep(2);
            toast.success('Import complete');
        } catch (err) {
            toast.error('Import failed', {
                description: apiErrorMessage(err, 'Unknown error'),
            });
        }
    }, [selectedFile, selectedEngagement, importAssets, importFindings, selectedAssets, selectedFindings, commitMutation]);

    const handleReset = useCallback(() => {
        setStep(0);
        setSelectedFile(null);
        setPreview(null);
        setResult(null);
        setImportAssets(true);
        setImportFindings(true);
        setSelectedAssets(new Set());
        setSelectedFindings(new Set());
        setSearchAssets('');
        setSearchFindings('');
        setSevFilter(new Set());
        setExpandedAssets(new Set());
        setExpandedFindings(new Set());
    }, []);

    // ── Filtered data ───────────────────────────────────────────

    const filteredAssets = useMemo(() => {
        if (!preview) return [];
        if (!searchAssets) return preview.assets;
        const q = searchAssets.toLowerCase();
        return preview.assets.filter(a =>
            a.name.toLowerCase().includes(q) ||
            a.identifier.toLowerCase().includes(q) ||
            a.asset_type.toLowerCase().includes(q)
        );
    }, [preview, searchAssets]);

    const filteredFindings = useMemo(() => {
        if (!preview) return [];
        const bySev = sevFilter.size ? preview.findings.filter(f => sevFilter.has(f.severity)) : preview.findings;
        if (!searchFindings) return bySev;
        const q = searchFindings.toLowerCase();
        return bySev.filter(f =>
            f.title.toLowerCase().includes(q) ||
            (f.category || '').toLowerCase().includes(q) ||
            f.severity.toLowerCase().includes(q)
        );
    }, [preview, searchFindings, sevFilter]);

    // Severity counts
    const sevCounts = useMemo(() => {
        if (!preview) return {};
        const counts: Record<string, number> = {};
        for (const f of preview.findings) {
            counts[f.severity] = (counts[f.severity] || 0) + 1;
        }
        return counts;
    }, [preview]);

    // ── Engagement name lookup ──────────────────────────────────

    const engagementName = useMemo(() => {
        return engagements.find((e) => e.id === selectedEngagement)?.name || '';
    }, [engagements, selectedEngagement]);

    // ── Render ──────────────────────────────────────────────────

    return (
        <DashboardLayout>
            <PageShell width="medium">
                {/* Header */}
                <PageHeader icon={Upload} title="Import Scanner Output" actions={<>
                    <StepIndicator current={step} />

                </>} />

                {/* ═══ Step 0: Upload ═══ */}
                {step === 0 && (
                    <div className="space-y-4">
                        {/* Engagement Selector — hidden when the URL pre-scopes
                            us to a specific engagement (opened from the
                            engagement detail page). Show a scope pill + back
                            link instead so the operator knows what they're
                            importing into. */}
                        {preScopedEngagementId ? (
                            <Card className="border-primary/30 bg-primary/5">
                                <CardContent className="p-4 flex items-center justify-between gap-3">
                                    <div className="flex items-center gap-2 min-w-0">
                                        <Layers className="h-4 w-4 text-primary shrink-0" />
                                        <div className="min-w-0">
                                            <p className="text-[10px] font-bold text-primary uppercase tracking-wider">
                                                Importing into
                                            </p>
                                            <p className="text-sm text-white font-medium truncate">
                                                {engagementName || '…'}
                                            </p>
                                        </div>
                                    </div>
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        onClick={() => router.push(`/engagements/${preScopedEngagementId}`)}
                                        className="text-slate-400 hover:text-white shrink-0"
                                    >
                                        <ArrowLeft className="h-4 w-4 mr-1" />
                                        Back to engagement
                                    </Button>
                                </CardContent>
                            </Card>
                        ) : (
                            <Card className="border-slate-800 bg-slate-900/50">
                                <CardContent className="p-4">
                                    <label className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-2 block">
                                        Target Engagement
                                    </label>
                                    <select
                                        value={selectedEngagement}
                                        onChange={(e) => setSelectedEngagement(e.target.value)}
                                        className="w-full rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-white focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
                                    >
                                        <option value="">Select an engagement...</option>
                                        {engagements.map((eng) => (
                                            <option key={eng.id} value={eng.id}>{eng.name}</option>
                                        ))}
                                    </select>
                                </CardContent>
                            </Card>
                        )}

                        {/* Drop Zone */}
                        <div
                            onDragOver={(e) => { e.preventDefault(); setIsDragOver(true); }}
                            onDragLeave={() => setIsDragOver(false)}
                            onDrop={handleDrop}
                            {...activate(() => fileInputRef.current?.click())}
                            aria-label="Choose a scan file to import"
                            className={cn(
                                'relative cursor-pointer rounded-xl border-2 border-dashed transition-all duration-300 p-16 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                                isDragOver
                                    ? 'border-primary bg-primary/5 shadow-lg shadow-primary/10'
                                    : 'border-slate-700 bg-slate-900/30 hover:border-slate-600 hover:bg-slate-900/50',
                                previewMutation.isPending && 'pointer-events-none opacity-60',
                            )}
                        >
                            <input
                                ref={fileInputRef}
                                type="file"
                                className="hidden"
                                accept=".nessus,.xml,.json,.jsonl,.txt,.log"
                                onChange={(e) => {
                                    const file = e.target.files?.[0];
                                    if (file) handleFile(file);
                                }}
                            />

                            <div className="flex flex-col items-center gap-4">
                                {previewMutation.isPending ? (
                                    <>
                                        <div className="w-16 h-16 rounded-2xl bg-primary/10 flex items-center justify-center">
                                            <Spinner size="xl" className="text-primary" />
                                        </div>
                                        <p className="text-slate-300 font-medium">Parsing file...</p>
                                    </>
                                ) : (
                                    <>
                                        <div className={cn(
                                            'w-16 h-16 rounded-2xl flex items-center justify-center transition-all duration-300',
                                            isDragOver
                                                ? 'bg-primary/20 scale-110'
                                                : 'bg-slate-800'
                                        )}>
                                            <FileUp className={cn(
                                                'h-8 w-8 transition-colors',
                                                isDragOver ? 'text-primary' : 'text-slate-500'
                                            )} />
                                        </div>
                                        <div className="text-center">
                                            <p className="text-slate-300 font-medium">
                                                Drop a scanner output file here, or click to browse
                                            </p>
                                            <p className="text-slate-600 text-sm mt-1">
                                                Supports Nessus, Burp Suite, Nuclei, Nmap, httpx and NetExec
                                            </p>
                                        </div>
                                    </>
                                )}
                            </div>
                        </div>

                        {/* Format badges */}
                        <div className="flex items-center gap-3 flex-wrap">
                            <span className="text-[10px] font-bold text-slate-600 uppercase tracking-widest">
                                Supported Formats
                            </span>
                            {FORMATS.map((f) => (
                                <Badge
                                    key={f.ext}
                                    className="bg-slate-800/50 border border-slate-700/50 text-slate-400 text-[10px] font-mono"
                                >
                                    <span className={f.color}>{f.ext}</span>
                                    <span className="text-slate-600 ml-1.5">{f.tool}</span>
                                </Badge>
                            ))}
                        </div>

                        <p className="text-[11px] text-slate-500">
                            The uploaded scan file is automatically saved to the engagement as
                            evidence (excluded from the report) so the original source is kept on record.
                        </p>

                        {/* Past scans for this engagement — command + metadata, revisitable */}
                        {selectedEngagement && <ScanHistory engagementId={selectedEngagement} />}
                    </div>
                )}

                {/* ═══ Step 1: Preview ═══ */}
                {step === 1 && preview && (
                    <div className="space-y-4">
                        {/* Source tool + metadata */}
                        <Card className="border-slate-800 bg-slate-900/50">
                            <CardContent className="p-4">
                                <div className="flex items-center justify-between">
                                    <div className="flex items-center gap-3">
                                        <Badge className={cn('text-xs font-bold border', TOOL_BADGES[preview.source_tool]?.color || 'bg-slate-700 text-slate-300')}>
                                            {TOOL_BADGES[preview.source_tool]?.label || preview.source_tool.toUpperCase()}
                                        </Badge>
                                        <span className="text-sm text-slate-400">
                                            {selectedFile?.name}
                                        </span>
                                        <span className="text-xs text-slate-600">
                                            ({formatBytes(selectedFile?.size ?? 0)})
                                        </span>
                                    </div>
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        className="text-slate-400 hover:text-white h-7 text-xs"
                                        onClick={handleReset}
                                    >
                                        <RefreshCw className="h-3.5 w-3.5 mr-1" /> Change File
                                    </Button>
                                </div>

                                {/* Warnings */}
                                {preview.warnings.length > 0 && (
                                    <div className="mt-3 rounded-lg bg-amber-500/10 border border-amber-500/20 px-3 py-2">
                                        <div className="flex items-center gap-2 text-amber-400 text-xs font-bold mb-1">
                                            <AlertTriangle className="h-3.5 w-3.5" /> Parser Warnings
                                        </div>
                                        {preview.warnings.map((w, i) => (
                                            <p key={i} className="text-xs text-amber-300/70">{w}</p>
                                        ))}
                                    </div>
                                )}
                            </CardContent>
                        </Card>

                        {/* Scan command + metadata (nmap args, scanner, timing, hosts) */}
                        {preview.metadata && Object.keys(preview.metadata).length > 0 && (
                            <Card className="border-slate-800 bg-slate-900/50">
                                <CardContent className="p-4">
                                    <ScanMeta fields={metaFromPreview(preview.metadata)} />
                                </CardContent>
                            </Card>
                        )}

                        {/* Summary strip */}
                        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                            <StatCard icon={Server} label="Assets" value={preview.assets.length} color="cyan" />
                            <StatCard icon={Bug} label="Findings" value={preview.findings.length} color="red" />
                            <StatCard icon={Layers} label="Ports" value={preview.assets.reduce((t, a) => t + a.ports.length, 0)} color="blue" />
                            <StatCard icon={Link2} label="Duplicates" value={preview.assets.filter(a => a.is_duplicate).length + preview.findings.filter(f => f.is_duplicate).length} color="amber" />
                            <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-3">
                                <div className="text-[10px] font-bold text-slate-500 uppercase tracking-wider mb-1.5">Severity</div>
                                <div className="flex items-center gap-1.5 flex-wrap">
                                    {['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'].map(s => (
                                        sevCounts[s] ? (
                                            <Badge key={s} className={cn('text-[9px] border', SEV_COLORS[s])}>
                                                {s.slice(0, 1)}: {sevCounts[s]}
                                            </Badge>
                                        ) : null
                                    ))}
                                    {Object.keys(sevCounts).length === 0 && (
                                        <span className="text-xs text-slate-600">No findings</span>
                                    )}
                                </div>
                            </div>
                        </div>

                        {/* Import toggles */}
                        <div className="flex items-center gap-6">
                            <label className="flex items-center gap-2 cursor-pointer">
                                <Switch checked={importAssets} onCheckedChange={setImportAssets} />
                                <span className="text-sm text-slate-300">Import Assets</span>
                                <Badge className="bg-slate-800 text-slate-400 text-[10px]">{selectedAssets.size} selected</Badge>
                            </label>
                            <label className="flex items-center gap-2 cursor-pointer">
                                <Switch checked={importFindings} onCheckedChange={setImportFindings} />
                                <span className="text-sm text-slate-300">Import Findings</span>
                                <Badge className="bg-slate-800 text-slate-400 text-[10px]">{selectedFindings.size} selected</Badge>
                            </label>
                        </div>

                        {/* Tab bar */}
                        <div className="flex items-center gap-1 border-b border-slate-800">
                            <button
                                onClick={() => setPreviewTab('findings')}
                                className={cn(
                                    'px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px',
                                    previewTab === 'findings'
                                        ? 'border-red-500 text-white'
                                        : 'border-transparent text-slate-500 hover:text-slate-300'
                                )}
                            >
                                <Bug className="h-3.5 w-3.5 inline mr-1.5 -mt-0.5" />
                                Findings ({preview.findings.length})
                            </button>
                            <button
                                onClick={() => setPreviewTab('assets')}
                                className={cn(
                                    'px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px',
                                    previewTab === 'assets'
                                        ? 'border-cyan-500 text-white'
                                        : 'border-transparent text-slate-500 hover:text-slate-300'
                                )}
                            >
                                <Server className="h-3.5 w-3.5 inline mr-1.5 -mt-0.5" />
                                Assets ({preview.assets.length})
                            </button>
                        </div>

                        {/* Table content */}
                        {previewTab === 'findings' && (
                            <div className="space-y-2">
                                {/* Search + select all */}
                                <div className="flex items-center gap-3">
                                    <div className="relative flex-1">
                                        <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-500" />
                                        <input
                                            value={searchFindings}
                                            onChange={(e) => setSearchFindings(e.target.value)}
                                            placeholder="Search findings…"
                                            className="w-full rounded-lg border border-slate-800 bg-slate-900/50 pl-9 pr-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-primary focus:outline-none"
                                        />
                                    </div>
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        className="text-xs text-slate-400 h-7"
                                        onClick={() => {
                                            if (selectedFindings.size === preview.findings.length) {
                                                setSelectedFindings(new Set());
                                            } else {
                                                setSelectedFindings(new Set(preview.findings.map((_, i) => i)));
                                            }
                                        }}
                                    >
                                        {selectedFindings.size === preview.findings.length ? 'Deselect All' : 'Select All'}
                                    </Button>
                                    <DeselectDuplicates
                                        items={preview.findings} selected={selectedFindings} onChange={setSelectedFindings}
                                    />
                                </div>
                                <div className="flex flex-wrap items-center gap-1.5">
                                    <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Severity</span>
                                    {['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'].map(sv => (
                                        <button
                                            key={sv}
                                            type="button"
                                            aria-pressed={sevFilter.has(sv)}
                                            onClick={() => setSevFilter(prev => {
                                                const next = new Set(prev);
                                                if (next.has(sv)) next.delete(sv); else next.add(sv);
                                                return next;
                                            })}
                                            className={cn(
                                                'rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase transition-opacity',
                                                SEV_COLORS[sv],
                                                sevFilter.size > 0 && !sevFilter.has(sv) && 'opacity-40',
                                            )}
                                        >
                                            {sv} {sevCounts[sv] ?? 0}
                                        </button>
                                    ))}
                                    {sevFilter.size > 0 && (
                                        <button type="button" onClick={() => setSevFilter(new Set())}
                                            className="text-[11px] text-slate-500 hover:text-slate-300">
                                            Clear
                                        </button>
                                    )}
                                </div>

                                {/* Findings table */}
                                <div className="rounded-xl border border-slate-800 overflow-hidden">
                                    <table className="w-full">
                                        <thead>
                                            <tr className="bg-slate-900/80 text-left">
                                                <th className="w-16 px-3 py-2"></th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider">Title</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-24">Severity</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-32">Category</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-16 text-center">CVSS</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-20 text-center">Assets</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-44">Status</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-800/50">
                                            {filteredFindings.map((f) => (
                                                <Fragment key={f.index}>
                                                <tr
                                                    className={cn(
                                                        'transition-colors hover:bg-slate-800/30',
                                                        f.is_duplicate && 'opacity-80'
                                                    )}
                                                >
                                                    <td className="px-3 py-2">
                                                        <div className="flex items-center gap-1">
                                                        <ExpandButton open={expandedFindings.has(f.index)} label={f.title}
                                                            onToggle={() => setExpandedFindings(prev => toggled(prev, f.index))} />
                                                        <input
                                                            type="checkbox"
                                                            checked={selectedFindings.has(f.index)}
                                                            onChange={() => {
                                                                setSelectedFindings(prev => {
                                                                    const next = new Set(prev);
                                                                    next.has(f.index) ? next.delete(f.index) : next.add(f.index);
                                                                    return next;
                                                                });
                                                            }}
                                                            aria-label={`Import ${f.title}`}
                                                            className="rounded border-slate-600 bg-slate-800 text-primary focus:ring-primary"
                                                        />
                                                        </div>
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <span className="text-sm text-white line-clamp-1">{f.title}</span>
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <SeverityBadge severity={f.severity} />
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <span className="text-xs text-slate-400 line-clamp-1">{f.category || '—'}</span>
                                                    </td>
                                                    <td className="px-3 py-2 text-center">
                                                        <span className="text-xs text-slate-300 font-mono">
                                                            {f.cvss_score != null ? f.cvss_score.toFixed(1) : '—'}
                                                        </span>
                                                    </td>
                                                    <td className="px-3 py-2 text-center">
                                                        <span className="text-xs text-slate-400">{f.affected_asset_count}</span>
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <DuplicateNote finding={f} />
                                                    </td>
                                                </tr>
                                                {expandedFindings.has(f.index) && (
                                                    <tr className="bg-slate-950/40">
                                                        <td colSpan={7} className="px-4 py-3">
                                                            <FindingDetails finding={f} />
                                                        </td>
                                                    </tr>
                                                )}
                                                </Fragment>
                                            ))}
                                        </tbody>
                                    </table>
                                    {filteredFindings.length === 0 && (
                                        <div className="py-12 text-center text-slate-600">
                                            <Bug className="h-8 w-8 mx-auto mb-2 opacity-40" />
                                            <p className="text-sm">{searchFindings ? 'No matching findings' : 'No findings found in this file'}</p>
                                        </div>
                                    )}
                                </div>
                            </div>
                        )}

                        {previewTab === 'assets' && (
                            <div className="space-y-2">
                                {/* Search + select all */}
                                <div className="flex items-center gap-3">
                                    <div className="relative flex-1">
                                        <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-500" />
                                        <input
                                            value={searchAssets}
                                            onChange={(e) => setSearchAssets(e.target.value)}
                                            placeholder="Search assets…"
                                            className="w-full rounded-lg border border-slate-800 bg-slate-900/50 pl-9 pr-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-primary focus:outline-none"
                                        />
                                    </div>
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        className="text-xs text-slate-400 h-7"
                                        onClick={() => {
                                            if (selectedAssets.size === preview.assets.length) {
                                                setSelectedAssets(new Set());
                                            } else {
                                                setSelectedAssets(new Set(preview.assets.map((_, i) => i)));
                                            }
                                        }}
                                    >
                                        {selectedAssets.size === preview.assets.length ? 'Deselect All' : 'Select All'}
                                    </Button>
                                    <DeselectDuplicates
                                        items={preview.assets} selected={selectedAssets} onChange={setSelectedAssets}
                                    />
                                </div>

                                {/* Assets table */}
                                <div className="rounded-xl border border-slate-800 overflow-hidden">
                                    <table className="w-full">
                                        <thead>
                                            <tr className="bg-slate-900/80 text-left">
                                                <th className="w-16 px-3 py-2"></th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider">Name</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-28">Type</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider">Identifier</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-16 text-center">Ports</th>
                                                <th className="px-3 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider w-44">Status</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-800/50">
                                            {filteredAssets.map((a) => (
                                                <Fragment key={a.index}>
                                                <tr
                                                    className={cn(
                                                        'transition-colors hover:bg-slate-800/30',
                                                        a.is_duplicate && 'opacity-80'
                                                    )}
                                                >
                                                    <td className="px-3 py-2">
                                                        <div className="flex items-center gap-1">
                                                        <ExpandButton open={expandedAssets.has(a.index)} label={a.identifier}
                                                            onToggle={() => setExpandedAssets(prev => toggled(prev, a.index))} />
                                                        <input
                                                            type="checkbox"
                                                            checked={selectedAssets.has(a.index)}
                                                            onChange={() => {
                                                                setSelectedAssets(prev => {
                                                                    const next = new Set(prev);
                                                                    next.has(a.index) ? next.delete(a.index) : next.add(a.index);
                                                                    return next;
                                                                });
                                                            }}
                                                            aria-label={`Import ${a.identifier}`}
                                                            className="rounded border-slate-600 bg-slate-800 text-primary focus:ring-primary"
                                                        />
                                                        </div>
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <span className="text-sm text-white line-clamp-1">{a.name}</span>
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <Badge className="bg-slate-800 text-slate-300 text-[10px] border-slate-700">{a.asset_type}</Badge>
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <span className="text-xs text-slate-400 font-mono">{a.identifier}</span>
                                                    </td>
                                                    <td className="px-3 py-2 text-center">
                                                        <span className="text-xs text-slate-400">{a.ports.length}</span>
                                                    </td>
                                                    <td className="px-3 py-2">
                                                        <DuplicateNote asset={a} />
                                                    </td>
                                                </tr>
                                                {expandedAssets.has(a.index) && (
                                                    <tr className="bg-slate-950/40">
                                                        <td colSpan={6} className="px-4 py-3">
                                                            <AssetDetails asset={a} />
                                                        </td>
                                                    </tr>
                                                )}
                                                </Fragment>
                                            ))}
                                        </tbody>
                                    </table>
                                    {filteredAssets.length === 0 && (
                                        <div className="py-12 text-center text-slate-600">
                                            <Server className="h-8 w-8 mx-auto mb-2 opacity-40" />
                                            <p className="text-sm">{searchAssets ? 'No matching assets' : 'No assets found in this file'}</p>
                                        </div>
                                    )}
                                </div>
                            </div>
                        )}

                        {/* Engagement selector & commit */}
                        <div className="flex items-center justify-between pt-2">
                            <div className="flex items-center gap-3">
                                {!selectedEngagement && (
                                    <div className="flex items-center gap-2 text-amber-400 text-xs">
                                        <AlertTriangle className="h-3.5 w-3.5" />
                                        Select an engagement to import into
                                    </div>
                                )}
                                {selectedEngagement && (
                                    <div className="flex items-center gap-2">
                                        <span className="text-xs text-slate-500">Importing to:</span>
                                        <Badge className="bg-primary/10 text-primary border-primary/20 text-xs">
                                            {engagementName}
                                        </Badge>
                                        <select
                                            value={selectedEngagement}
                                            onChange={(e) => { if (e.target.value) void changePreviewEngagement(e.target.value); }}
                                            disabled={previewMutation.isPending}
                                            className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-xs text-white focus:border-primary focus:outline-none"
                                        >
                                            <option value="">Change...</option>
                                            {engagements.map((eng) => (
                                                <option key={eng.id} value={eng.id}>{eng.name}</option>
                                            ))}
                                        </select>
                                    </div>
                                )}
                            </div>
                            <div className="flex items-center gap-2">
                                {selectedEngagement && !canImportHere && (
                                    <span className="text-xs text-muted-foreground">
                                        You need asset_create on this engagement to import.
                                    </span>
                                )}
                                <Button
                                    variant="outline"
                                    className="border-slate-700 text-slate-400 hover:bg-slate-800"
                                    onClick={handleReset}
                                >
                                    <ArrowLeft className="h-4 w-4 mr-1.5" /> Back
                                </Button>
                                <Button
                                    onClick={handleCommit}
                                    {...track('import.upload')}
                                    disabled={
                                        !selectedEngagement ||
                                        !canImportHere ||
                                        commitMutation.isPending ||
                                        (selectedAssets.size === 0 && selectedFindings.size === 0)
                                    }
                                    className="bg-primary hover:bg-primary/90 text-primary-foreground shadow-lg shadow-primary/20"
                                >
                                    {commitMutation.isPending ? (
                                        <><Spinner className="mr-1.5" /> Importing...</>
                                    ) : (
                                        <><Upload className="h-4 w-4 mr-1.5" /> Import {selectedAssets.size + selectedFindings.size} Items</>
                                    )}
                                </Button>
                            </div>
                        </div>
                    </div>
                )}

                {/* ═══ Step 2: Results ═══ */}
                {step === 2 && result && (
                    <div className="space-y-6">
                        {/* Success card */}
                        <Card className="border-green-500/20 bg-green-500/5">
                            <CardContent className="p-6 text-center">
                                <div className="w-16 h-16 rounded-full bg-green-500/10 flex items-center justify-center mx-auto mb-4">
                                    <CheckCircle2 className="h-8 w-8 text-green-400" />
                                </div>
                                <h2 className="text-xl font-bold text-white mb-1">Import Complete</h2>
                                <p className="text-sm text-slate-400">
                                    Successfully imported {preview?.source_tool?.toUpperCase()} scan into <strong>{engagementName}</strong>
                                </p>
                            </CardContent>
                        </Card>

                        {/* Result counters */}
                        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
                            <ResultCard label="Assets Created" value={result.assets_created} color="cyan" />
                            <ResultCard label="Assets Merged" value={result.assets_skipped} color="blue" />
                            <ResultCard label="Findings Created" value={result.findings_created} color="red" />
                            <ResultCard label="Findings Skipped" value={result.findings_skipped} color="amber" />
                            <ResultCard label="Ports Added" value={result.ports_added} color="purple" />
                            <ResultCard label="Asset Links" value={result.finding_asset_links} color="green" />
                        </div>

                        {/* What it created, and undo */}
                        {result.scan_import_id && selectedEngagement && (
                            <Card className="border-slate-800 bg-slate-900/50">
                                <CardContent className="p-4">
                                    <ImportProvenance scanImportId={result.scan_import_id} engagementId={selectedEngagement} />
                                </CardContent>
                            </Card>
                        )}

                        {/* Errors */}
                        {result.errors.length > 0 && (
                            <Card className="border-red-500/20 bg-red-500/5">
                                <CardContent className="p-4">
                                    <div className="flex items-center gap-2 text-red-400 text-xs font-bold mb-2">
                                        <XCircle className="h-3.5 w-3.5" /> Errors ({result.errors.length})
                                    </div>
                                    {result.errors.map((err, i) => (
                                        <p key={i} className="text-xs text-red-300/70">{err}</p>
                                    ))}
                                </CardContent>
                            </Card>
                        )}

                        {/* Actions */}
                        <div className="flex items-center justify-center gap-3 pt-2">
                            <Button
                                variant="outline"
                                className="border-slate-700 text-slate-400 hover:bg-slate-800"
                                onClick={handleReset}
                            >
                                <RefreshCw className="h-4 w-4 mr-1.5" /> Import Another
                            </Button>
                            {selectedEngagement && (
                                <>
                                    <Button
                                        variant="outline"
                                        className="border-cyan-500/30 text-cyan-400 hover:bg-cyan-500/10"
                                        onClick={() => router.push(`/assets?engagement=${selectedEngagement}`)}
                                    >
                                        <Server className="h-4 w-4 mr-1.5" /> View Assets
                                    </Button>
                                    <Button
                                        variant="outline"
                                        className="border-red-500/30 text-red-400 hover:bg-red-500/10"
                                        onClick={() => router.push(`/findings?engagement=${selectedEngagement}`)}
                                    >
                                        <Bug className="h-4 w-4 mr-1.5" /> View Findings
                                    </Button>
                                </>
                            )}
                        </div>
                    </div>
                )}
            </PageShell>
        </DashboardLayout>
    );
}

/* ── Sub-components ──────────────────────────────────────────────── */

function toggled(prev: Set<number>, i: number): Set<number> {
    const next = new Set(prev);
    if (next.has(i)) next.delete(i); else next.add(i);
    return next;
}

function plural(n: number, word: string): string {
    return `${n} ${word}${n === 1 ? '' : 's'}`;
}

/** What importing a duplicate row does, in place of a bare "DUP". */
function DuplicateNote({ asset, finding }: { asset?: PreviewAsset; finding?: PreviewFinding }) {
    if (asset?.is_duplicate) {
        const parts = [
            asset.new_port_count ? `adds ${plural(asset.new_port_count, 'port')}` : null,
            asset.known_port_count ? `updates ${plural(asset.known_port_count, 'known port')}` : null,
        ].filter(Boolean);
        const text = parts.length ? `Merges into existing asset: ${parts.join(', ')}` : 'Already in the engagement; nothing new';
        return <span className="text-[11px] leading-tight text-amber-400">{text}</span>;
    }
    if (finding?.is_duplicate) {
        const text = finding.new_asset_link_count
            ? `Existing finding: links ${plural(finding.new_asset_link_count, 'new host')}`
            : 'Already in the engagement; nothing new';
        return <span className="text-[11px] leading-tight text-amber-400">{text}</span>;
    }
    return <span className="text-[11px] text-slate-500">New</span>;
}

function DeselectDuplicates({ items, selected, onChange }: {
    items: { index: number; is_duplicate: boolean }[];
    selected: Set<number>;
    onChange: (next: Set<number>) => void;
}) {
    const dupSelected = items.filter((x) => x.is_duplicate && selected.has(x.index)).length;
    if (dupSelected === 0) return null;
    return (
        <Button
            variant="ghost"
            size="sm"
            className="h-7 text-xs text-amber-400 hover:text-amber-300"
            onClick={() => onChange(new Set([...selected].filter((i) => !items.find((x) => x.index === i)?.is_duplicate)))}
        >
            Deselect duplicates ({dupSelected})
        </Button>
    );
}

function ExpandButton({ open, label, onToggle }: { open: boolean; label: string; onToggle: () => void }) {
    return (
        <button
            type="button"
            onClick={onToggle}
            aria-expanded={open}
            aria-label={`${open ? 'Collapse' : 'Expand'} ${label}`}
            className="rounded p-0.5 text-slate-500 hover:bg-slate-800 hover:text-slate-300"
        >
            <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', !open && '-rotate-90')} />
        </button>
    );
}

function DetailBlock({ label, text }: { label: string; text?: string | null }) {
    if (!text) return null;
    return (
        <div>
            <div className="text-[10px] font-bold uppercase tracking-widest text-slate-500">{label}</div>
            <p className="max-h-40 overflow-y-auto whitespace-pre-wrap break-words text-xs text-slate-300">{text}</p>
        </div>
    );
}

function FindingDetails({ finding: f }: { finding: PreviewFinding }) {
    return (
        <div className="space-y-2">
            <DetailBlock label="Description" text={f.description} />
            <DetailBlock label="Impact" text={f.impact} />
            <DetailBlock label="Mitigations" text={f.mitigations} />
            <DetailBlock label="References" text={f.references} />
            {f.cvss_vector && <DetailBlock label="CVSS vector" text={f.cvss_vector} />}
            {f.affected_assets.length > 0 && (
                <div>
                    <div className="text-[10px] font-bold uppercase tracking-widest text-slate-500">
                        Hosts ({f.affected_asset_count})
                    </div>
                    <div className="flex flex-wrap gap-1 pt-0.5">
                        {f.affected_assets.map((h, i) => (
                            <span key={`${h}-${i}`} className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">{h}</span>
                        ))}
                        {f.affected_asset_count > f.affected_assets.length && (
                            <span className="text-[11px] text-slate-500">and {f.affected_asset_count - f.affected_assets.length} more</span>
                        )}
                    </div>
                </div>
            )}
        </div>
    );
}

function AssetDetails({ asset: a }: { asset: PreviewAsset }) {
    return (
        <div className="space-y-2">
            <DetailBlock label="Description" text={a.description} />
            {a.ports.length > 0 ? (
                <table className="w-full max-w-2xl text-xs">
                    <thead>
                        <tr className="text-left text-[10px] uppercase tracking-wider text-slate-500">
                            <th className="py-1 pr-3 font-bold">Port</th>
                            <th className="py-1 pr-3 font-bold">State</th>
                            <th className="py-1 pr-3 font-bold">Service</th>
                            <th className="py-1 font-bold">Version</th>
                        </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/50">
                        {a.ports.map((p) => (
                            <tr key={`${p.port_number}/${p.protocol}`}>
                                <td className="py-1 pr-3 font-mono text-slate-300">{p.port_number}/{p.protocol}</td>
                                <td className="py-1 pr-3 text-slate-400">{p.state}</td>
                                <td className="py-1 pr-3 text-slate-300">{p.service_name || '—'}</td>
                                <td className="py-1 text-slate-400">{p.version || '—'}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            ) : (
                <p className="text-xs text-slate-500">No ports.</p>
            )}
        </div>
    );
}

function StatCard({ icon: Icon, label, value, color }: { icon: LucideIcon; label: string; value: number; color: string }) {
    const colorMap: Record<string, string> = {
        cyan: 'text-cyan-400',
        red: 'text-red-400',
        blue: 'text-blue-400',
        amber: 'text-amber-400',
        purple: 'text-purple-400',
        green: 'text-green-400',
    };
    return (
        <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-3">
            <div className="flex items-center gap-2 mb-1">
                <Icon className={cn('h-3.5 w-3.5', colorMap[color])} />
                <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">{label}</span>
            </div>
            <p className={cn('text-2xl font-black', colorMap[color])}>{value}</p>
        </div>
    );
}

function ResultCard({ label, value, color }: { label: string; value: number; color: string }) {
    const colorMap: Record<string, { text: string; bg: string }> = {
        cyan: { text: 'text-cyan-400', bg: 'bg-cyan-500/10' },
        red: { text: 'text-red-400', bg: 'bg-red-500/10' },
        blue: { text: 'text-blue-400', bg: 'bg-blue-500/10' },
        amber: { text: 'text-amber-400', bg: 'bg-amber-500/10' },
        purple: { text: 'text-purple-400', bg: 'bg-purple-500/10' },
        green: { text: 'text-green-400', bg: 'bg-green-500/10' },
    };
    const c = colorMap[color] || colorMap.cyan;
    return (
        <div className={cn('rounded-xl border border-slate-800 p-4 text-center', c.bg)}>
            <p className={cn('text-3xl font-black', c.text)}>{value}</p>
            <p className="text-[10px] font-bold text-slate-500 uppercase tracking-wider mt-1">{label}</p>
        </div>
    );
}
