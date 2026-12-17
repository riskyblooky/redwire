'use client';

/**
 * First-run setup checklist on the dashboard. Shown to holders of
 * view_security_center (the permission that reads the posture checks it's
 * built on), until every step is done or the viewer dismisses it. Each step's
 * state comes from GET /admin/setup-checklist; a manual step (backups, which
 * run on the host) can also be marked done by hand.
 */
import Link from 'next/link';
import { CheckCircle2, Circle, ListChecks, X, ArrowRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useGlobalPermissions } from '@/lib/hooks/use-permissions';
import { useSetupChecklist, type SetupStep } from '@/lib/hooks/use-setup-checklist';
import { useUiPreferences, useUpdateUiPreferences } from '@/lib/hooks/use-ui-preferences';
import { cn } from '@/lib/utils';

export const SETUP_CHECKLIST_PERMISSION = 'view_security_center';

/**
 * True until the card knows whether it will show. The dashboard holds its
 * grid until then, so the card (about 380px tall) never arrives after the
 * widgets and pushes them down. Viewers without the permission wait only
 * for the permission list, which the shell has already fetched; holders wait
 * for one more request, made in parallel with the dashboard's own.
 */
export function useSetupChecklistPending(): boolean {
    const perms = useGlobalPermissions();
    const allowed = !!perms.data?.includes(SETUP_CHECKLIST_PERMISSION);
    const checklist = useSetupChecklist(allowed);
    const prefs = useUiPreferences();
    if (perms.isPending) return true;
    if (!allowed) return false;
    return checklist.isPending || prefs.isPending;
}

export function SetupChecklistCard() {
    const { data: perms = [] } = useGlobalPermissions();
    const allowed = perms.includes(SETUP_CHECKLIST_PERMISSION);
    const { data } = useSetupChecklist(allowed);
    const { data: prefs } = useUiPreferences();
    const update = useUpdateUiPreferences();

    if (!allowed || !data || !prefs) return null;
    if (prefs.setup_checklist_dismissed || data.done >= data.total) return null;

    const acknowledged = prefs.setup_acknowledged ?? [];
    const setManual = (step: SetupStep, done: boolean) => update.mutate({
        setup_acknowledged: done ? [...new Set([...acknowledged, step.id])] : acknowledged.filter(a => a !== step.id),
    });
    const pct = Math.round((100 * data.done) / data.total);
    // Open steps first, in the server's order.
    const steps = [...data.steps.filter(s => !s.done), ...data.steps.filter(s => s.done)];

    return (
        <section aria-labelledby="setup-checklist-title" className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <div className="flex items-start justify-between gap-4">
                <div className="flex items-start gap-3">
                    <div className="rounded-lg bg-primary/10 p-2 text-primary">
                        <ListChecks className="h-5 w-5" />
                    </div>
                    <div>
                        <h2 id="setup-checklist-title" className="text-sm font-semibold text-white">Finish setting up RedWire</h2>
                        <p className="text-xs text-slate-400">
                            {data.done} of {data.total} done. Shown to you because you can see the Security Center posture checks.
                        </p>
                    </div>
                </div>
                <Button
                    aria-label="Dismiss setup checklist"
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 shrink-0 text-slate-500 hover:text-white"
                    title="Dismiss (you can reopen it from Admin → Security → Posture)"
                    onClick={() => update.mutate({ setup_checklist_dismissed: true })}
                >
                    <X className="h-4 w-4" />
                </Button>
            </div>

            <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-800" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label="Setup progress">
                <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${pct}%` }} />
            </div>

            <ul className="mt-3 grid gap-x-6 gap-y-1 md:grid-cols-2">
                {steps.map(step => (
                    <li key={step.id} className="flex items-start gap-2.5 rounded-lg px-2 py-1.5 hover:bg-slate-800/40">
                        {step.done
                            ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" aria-label="Done" />
                            : <Circle className="mt-0.5 h-4 w-4 shrink-0 text-slate-600" aria-label="Not done" />}
                        <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-x-2">
                                <span className={cn('text-sm', step.done ? 'text-slate-500 line-through decoration-slate-600' : 'text-slate-200')}>
                                    {step.title}
                                </span>
                                {!step.done && step.href && (
                                    <Link href={step.href} className="inline-flex items-center gap-0.5 text-xs text-primary hover:underline">
                                        Fix <ArrowRight className="h-3 w-3" />
                                    </Link>
                                )}
                                {step.manual && (!step.done || acknowledged.includes(step.id)) && (
                                    <button
                                        type="button"
                                        onClick={() => setManual(step, !step.done)}
                                        className="text-xs text-slate-400 underline-offset-2 hover:text-white hover:underline"
                                    >
                                        {step.done ? 'Undo' : 'Mark done'}
                                    </button>
                                )}
                            </div>
                            {!step.done && <p className="text-xs text-slate-500">{step.detail}</p>}
                        </div>
                    </li>
                ))}
            </ul>
        </section>
    );
}
