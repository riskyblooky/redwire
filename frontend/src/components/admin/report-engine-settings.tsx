'use client';

import { useEffect, useState } from 'react';
import { useReportEngineSetting, useUpdateReportEngineSetting, type ReportEngineSetting } from '@/lib/hooks/use-admin';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Cpu, Save, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';
import { getErrorMessage } from '@/lib/api';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { QueryError } from '@/components/ui/query-error';

type Engine = ReportEngineSetting['pdf_engine'];
const LABEL: Record<Engine, string> = { weasyprint: 'New engine', reportlab: 'Classic engine' };

/** Admin → Policies: the PDF engine reports use unless a generation picks
 *  one (docs/report-engine-weasyprint.md 10.1). Classic is the rollback while
 *  both engines exist; PDF_ENGINE_FORCE on the server overrides this. */
export function ReportEngineSettings() {
    const { data, isError, error, refetch, isLoading } = useReportEngineSetting();
    const update = useUpdateReportEngineSetting();
    const canManage = useGlobalPermission('manage_site_settings');
    const [engine, setEngine] = useState<Engine>('weasyprint');

    useEffect(() => { if (data) setEngine(data.pdf_engine); }, [data]);

    const handleSave = async () => {
        try {
            await update.mutateAsync(engine);
            toast.success(`Reports now use the ${LABEL[engine].toLowerCase()} by default`);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to update the default PDF engine'));
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <Cpu className="h-4 w-4 text-primary" />
                    Default PDF engine
                </CardTitle>
                <CardDescription>
                    The engine PDF reports are built with. Anyone generating a report can still pick the
                    Classic engine for one report. Classic is the previous engine, kept for one release as a
                    fallback: switch back to it here if the new engine gets something wrong.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {isError ? (
                    <QueryError title="Couldn't load the PDF engine setting" error={error} onRetry={() => { void refetch(); }} />
                ) : (<>
                    {data?.forced && (
                        <div className="flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
                            <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                            <span>
                                The server forces the {LABEL[data.forced].toLowerCase()} for every report
                                (<code className="font-mono">PDF_ENGINE_FORCE</code>), so this setting and the
                                per-report choice have no effect until it is removed.
                            </span>
                        </div>
                    )}
                    <div className="flex flex-wrap items-end justify-between gap-3">
                        <div className="space-y-1.5 min-w-[16rem]">
                            <Label htmlFor="default-pdf-engine" className="text-xs text-slate-400">Default PDF engine</Label>
                            <Select value={engine} onValueChange={(v) => setEngine(v as Engine)} disabled={isLoading || !canManage}>
                                <SelectTrigger id="default-pdf-engine" className="bg-slate-950/50 border-slate-800 h-9 text-sm">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                    <SelectItem value="weasyprint">New (recommended)</SelectItem>
                                    <SelectItem value="reportlab">Classic (fallback)</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                        {canManage && (
                            <Button onClick={handleSave} disabled={!data || engine === data.pdf_engine || update.isPending} size="sm" className="gap-1.5">
                                <Save className="h-3.5 w-3.5" /> Save
                            </Button>
                        )}
                    </div>
                </>)}
            </CardContent>
        </Card>
    );
}
