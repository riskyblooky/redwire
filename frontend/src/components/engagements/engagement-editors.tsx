'use client';

/**
 * Editors shared by engagements/new and engagements/[id]/edit
 * (fable_review 4.9 #2): the details fields, the phase timeline and the
 * required-skills picker, plus the timeline / skills drafts the edit page
 * keeps (each a value + dirty flag + save + reset, so the page coordinates
 * three plain objects instead of refs and flags).
 */

import { typeSelectOptions } from '@/lib/type-style';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { differenceInDays, format, isAfter, parseISO } from 'date-fns';
import { AlertTriangle, CalendarRange, CheckCircle2, Info, Plus, Radar } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { MarkdownEditor } from '@/components/ui/markdown-editor';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { ClientCombobox } from '@/components/engagements/client-combobox';
import { TagPickerField } from '@/components/engagements/tag-picker-field';
import { CustomFieldsForm } from '@/components/custom-fields/custom-fields-form';
import { buildEngagementContext } from '@/lib/ai-entity-context';
import { ENGAGEMENT_PIPELINE, STATUS_PHASE_INDEX } from '@/lib/engagement-status';
import type { EngagementPhase } from '@/lib/hooks/use-engagements';
import { useEngagementSkills, useSetEngagementSkills, useSkillCategories, SKILL_LEVELS } from '@/lib/hooks/use-skills';
import { cn } from '@/lib/utils';
import { ENGAGEMENT_PHASE } from '@/lib/engagement-phase';

/** Underline tab trigger classes shared by the create and edit pages. */
export const ENGAGEMENT_TAB_CLASS = 'relative flex items-center gap-2 px-5 py-3 text-sm font-semibold rounded-none bg-transparent text-slate-400 hover:text-slate-200 transition-colors border-b-2 border-transparent';

export function SectionDivider({ label }: { label: string }) {
    return (
        <div className="flex items-center gap-3 pt-2">
            <span className="text-[10px] uppercase tracking-widest font-semibold text-slate-500">{label}</span>
            <div className="flex-1 h-px bg-slate-800" />
        </div>
    );
}

// ── Details ─────────────────────────────────────────────────────────

export interface EngagementDetailsValue {
    name: string;
    client_name: string;
    client_id: string;
    description: string;
    engagement_type: string;
    status: string;
    start_date: string;   // YYYY-MM-DD
    end_date: string;
    scope: string;
    objectives: string;
    tag_ids: string[];
    custom_fields: Record<string, unknown>;
}

/** Identity, schedule, overview, scope, objectives, tags and custom fields. */
export function EngagementDetailsFields<V extends EngagementDetailsValue>({
    value, onChange, clients, engagementTypes, statusLabel, statusOptions, engagementId, scheduleNote, clientLocked,
}: {
    value: V;
    onChange: (patch: Partial<V>) => void;
    clients: { id: string; name: string }[];
    engagementTypes: { name: string; description?: string | null }[];
    statusLabel: string;
    statusOptions: { value: string; label: string; disabled?: boolean }[];
    /** Set when editing: scopes markdown image uploads and AI context. */
    engagementId?: string;
    scheduleNote?: ReactNode;
    /** Moving to another client needs manage_clients: show it read-only. */
    clientLocked?: boolean;
}) {
    const context = buildEngagementContext(value);
    // Draft with AI loads the saved engagement by id; the form's values go
    // along (a new engagement has nothing saved yet).
    const draftContext = (field: 'description' | 'scope' | 'objectives') => {
        const ctx: Record<string, string | number | null | undefined> = {
            ...context,
            'Start date': value.start_date, 'End date': value.end_date,
            Description: value.description, Scope: value.scope, Objectives: value.objectives,
        };
        delete ctx[field.charAt(0).toUpperCase() + field.slice(1)];
        return ctx;
    };
    const markdown = (field: 'description' | 'scope' | 'objectives', fieldName: string, placeholder: string, minHeight: string) => (
        <MarkdownEditor engagementId={engagementId} id={field} value={value[field]}
            onChange={val => onChange({ [field]: val } as Partial<V>)}
            placeholder={placeholder} minHeight={minHeight}
            fieldContext={{
                resourceType: 'engagement', fieldName, entityContext: context,
                draft: { resourceType: 'engagement', field, resourceId: engagementId, recordContext: draftContext(field) },
            }} />
    );
    return (
        <>
            <SectionDivider label="Identity" />
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="space-y-2">
                    <Label htmlFor="name" className="text-slate-200 text-sm">Name *</Label>
                    <Input id="name" value={value.name} onChange={e => onChange({ name: e.target.value } as Partial<V>)}
                        placeholder="e.g., Q1 2024 External Pentest" required className="bg-slate-800/50 border-slate-700 text-white" />
                </div>
                <div className="space-y-2">
                    <Label htmlFor="client" className="text-slate-200 text-sm">Client *</Label>
                    {clientLocked ? (
                        <Input id="client" value={value.client_name} disabled readOnly
                            title="Moving an engagement to another client needs the manage_clients permission"
                            className="bg-slate-800/50 border-slate-700 text-white" />
                    ) : clients.length > 0 ? (
                        <ClientCombobox id="client" clients={clients} value={value.client_id}
                            onSelect={c => onChange({ client_id: c.id, client_name: c.name } as Partial<V>)} />
                    ) : (
                        <Input id="client_name" value={value.client_name} required
                            onChange={e => onChange({ client_name: e.target.value } as Partial<V>)}
                            placeholder="e.g., Acme Corporation" className="bg-slate-800/50 border-slate-700 text-white" />
                    )}
                </div>
                <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-2">
                        <Label htmlFor="engagement_type" className="text-slate-200 text-sm">Type *</Label>
                        <Select key={`type-${engagementId ?? 'new'}-${value.engagement_type}-${engagementTypes.length}`}
                            value={value.engagement_type} onValueChange={v => onChange({ engagement_type: v } as Partial<V>)}>
                            <SelectTrigger id="engagement_type" className="bg-slate-800/50 border-slate-700 text-white">
                                <SelectValue placeholder="Type" />
                            </SelectTrigger>
                            <SelectContent>
                                {typeSelectOptions(engagementTypes.map(t => t.name), value.engagement_type).options.map(name => (
                                    <SelectItem key={name} value={name}>{engagementTypes.find(t => t.name === name)?.description || name}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>
                    <div className="space-y-2">
                        <Label htmlFor="status" className="text-slate-200 text-sm">{statusLabel}</Label>
                        <Select key={`status-${engagementId ?? 'new'}`} value={value.status}
                            onValueChange={v => onChange({ status: v } as Partial<V>)}>
                            <SelectTrigger id="status" className="bg-slate-800/50 border-slate-700 text-white">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                {statusOptions.map(s => (
                                    <SelectItem key={s.value} value={s.value} disabled={s.disabled}>{s.label}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>
                </div>
            </div>

            <SectionDivider label="Schedule" />
            <div className="flex flex-wrap items-end gap-4">
                <div className="space-y-2 w-44">
                    <Label htmlFor="start_date" className="text-slate-200 text-sm">Start Date *</Label>
                    <Input id="start_date" type="date" value={value.start_date} required
                        onChange={e => onChange({ start_date: e.target.value } as Partial<V>)}
                        className="bg-slate-800/50 border-slate-700 text-white" />
                </div>
                <div className="space-y-2 w-44">
                    <Label htmlFor="end_date" className="text-slate-200 text-sm">End Date</Label>
                    <Input id="end_date" type="date" value={value.end_date}
                        onChange={e => onChange({ end_date: e.target.value } as Partial<V>)}
                        className="bg-slate-800/50 border-slate-700 text-white" />
                </div>
                {scheduleNote}
            </div>

            <SectionDivider label="Overview" />
            <div className="space-y-2">
                <Label htmlFor="description" className="text-slate-200 text-sm">Description</Label>
                {markdown('description', 'Description', 'Brief description of the engagement...', '130px')}
            </div>

            <SectionDivider label="Scope" />
            <div className="space-y-1.5">
                <p className="text-xs text-slate-500">Systems, networks, and applications included in this engagement</p>
                {markdown('scope', 'Scope', 'Define what is in scope (IP ranges, domains, apps, exclusions)...', '220px')}
            </div>

            <SectionDivider label="Objectives" />
            <div className="space-y-1.5">
                <p className="text-xs text-slate-500">Goals, success criteria, and deliverables</p>
                {markdown('objectives', 'Objectives', 'What are the goals and success criteria for this engagement?', '220px')}
            </div>

            <SectionDivider label="Tags" />
            <TagPickerField selected={value.tag_ids} onChange={ids => onChange({ tag_ids: ids } as Partial<V>)} />

            <CustomFieldsForm entity="engagement" value={value.custom_fields}
                onChange={cf => onChange({ custom_fields: cf } as Partial<V>)} />
        </>
    );
}

// ── Phase timeline ──────────────────────────────────────────────────

function phaseHealth(phase: EngagementPhase, engagementStatus: string): 'on-time' | 'late' | 'completed' | 'future' {
    const phaseIdx  = STATUS_PHASE_INDEX[phase.phase_name] ?? -1;
    const statusIdx = STATUS_PHASE_INDEX[engagementStatus]  ?? -1;
    if (statusIdx > phaseIdx) return 'completed';
    if (!phase.planned_end)   return 'future';
    if (statusIdx <= phaseIdx && isAfter(new Date(), parseISO(phase.planned_end))) return 'late';
    if (statusIdx < phaseIdx) return 'future';
    return 'on-time';
}

type PhaseDates = Record<string, { start: string; end: string }>;
interface PhaseOwner { id: string; status: string; start_date?: string | null; end_date?: string | null; phases?: EngagementPhase[] }

const phaseDatesOf = (phases: EngagementPhase[] = []): PhaseDates => Object.fromEntries(phases.map(p => [p.id, {
    start: p.planned_start ? format(parseISO(p.planned_start), 'yyyy-MM-dd') : '',
    end:   p.planned_end   ? format(parseISO(p.planned_end),   'yyyy-MM-dd') : '',
}]));

/** Edited phase dates. A refetch (Team change, Generate Phases, another
 *  user's save) refreshes clean dates and keeps edited ones, picking up new
 *  phases and dropping deleted ones. */
export function usePhaseDraft(engagement: PhaseOwner | undefined, save: (phases: { id: string; planned_start: string | null; planned_end: string | null }[]) => Promise<unknown>) {
    const [dates, setDates] = useState<PhaseDates>({});
    const [dirty, setDirty] = useState(false);
    const dirtyRef = useRef(false);
    dirtyRef.current = dirty;
    const phases = engagement?.phases;
    useEffect(() => {
        if (!phases?.length) return;
        const fresh = phaseDatesOf(phases);
        setDates(prev => dirtyRef.current
            ? Object.fromEntries(Object.entries(fresh).map(([pid, d]) => [pid, prev[pid] ?? d]))
            : fresh);
    }, [engagement?.id, phases]);
    return {
        dates,
        dirty,
        set(phaseId: string, field: 'start' | 'end', value: string) {
            setDates(prev => ({ ...prev, [phaseId]: { ...prev[phaseId], [field]: value } }));
            setDirty(true);
        },
        async save() {
            const updates = Object.entries(dates).map(([id, d]) => ({
                id,
                planned_start: d.start ? new Date(d.start).toISOString() : null,
                planned_end:   d.end   ? new Date(d.end).toISOString()   : null,
            }));
            if (updates.length) await save(updates);
            setDirty(false);
        },
        reset() {
            setDates(phaseDatesOf(phases));
            setDirty(false);
        },
    };
}

export function PhaseTimelineEditor({ engagement, dates, onChange, onGenerate, generating }: {
    engagement: PhaseOwner;
    dates: PhaseDates;
    onChange: (phaseId: string, field: 'start' | 'end', value: string) => void;
    onGenerate: () => void;
    generating: boolean;
}) {
    const phases = engagement.phases ?? [];
    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
            <CardHeader>
                <CardTitle className="text-white flex items-center gap-2">
                    <CalendarRange className="h-5 w-5 text-teal-400" /> Phase Timeline
                </CardTitle>
                <CardDescription>Set the planned start and end date for each phase</CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
                {engagement.status === ENGAGEMENT_PIPELINE ? (
                    <div className="flex items-start gap-3 p-4 rounded-xl border border-slate-700/50 bg-slate-900/20 text-slate-400">
                        <Info className="h-4 w-4 text-teal-400 mt-0.5 shrink-0" />
                        <p className="text-sm">Phases will be auto-created when this engagement is promoted from Proposed to Planning.</p>
                    </div>
                ) : phases.length > 0 ? (
                    <>
                        {engagement.start_date && engagement.end_date && (
                            <div className="relative h-8 rounded-lg bg-slate-800/50 border border-slate-700/50 overflow-hidden">
                                {phases.map(phase => {
                                    if (!phase.planned_start || !phase.planned_end) return null;
                                    const engStart  = parseISO(engagement.start_date!);
                                    const totalDays = Math.max(differenceInDays(parseISO(engagement.end_date!), engStart), 1);
                                    const pStart    = parseISO(phase.planned_start);
                                    const pEnd      = parseISO(phase.planned_end);
                                    const leftPct   = Math.max(0, (differenceInDays(pStart, engStart) / totalDays) * 100);
                                    const widthPct  = Math.max(1, (differenceInDays(pEnd, pStart) / totalDays) * 100);
                                    const color     = ENGAGEMENT_PHASE[phase.phase_name];
                                    const health    = phaseHealth(phase, engagement.status);
                                    if (!color) return null;
                                    return (
                                        <div key={phase.id}
                                            className={cn(
                                                'absolute top-1 bottom-1 rounded-sm transition-all', color.bg,
                                                health === 'late'      ? 'opacity-90 ring-1 ring-red-500/60' :
                                                health === 'completed' ? 'opacity-30' :
                                                health === 'on-time'   ? 'opacity-70' : 'opacity-40',
                                            )}
                                            style={{ left: `${leftPct}%`, width: `${widthPct}%`, minWidth: '4px' }}
                                            title={`${color.label}: ${format(pStart, 'MMM d')} – ${format(pEnd, 'MMM d')}`} />
                                    );
                                })}
                            </div>
                        )}
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                            {phases.map(phase => {
                                const color  = ENGAGEMENT_PHASE[phase.phase_name];
                                const health = phaseHealth(phase, engagement.status);
                                const d      = dates[phase.id];
                                const label  = color?.label || phase.phase_name;
                                return (
                                    <div key={phase.id} className="rounded-xl border border-slate-800 bg-slate-950/50 p-4">
                                        <div className="flex items-center justify-between mb-3">
                                            <div className="flex items-center gap-2">
                                                <div className={cn('w-2.5 h-2.5 rounded-full', color?.bg || 'bg-slate-500')} />
                                                <span className="text-sm font-semibold text-white">{label}</span>
                                            </div>
                                            <div>
                                                {health === 'late'      && <Badge className="text-[10px] border-red-500/40 text-red-400 bg-red-500/10 gap-1"><AlertTriangle className="h-3 w-3" /> Late</Badge>}
                                                {health === 'on-time'   && <Badge className="text-[10px] border-green-500/40 text-green-400 bg-green-500/10">On Time</Badge>}
                                                {health === 'completed' && <Badge className="text-[10px] border-green-500/40 text-green-400 bg-green-500/10 gap-1"><CheckCircle2 className="h-3 w-3" /> Completed</Badge>}
                                                {health === 'future'    && <Badge className="text-[10px] border-slate-600 text-slate-500 bg-slate-800">Upcoming</Badge>}
                                            </div>
                                        </div>
                                        <div className="grid grid-cols-2 gap-3">
                                            {(['start', 'end'] as const).map(field => (
                                                <div key={field} className="space-y-1">
                                                    <Label htmlFor={`phase-${phase.id}-${field}`} className="text-xs text-slate-500 uppercase tracking-wider">
                                                        {field === 'start' ? 'Start' : 'End'}
                                                    </Label>
                                                    <Input id={`phase-${phase.id}-${field}`} type="date" value={d?.[field] || ''}
                                                        aria-label={`${label} ${field}`}
                                                        onChange={e => onChange(phase.id, field, e.target.value)}
                                                        className="bg-slate-800/50 border-slate-700 text-white text-sm h-9" />
                                                </div>
                                            ))}
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                    </>
                ) : (
                    <div className="flex flex-col items-center justify-center py-12 text-center gap-3">
                        <CalendarRange className="h-10 w-10 text-slate-700" />
                        <p className="text-sm text-slate-500 italic">No phases configured yet.</p>
                        <Button onClick={onGenerate} disabled={generating} size="sm"
                            className="gap-2 mt-1">
                            {generating ? <><Spinner /> Generating...</> : <><Plus className="h-4 w-4" /> Generate Phases</>}
                        </Button>
                    </div>
                )}
            </CardContent>
        </Card>
    );
}

// ── Required skills ─────────────────────────────────────────────────

/** The engagement's required skill levels ({skill_id: min_level}); a
 *  refetch refreshes them only while nothing is edited. */
export function useSkillsDraft(engagementId: string) {
    // No `= []` default: a fresh array each render while pending would
    // re-run the effect below every render.
    const { data: stored } = useEngagementSkills(engagementId);
    const setSkills = useSetEngagementSkills();
    const [levels, setLevels] = useState<Record<string, number>>({});
    const [dirty, setDirty] = useState(false);
    const fromServer = useMemo(() => Object.fromEntries((stored ?? []).map(s => [s.skill_id, s.min_level])), [stored]);
    useEffect(() => { if (!dirty) setLevels(fromServer); }, [fromServer]); // eslint-disable-line react-hooks/exhaustive-deps
    return {
        levels,
        dirty,
        /** Level 0 = not required (left out of the payload). */
        set(skillId: string, level: number) {
            setLevels(prev => {
                const next = { ...prev };
                if (level === 0) delete next[skillId]; else next[skillId] = level;
                return next;
            });
            setDirty(true);
        },
        async save() {
            await setSkills.mutateAsync({
                engagementId,
                skills: Object.entries(levels).map(([skill_id, min_level]) => ({ skill_id, min_level })),
            });
            setDirty(false);
        },
        reset() {
            setLevels(fromServer);
            setDirty(false);
        },
    };
}

const LEVEL_ACTIVE = [
    'bg-slate-700 border-slate-600 text-slate-300',
    'bg-blue-500/15 border-blue-500/30 text-blue-400',
    'bg-amber-500/15 border-amber-500/30 text-amber-400',
    'bg-emerald-500/15 border-emerald-500/30 text-emerald-400',
];

/** Per-skill required level picker (same UX as the profile Skills tab). */
export function RequiredSkillsEditor({ levels, onChange }: {
    levels: Record<string, number>;
    onChange: (skillId: string, level: number) => void;
}) {
    const { data: categories = [] } = useSkillCategories();
    if (categories.length === 0) {
        return (
            <Card className="border-slate-800 bg-slate-900/50">
                <CardContent className="flex flex-col items-center justify-center py-14 gap-2">
                    <Radar className="h-10 w-10 text-slate-700" />
                    <p className="text-sm text-slate-500 italic">No skill categories configured.</p>
                </CardContent>
            </Card>
        );
    }
    return (
        <div className="space-y-4">
            <div className="flex items-center gap-2">
                <Radar className="h-5 w-5 text-pink-500" />
                <h2 className="text-lg font-semibold text-white">Required Skills</h2>
                <p className="text-sm text-slate-400 ml-2">Skills needed for operators on this engagement</p>
            </div>
            {categories.map(cat => (
                <Card key={cat.id} className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                    <CardHeader className="pb-3">
                        <CardTitle className="text-white text-base flex items-center gap-2">
                            <div className="w-3 h-3 rounded-full" style={{ backgroundColor: cat.color || '#6366f1' }} />
                            {cat.name}
                            <span className="text-xs text-slate-600 font-normal">{cat.skills?.length ?? 0} skills</span>
                        </CardTitle>
                    </CardHeader>
                    <CardContent className="space-y-2">
                        {cat.skills?.map(skill => {
                            const level = levels[skill.id] ?? 0;
                            return (
                                <div key={skill.id} className="flex items-center justify-between py-2 px-3 rounded-lg hover:bg-slate-800/40 transition-colors">
                                    <div className="min-w-0 flex-1">
                                        <span className="text-sm text-white font-medium">{skill.name}</span>
                                        {skill.description && <p className="text-xs text-slate-600 truncate">{skill.description}</p>}
                                    </div>
                                    <div className="flex items-center gap-1 shrink-0 ml-4" role="group" aria-label={`${skill.name} required level`}>
                                        {SKILL_LEVELS.map(lvl => (
                                            <button key={lvl.value} type="button" aria-pressed={level === lvl.value}
                                                onClick={() => onChange(skill.id, lvl.value)}
                                                className={cn(
                                                    'px-2.5 py-1 rounded-md text-xs font-medium transition-all border',
                                                    level === lvl.value
                                                        ? LEVEL_ACTIVE[lvl.value] ?? LEVEL_ACTIVE[3]
                                                        : 'bg-transparent border-slate-800 text-slate-600 hover:text-slate-400 hover:border-slate-700',
                                                )}>
                                                {lvl.label}
                                            </button>
                                        ))}
                                    </div>
                                </div>
                            );
                        })}
                    </CardContent>
                </Card>
            ))}
        </div>
    );
}
