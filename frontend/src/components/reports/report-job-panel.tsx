'use client';

/**
 * The Reporting tab's render job: where it is (queued, its place in the
 * queue, what it is building), its files with Download (and Preview for one
 * file), what was saved to the engagement, Cancel while it runs. Also the
 * "several files" picker (full report + executive brief + findings
 * spreadsheet + attestation letter).
 */
import { AlertTriangle, CheckCircle, Clock, Download, Eye, FileArchive, Paperclip, Plus, Trash2, X, XCircle } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Switch } from '@/components/ui/switch';
import { cn, formatBytes } from '@/lib/utils';
import { formatTime } from '@/lib/dates';
import {
    BUNDLE_EXTRAS, formatWord, isActive, jobStatusText,
    type BundleChoices, type BundleExtraKey, type ReportJob, type ReportJobFile,
} from '@/lib/report-jobs';

export function ReportJobPanel({ job, onCancel, onClear, onDownload, onPreview, busy }: {
    job: ReportJob;
    onCancel: () => void;
    /** Delete a finished job's files (and hide it). */
    onClear: () => void;
    onDownload: (file: ReportJobFile) => void;
    /** Open a file in the preview dialog (one-file jobs). */
    onPreview?: (file: ReportJobFile) => void;
    busy?: boolean;
}) {
    const active = isActive(job);
    const reports = job.files.filter(f => f.kind === 'report');
    const zip = job.files.find(f => f.kind === 'zip');
    const several = job.items.length > 1;
    return (
        <div data-testid="report-job" data-state={job.state} role="status" aria-live="polite"
            className={cn('rounded-xl border p-4 space-y-3 text-xs',
                job.state === 'failed' ? 'border-red-500/30 bg-red-500/5'
                    : job.state === 'done' ? 'border-emerald-500/30 bg-emerald-500/5'
                        : 'border-slate-800 bg-slate-950/40')}>
            <div className="flex items-start gap-2">
                {active ? (job.state === 'queued' ? <Clock className="h-4 w-4 text-slate-400 mt-0.5 shrink-0" /> : <Spinner className="mt-0.5 shrink-0" />)
                    : job.state === 'done' ? <CheckCircle className="h-4 w-4 text-emerald-500 mt-0.5 shrink-0" />
                        : job.state === 'failed' ? <XCircle className="h-4 w-4 text-red-400 mt-0.5 shrink-0" />
                            : <X className="h-4 w-4 text-slate-500 mt-0.5 shrink-0" />}
                <div className="flex-1 min-w-0 space-y-0.5">
                    <p className={cn('font-medium', job.state === 'failed' ? 'text-red-300' : 'text-slate-200')}>{jobStatusText(job)}</p>
                    {active && (
                        <p className="text-slate-500">
                            Built in the background: you can keep working anywhere in the app; you&apos;ll get a notice when it is ready.
                        </p>
                    )}
                    {job.state === 'done' && job.expires_at && (
                        <p className="text-slate-500">Files are kept until {formatTime(job.expires_at)}.{job.save_to_engagement ? ' Saved copies stay with the engagement.' : ''}</p>
                    )}
                </div>
                {active ? (
                    <Button size="sm" variant="ghost" onClick={onCancel} disabled={busy || job.cancel_requested}
                        className="h-7 text-slate-400 hover:text-white">
                        <X className="h-3.5 w-3.5 mr-1" /> Cancel
                    </Button>
                ) : (
                    <Button size="sm" variant="ghost" onClick={onClear} disabled={busy}
                        className="h-7 text-slate-400 hover:text-white" title="Delete these files from the server">
                        <Trash2 className="h-3.5 w-3.5 mr-1" /> Clear
                    </Button>
                )}
            </div>

            {several && (
                <ul className="space-y-1" aria-label="Files in this job">
                    {job.items.map((item, i) => {
                        const file = reports.find(f => f.item === i);
                        return (
                            <li key={i} data-item-state={item.state} className="flex items-center gap-2 text-slate-400">
                                {item.state === 'running' ? <Spinner size="sm" className="shrink-0" />
                                    : item.state === 'done' ? <CheckCircle className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                                        : item.state === 'failed' ? <XCircle className="h-3.5 w-3.5 text-red-400 shrink-0" />
                                            : <Clock className="h-3.5 w-3.5 text-slate-600 shrink-0" />}
                                <span className="text-slate-300">{item.label}</span>
                                <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-400">{formatWord(item.report_format)}</Badge>
                                {item.error && <span className="text-red-300 truncate" title={item.error}>{item.error}</span>}
                                {file && <FileActions file={file} onDownload={onDownload} />}
                            </li>
                        );
                    })}
                </ul>
            )}
            {!several && reports.map(file => (
                <div key={file.n} className="flex items-center gap-2 text-slate-400">
                    <span className="text-slate-300 truncate">{file.filename}</span>
                    <FileActions file={file} onDownload={onDownload} onPreview={onPreview} />
                </div>
            ))}
            {zip && (
                <div className="flex items-center gap-2 text-slate-400">
                    <FileArchive className="h-3.5 w-3.5 shrink-0" />
                    <span className="text-slate-300 truncate">{zip.filename}</span>
                    <FileActions file={zip} onDownload={onDownload} />
                </div>
            )}
            {reports.some(f => f.warning || f.save_error) && (
                <ul className="space-y-1">
                    {reports.filter(f => f.warning || f.save_error).map(f => (
                        <li key={f.n} className="flex items-start gap-2 text-amber-300/90">
                            <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                            <span>{several ? `${f.label}: ` : ''}{f.save_error ? `Not saved: ${f.save_error}` : f.warning}</span>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}

function FileActions({ file, onDownload, onPreview }: {
    file: ReportJobFile;
    onDownload: (file: ReportJobFile) => void;
    onPreview?: (file: ReportJobFile) => void;
}) {
    return (
        <span className="ml-auto flex items-center gap-1.5 shrink-0">
            <span className="tabular-nums text-slate-500">{formatBytes(file.size)}</span>
            {file.saved_report_id && (
                <Badge variant="outline" className="text-[10px] border-emerald-500/30 text-emerald-400 gap-1">
                    <Paperclip className="h-3 w-3" /> Saved
                </Badge>
            )}
            {onPreview && (
                <Button size="sm" variant="outline" onClick={() => onPreview(file)} className="h-7 border-slate-700 text-slate-300">
                    <Eye className="h-3.5 w-3.5 mr-1" /> Preview
                </Button>
            )}
            <Button size="sm" variant="outline" onClick={() => onDownload(file)} className="h-7 border-slate-700 text-slate-300"
                aria-label={`Download ${file.filename}`}>
                <Download className="h-3.5 w-3.5 mr-1" /> Download
            </Button>
        </span>
    );
}

/** A starting layout the engagement lacks: what the picker can offer. */
export interface MissingLayout {
    key: BundleExtraKey;
    /** The system template to make it from (null: no such template). */
    templateId: string | null;
}

export function ReportBundlePicker({ format, layouts, choices, effective, onChange, onCreate, creating,
    zip, onZip, save, onSave, pin, onPin, canSave, missing }: {
    /** The chosen format: the full report's. */
    format: string;
    layouts: readonly { id: string; name: string }[];
    choices: BundleChoices;
    /** Each extra's layout as it will be used (picked, else automatic). */
    effective: Record<BundleExtraKey, { on: boolean; layoutId: string | null }>;
    onChange: (key: BundleExtraKey, change: Partial<BundleChoices[BundleExtraKey]>) => void;
    onCreate: (key: BundleExtraKey, templateId: string) => void;
    creating: BundleExtraKey | null;
    zip: boolean; onZip: (v: boolean) => void;
    save: boolean; onSave: (v: boolean) => void;
    pin: boolean; onPin: (v: boolean) => void;
    canSave: boolean;
    missing: MissingLayout[];
}) {
    return (
        <div data-testid="bundle-picker" className="space-y-3 rounded-xl border border-slate-800/60 bg-slate-950/30 p-4">
            <ul className="space-y-2 text-xs">
                <li className="flex items-center gap-2 text-slate-300">
                    <Checkbox checked disabled aria-label="Full report" />
                    <span className="font-medium">Full report</span>
                    <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-400">{formatWord(format)}</Badge>
                    <span className="text-slate-500">the open layout</span>
                </li>
                {BUNDLE_EXTRAS.map(extra => {
                    const c = choices[extra.key];
                    const eff = effective[extra.key];
                    const miss = missing.find(m => m.key === extra.key);
                    return (
                        <li key={extra.key} data-extra={extra.key} className="flex flex-wrap items-center gap-2 text-slate-300">
                            <Checkbox checked={c.on} onCheckedChange={(v) => onChange(extra.key, { on: !!v })} aria-label={extra.label} />
                            <span className="font-medium">{extra.label}</span>
                            <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-400">{formatWord(extra.format)}</Badge>
                            {extra.slug ? (
                                eff.layoutId ? (
                                    <Select value={eff.layoutId} onValueChange={(v) => onChange(extra.key, { layoutId: v })}>
                                        <SelectTrigger className="h-7 w-48 bg-slate-950/50 border-slate-800 text-xs" aria-label={`${extra.label} layout`}>
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                            {layouts.map(l => <SelectItem key={l.id} value={l.id}>{l.name}</SelectItem>)}
                                        </SelectContent>
                                    </Select>
                                ) : c.on ? (
                                    <span className="flex items-center gap-2 text-amber-400/90">
                                        No {extra.label.toLowerCase()} layout in this engagement.
                                        {miss?.templateId ? (
                                            <Button size="sm" variant="outline" className="h-7 border-slate-700 text-slate-300"
                                                disabled={creating !== null} onClick={() => onCreate(extra.key, miss.templateId!)}>
                                                {creating === extra.key ? <Spinner size="sm" className="mr-1" /> : <Plus className="h-3.5 w-3.5 mr-1" />}
                                                Create from the starting layout
                                            </Button>
                                        ) : <span className="text-slate-500">It will be skipped.</span>}
                                    </span>
                                ) : null
                            ) : (
                                <span className="text-slate-500">the open layout&apos;s findings</span>
                            )}
                        </li>
                    );
                })}
            </ul>
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 pt-2 border-t border-slate-800/50 text-xs text-slate-400">
                <label className="flex items-center gap-2">
                    <Switch checked={zip} onCheckedChange={onZip} /> Also a zip of all files
                </label>
                {canSave && (
                    <label className="flex items-center gap-2" title="Each file is saved with this engagement's reports (and in Evidence), with its finding numbers and SHA-256">
                        <Switch checked={save} onCheckedChange={onSave} /> Save each file to the engagement
                    </label>
                )}
                {canSave && save && (
                    <label className="flex items-center gap-2">
                        <Switch checked={pin} onCheckedChange={onPin} /> Pin the full report as current
                    </label>
                )}
            </div>
        </div>
    );
}
