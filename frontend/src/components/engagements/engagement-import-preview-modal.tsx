'use client';

import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
    Upload, ShieldAlert, CheckCircle2, AlertCircle, Briefcase, ListChecks, Paperclip, Fingerprint,
    type LucideIcon,
} from 'lucide-react';
import { formatDate } from '@/lib/dates';
import { resourceTypeIcons } from '@/lib/activity-style';
import { ENGAGEMENT_STATUS_LABELS } from '@/lib/engagement-status';

/** A user referenced by the archive (schemas.engagement_transfer.ArchivedUser);
 *  when matched, ``suggested_id`` is the local account found by ``match``. */
export interface ArchivedUser {
    id: string;
    username?: string | null;
    full_name?: string | null;
    email?: string | null;
    suggested_id?: string | null;
    match?: 'id' | 'username' | null;
    local_username?: string | null;
    local_full_name?: string | null;
}

/** A local account offered as a mapping target (schemas.engagement_transfer.LocalUser). */
export interface LocalUser {
    id: string;
    username: string;
    full_name: string;
}

export interface ImportPreview {
    engagement_name: string;
    engagement: {
        name: string;
        client_name?: string | null;
        engagement_type?: string | null;
        status?: string | null;
        start_date?: string | null;
        end_date?: string | null;
        description?: string | null;
    };
    archive: {
        exported_at?: string | null;
        source_version?: string | null;
        contains_plaintext_secrets: boolean;
        root_digest?: string | null;
    };
    counts: Record<string, number>;
    matched_users: ArchivedUser[];
    unmatched_users: ArchivedUser[];
    local_users: LocalUser[];
}

const COUNT_ROWS: Array<{ key: string; label: string; Icon: LucideIcon }> = [
    { key: 'findings', label: 'Findings', Icon: resourceTypeIcons.finding },
    { key: 'assets', label: 'Assets', Icon: resourceTypeIcons.asset },
    { key: 'testcases', label: 'Test cases', Icon: resourceTypeIcons.testcase },
    { key: 'evidence', label: 'Evidence files', Icon: resourceTypeIcons.evidence },
    { key: 'vault_items', label: 'Vault items', Icon: resourceTypeIcons.vault_item },
    { key: 'notes', label: 'Notes', Icon: resourceTypeIcons.note },
    { key: 'cleanup_artifacts', label: 'Cleanup artifacts', Icon: resourceTypeIcons.cleanup_artifact },
    { key: 'threads', label: 'Discussion threads', Icon: resourceTypeIcons.thread },
    { key: 'attacker_nodes', label: 'Attacker nodes', Icon: resourceTypeIcons.attacker_node },
    { key: 'report_layouts', label: 'Report layouts', Icon: resourceTypeIcons.report_layout },
    { key: 'markdown_images', label: 'Inline images', Icon: Paperclip },
    { key: 'spray_campaigns', label: 'Spray campaigns', Icon: resourceTypeIcons.spray },
    { key: 'scan_imports', label: 'Scan imports', Icon: resourceTypeIcons.import },
    { key: 'automation_rules', label: 'Automation rules (imported off)', Icon: ListChecks },
];

function fmtDate(s?: string | null) {
    if (!s) return '—';
    try { return formatDate(new Date(s)); } catch { return s; }
}

export function EngagementImportPreviewModal({
    preview,
    onCancel,
    onConfirm,
    isImporting,
}: {
    preview: ImportPreview;
    onCancel: () => void;
    onConfirm: () => void;
    isImporting: boolean;
}) {
    const matched = preview.matched_users.length;
    const unmatched = preview.unmatched_users.length;
    const totalUsers = matched + unmatched;

    return (
        <Dialog open onOpenChange={(open) => { if (!open && !isImporting) onCancel(); }}>
            <DialogContent className="sm:max-w-[640px] bg-slate-900 border-slate-700 text-white max-h-[90vh] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2 text-lg">
                        <Upload className="h-5 w-5 text-blue-400" />
                        Import preview
                    </DialogTitle>
                    <DialogDescription className="text-slate-400">
                        Review what's in this archive before creating the engagement on this instance.
                    </DialogDescription>
                </DialogHeader>

                <div className="space-y-4 py-2">
                    {/* Engagement header */}
                    <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-4 space-y-2">
                        <div className="flex items-start gap-3">
                            <Briefcase className="h-5 w-5 text-blue-400 mt-0.5 shrink-0" />
                            <div className="min-w-0 flex-1">
                                <div className="text-white font-semibold truncate">{preview.engagement.name}</div>
                                {preview.engagement.client_name && (
                                    <div className="text-sm text-slate-400 truncate">
                                        Client: <span className="text-slate-300">{preview.engagement.client_name}</span>
                                    </div>
                                )}
                            </div>
                            {preview.engagement.status && (
                                <Badge variant="outline" className="border-slate-600 text-slate-300 shrink-0">
                                    {ENGAGEMENT_STATUS_LABELS[String(preview.engagement.status)] ?? String(preview.engagement.status).replace(/_/g, ' ')}
                                </Badge>
                            )}
                        </div>
                        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-slate-400 pl-8">
                            {preview.engagement.engagement_type && (
                                <div>Type: <span className="text-slate-300">{preview.engagement.engagement_type}</span></div>
                            )}
                            <div>Start: <span className="text-slate-300">{fmtDate(preview.engagement.start_date)}</span></div>
                            <div>End: <span className="text-slate-300">{fmtDate(preview.engagement.end_date)}</span></div>
                            {preview.archive.exported_at && (
                                <div>Archive built: <span className="text-slate-300">{fmtDate(preview.archive.exported_at)}</span></div>
                            )}
                        </div>
                        {preview.engagement.description && (
                            <div className="pl-8 text-xs text-slate-400">
                                <span className="text-slate-500">Description:</span>{' '}
                                <span className="text-slate-300">{preview.engagement.description}</span>
                            </div>
                        )}
                    </div>

                    {/* Archive integrity — root SHA-256 for out-of-band verification */}
                    {preview.archive.root_digest && (
                        <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3 flex items-start gap-3">
                            <Fingerprint className="h-4 w-4 text-blue-400 mt-0.5 shrink-0" />
                            <div className="min-w-0 flex-1 text-sm">
                                <div className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-0.5">
                                    Archive fingerprint
                                </div>
                                <div className="font-mono text-xs text-slate-300 break-all">
                                    {preview.archive.root_digest}
                                </div>
                                <div className="text-xs text-slate-500 mt-1">
                                    Compare with the value from the exporter (via a channel you trust) to
                                    confirm the archive hasn't been tampered with in transit.
                                </div>
                            </div>
                        </div>
                    )}

                    {/* Plaintext-secrets banner */}
                    {preview.archive.contains_plaintext_secrets && (
                        <div className="rounded-lg border border-red-500/30 bg-red-500/5 p-3 flex items-start gap-3">
                            <ShieldAlert className="h-5 w-5 text-red-400 mt-0.5 shrink-0" />
                            <div className="text-sm text-slate-200">
                                <p className="font-semibold text-red-400">Archive contains plaintext vault secrets.</p>
                                <p className="text-slate-300 mt-0.5">
                                    They will be re-encrypted under this instance's VAULT_ENCRYPTION_KEY on import.
                                </p>
                            </div>
                        </div>
                    )}

                    {/* Counts */}
                    <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                        <div className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                            Archive contents
                        </div>
                        <div className="grid grid-cols-2 gap-x-4 gap-y-1">
                            {COUNT_ROWS.map(({ key, label, Icon }) => {
                                const n = preview.counts[key] ?? 0;
                                return (
                                    <div
                                        key={key}
                                        className={`flex items-center justify-between text-sm py-0.5 ${n === 0 ? 'text-slate-500' : 'text-slate-200'}`}
                                    >
                                        <span className="flex items-center gap-1.5">
                                            <Icon className="h-3.5 w-3.5" />
                                            {label}
                                        </span>
                                        <span className="font-mono tabular-nums">{n}</span>
                                    </div>
                                );
                            })}
                        </div>
                    </div>

                    {/* Users summary */}
                    {totalUsers > 0 && (
                        <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3 space-y-1.5">
                            <div className="text-xs font-semibold text-slate-400 uppercase tracking-wider">
                                Users referenced in archive
                            </div>
                            <div className="flex items-center gap-3 text-sm">
                                <span className="flex items-center gap-1.5 text-emerald-400">
                                    <CheckCircle2 className="h-4 w-4" /> {matched} with a local match
                                </span>
                                {unmatched > 0 && (
                                    <span className="flex items-center gap-1.5 text-amber-400">
                                        <AlertCircle className="h-4 w-4" /> {unmatched} unmatched
                                    </span>
                                )}
                            </div>
                            <div className="text-xs text-slate-400">
                                Next you confirm who each user becomes here. Local matches (same account
                                or same username) are pre-selected; anyone left unmapped is attributed to you.
                            </div>
                        </div>
                    )}
                </div>

                <DialogFooter>
                    <Button variant="outline" onClick={onCancel} disabled={isImporting}>Cancel</Button>
                    <Button type="submit" onClick={onConfirm} disabled={isImporting}>
                        <Upload className="h-4 w-4 mr-2" />
                        {totalUsers > 0 ? 'Continue to user mapping' : 'Import engagement'}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
