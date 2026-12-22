'use client';

/**
 * A block's options form, generated from the kind's JSON Schema
 * (GET /report-blocks → options_schema; lib/report-blocks.ts fieldsFromSchema):
 *
 * | Schema                                   | Control                                  |
 * |------------------------------------------|------------------------------------------|
 * | boolean                                  | switch                                   |
 * | enum (also anyOf [enum, null])           | select ("None" first when nullable)      |
 * | const                                    | read-only text                           |
 * | array of enum / of a pattern             | chips; "in order" ones as an ordered list|
 * | string (also nullable)                   | input with maxLength                     |
 * | integer / number                         | number input                             |
 * | object of strings (patternProperties,    | key / value rows                         |
 * |   additionalProperties + propertyNames)  |                                          |
 * | array of objects ($ref)                  | repeatable sub-form                      |
 *
 * Values in and out are the *stored* options: only what differs from the
 * kind's defaults. Each changed field has its own reset; "Reset to defaults"
 * clears them all.
 */
import { useId, useMemo } from 'react';
import { ArrowDown, ArrowUp, Plus, RotateCcw, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { cn } from '@/lib/utils';
import { SEVERITY_BADGE } from '@/lib/severity';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import {
    COMMON_OPTION_KEYS, changedKeys, fieldsFromSchema, moveItem, resetOption, resolveOptions,
    setOption, toggleChoice, toggleOrdered, valueLabel, type FieldSpec, type Options, type OptionsContext,
} from '@/lib/report-blocks';

const NULL = '__none__';

export interface BlockOptionsFormProps {
    block: ReportBlockKind;
    /** Stored options (only what differs from the defaults). */
    options: Options | null | undefined;
    onChange: (next: Options | null) => void;
    disabled?: boolean;
    ctx?: OptionsContext;
}

export function BlockOptionsForm({ block, options, onChange, disabled, ctx = {} }: BlockOptionsFormProps) {
    const fields = useMemo(() => fieldsFromSchema(block.options_schema), [block.options_schema]);
    const values = resolveOptions(options, block.default_options);
    const changed = new Set(changedKeys(options, block.default_options));
    const own = fields.filter(f => !COMMON_OPTION_KEYS.includes(f.key));
    const common = fields.filter(f => COMMON_OPTION_KEYS.includes(f.key));

    const row = (f: FieldSpec) => (
        <FieldRow key={f.key} field={f} value={values[f.key]} changed={changed.has(f.key)} disabled={disabled} ctx={ctx}
            onChange={v => onChange(setOption(options, block.default_options, f.key, v))}
            onReset={() => onChange(resetOption(options, f.key))} />
    );

    return (
        <div className="space-y-4" data-testid="block-options-form">
            <div className="flex items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Options</h4>
                <Button type="button" variant="ghost" size="sm" className="h-7 gap-1.5 text-xs text-muted-foreground hover:text-foreground"
                    disabled={disabled || changed.size === 0} onClick={() => onChange(null)}>
                    <RotateCcw className="h-3 w-3" /> Reset to defaults
                </Button>
            </div>
            {own.length > 0 && <div className="space-y-4">{own.map(row)}</div>}
            {common.length > 0 && (
                <div className="space-y-3 rounded-lg border border-border bg-secondary/30 p-3">
                    <p className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wide">Heading and pages</p>
                    {common.map(row)}
                </div>
            )}
        </div>
    );
}

function FieldRow({ field, value, changed, disabled, ctx, onChange, onReset }: {
    field: FieldSpec;
    value: unknown;
    changed: boolean;
    disabled?: boolean;
    ctx: OptionsContext;
    onChange: (v: unknown) => void;
    onReset?: () => void;
}) {
    const id = useId();
    const resetBtn = changed && onReset ? (
        <button type="button" onClick={onReset} disabled={disabled} aria-label={`Reset ${field.label} to its default`}
            title="Reset to the default" className="text-muted-foreground hover:text-foreground disabled:opacity-50">
            <RotateCcw className="h-3 w-3" />
        </button>
    ) : null;

    if (field.kind === 'boolean') {
        return (
            <div className="flex items-start gap-3" data-field={field.key} data-kind="boolean">
                <Switch id={id} checked={!!value} onCheckedChange={onChange} disabled={disabled} className="mt-0.5" />
                <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                        <Label htmlFor={id} className="text-sm text-foreground cursor-pointer">{field.label}</Label>
                        {resetBtn}
                    </div>
                    {field.description && <p className="text-xs text-muted-foreground mt-0.5">{field.description}</p>}
                </div>
            </div>
        );
    }

    return (
        <div className="space-y-1.5" data-field={field.key} data-kind={field.kind}>
            <div className="flex items-center gap-2">
                <Label htmlFor={id} className="text-xs text-muted-foreground uppercase tracking-wide">{field.label}</Label>
                {changed && <span className="text-[10px] text-primary">changed</span>}
                {resetBtn}
            </div>
            <FieldControl id={id} field={field} value={value} disabled={disabled} ctx={ctx} onChange={onChange} />
            {field.description && <p className="text-xs text-muted-foreground">{field.description}</p>}
        </div>
    );
}

function FieldControl({ id, field, value, disabled, ctx, onChange }: {
    id?: string;
    field: FieldSpec;
    value: unknown;
    disabled?: boolean;
    ctx: OptionsContext;
    onChange: (v: unknown) => void;
}) {
    switch (field.kind) {
        case 'boolean':
            return <Switch id={id} checked={!!value} onCheckedChange={onChange} disabled={disabled} />;
        case 'enum': {
            const cur = value === null || value === undefined ? NULL : String(value);
            return (
                <Select value={cur} disabled={disabled}
                    onValueChange={v => {
                        if (v === NULL) return onChange(null);
                        const opt = field.options.find(o => String(o) === v);
                        onChange(opt ?? v);
                    }}>
                    <SelectTrigger id={id} className="h-9 bg-background border-input text-foreground"><SelectValue /></SelectTrigger>
                    <SelectContent>
                        {field.options.map(o => (
                            <SelectItem key={o === null ? NULL : String(o)} value={o === null ? NULL : String(o)}>
                                {valueLabel(field.key, o, ctx)}
                            </SelectItem>
                        ))}
                    </SelectContent>
                </Select>
            );
        }
        case 'const':
            return <p id={id} className="text-sm text-foreground">{valueLabel(field.key, field.value, ctx)}</p>;
        case 'multi':
            return field.ordered
                ? <OrderedChoices field={field} value={(value as string[]) ?? []} disabled={disabled} ctx={ctx} onChange={onChange} />
                : <ChoiceChips field={field} value={(value as string[]) ?? []} disabled={disabled} ctx={ctx} onChange={onChange} />;
        case 'string':
            return (
                <Input id={id} value={(value as string | null) ?? ''} maxLength={field.maxLength} disabled={disabled}
                    onChange={e => onChange(field.nullable && e.target.value === '' ? null : e.target.value)}
                    className="h-9 bg-background border-input text-foreground" />
            );
        case 'number':
            return (
                <Input id={id} type="number" value={value === null || value === undefined ? '' : String(value)} disabled={disabled}
                    min={field.minimum} max={field.maximum} step={field.integer ? 1 : 'any'}
                    onChange={e => {
                        const raw = e.target.value;
                        if (raw === '') return onChange(field.nullable ? null : field.default);
                        const n = field.integer ? parseInt(raw, 10) : Number(raw);
                        if (Number.isFinite(n)) onChange(n);
                    }}
                    className="h-9 w-32 bg-background border-input text-foreground" />
            );
        case 'map':
            return <KeyValueRows field={field} value={(value as Record<string, string>) ?? {}} disabled={disabled} ctx={ctx} onChange={onChange} />;
        case 'list':
            return <ObjectList field={field} value={(value as Record<string, unknown>[]) ?? []} disabled={disabled} ctx={ctx} onChange={onChange} />;
        default:
            return <p className="text-xs text-muted-foreground font-mono break-all">{JSON.stringify(value)}</p>;
    }
}

/** The choices a multi / map field offers: its literals, then open-ended
 *  ones (`cf:<key>` for each custom finding field shown in reports). */
function choicesFor(options: string[], prefixes: string[], ctx: OptionsContext): string[] {
    const dynamic = prefixes.includes('cf:') ? Object.keys(ctx.customFields ?? {}).map(k => `cf:${k}`) : [];
    return [...options, ...dynamic];
}

function chipClass(key: string, option: string, on: boolean) {
    if (on && key === 'severities' && SEVERITY_BADGE[option]) return cn('border', SEVERITY_BADGE[option]);
    return on
        ? 'border border-primary/50 bg-primary/15 text-foreground'
        : 'border border-border bg-transparent text-muted-foreground hover:text-foreground hover:bg-accent';
}

function ChoiceChips({ field, value, disabled, ctx, onChange }: {
    field: Extract<FieldSpec, { kind: 'multi' }>;
    value: string[];
    disabled?: boolean;
    ctx: OptionsContext;
    onChange: (v: string[]) => void;
}) {
    const choices = choicesFor(field.options, field.prefixes, ctx);
    return (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label={field.label}>
            {choices.map(o => {
                const on = value.includes(o);
                const atMin = on && field.minItems !== undefined && value.length <= field.minItems;
                const atMax = !on && field.maxItems !== undefined && value.length >= field.maxItems;
                return (
                    <button key={o} type="button" aria-pressed={on} disabled={disabled || atMin || atMax}
                        onClick={() => onChange(toggleChoice(value, o, choices))}
                        className={cn('rounded-full px-2.5 py-0.5 text-xs transition-colors disabled:opacity-60', chipClass(field.key, o, on))}>
                        {valueLabel(field.key, o, ctx)}
                    </button>
                );
            })}
            {value.length === 0 && <span className="text-xs text-amber-500 self-center">None chosen</span>}
        </div>
    );
}

function OrderedChoices({ field, value, disabled, ctx, onChange }: {
    field: Extract<FieldSpec, { kind: 'multi' }>;
    value: string[];
    disabled?: boolean;
    ctx: OptionsContext;
    onChange: (v: string[]) => void;
}) {
    const choices = choicesFor(field.options, field.prefixes, ctx);
    const unused = choices.filter(o => !value.includes(o));
    const atMax = field.maxItems !== undefined && value.length >= field.maxItems;
    const atMin = field.minItems !== undefined && value.length <= field.minItems;
    return (
        <div className="space-y-2">
            <ol className="space-y-1" aria-label={`${field.label}, in order`}>
                {value.map((v, i) => (
                    <li key={v} className="flex items-center gap-2 rounded-md border border-border bg-secondary/40 px-2 py-1">
                        <span className="w-5 text-[10px] text-muted-foreground tabular-nums">{i + 1}</span>
                        <span className="flex-1 min-w-0 truncate text-sm text-foreground">{valueLabel(field.key, v, ctx)}</span>
                        <button type="button" aria-label={`Move ${valueLabel(field.key, v, ctx)} up`} disabled={disabled || i === 0}
                            onClick={() => onChange(moveItem(value, i, -1))} className="p-0.5 text-muted-foreground hover:text-foreground disabled:opacity-30">
                            <ArrowUp className="h-3.5 w-3.5" />
                        </button>
                        <button type="button" aria-label={`Move ${valueLabel(field.key, v, ctx)} down`} disabled={disabled || i === value.length - 1}
                            onClick={() => onChange(moveItem(value, i, 1))} className="p-0.5 text-muted-foreground hover:text-foreground disabled:opacity-30">
                            <ArrowDown className="h-3.5 w-3.5" />
                        </button>
                        <button type="button" aria-label={`Remove ${valueLabel(field.key, v, ctx)}`} disabled={disabled || atMin}
                            onClick={() => onChange(toggleOrdered(value, v))} className="p-0.5 text-muted-foreground hover:text-destructive disabled:opacity-30">
                            <X className="h-3.5 w-3.5" />
                        </button>
                    </li>
                ))}
                {value.length === 0 && <li className="text-xs text-amber-500">None chosen</li>}
            </ol>
            {unused.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-muted-foreground">Add:</span>
                    {unused.map(o => (
                        <button key={o} type="button" disabled={disabled || atMax} onClick={() => onChange(toggleOrdered(value, o))}
                            className={cn('rounded-full px-2.5 py-0.5 text-xs transition-colors disabled:opacity-50', chipClass(field.key, o, false))}>
                            <Plus className="inline h-3 w-3 -mt-px mr-0.5" />{valueLabel(field.key, o, ctx)}
                        </button>
                    ))}
                </div>
            )}
        </div>
    );
}

function KeyValueRows({ field, value, disabled, ctx, onChange }: {
    field: Extract<FieldSpec, { kind: 'map' }>;
    value: Record<string, string>;
    disabled?: boolean;
    ctx: OptionsContext;
    onChange: (v: Record<string, string>) => void;
}) {
    const keys = field.keyOptions ? choicesFor(field.keyOptions, field.keyPrefixes, ctx) : null;
    const entries = Object.entries(value);
    const unused = keys ? keys.filter(k => !(k in value)) : [];
    const atMax = field.maxProperties !== undefined && entries.length >= field.maxProperties;
    const rename = (from: string, to: string) => {
        const next: Record<string, string> = {};
        for (const [k, v] of entries) next[k === from ? to : k] = v;
        onChange(next);
    };
    const remove = (k: string) => {
        const { [k]: _drop, ...rest } = value;
        void _drop;
        onChange(rest);
    };
    return (
        <div className="space-y-1.5">
            {entries.map(([k, v]) => (
                <div key={k} className="flex items-center gap-2">
                    {keys ? (
                        <Select value={k} disabled={disabled} onValueChange={to => rename(k, to)}>
                            <SelectTrigger aria-label="Which" className="h-9 w-44 shrink-0 bg-background border-input text-foreground"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {[k, ...unused].map(o => <SelectItem key={o} value={o}>{valueLabel(field.key, o, ctx)}</SelectItem>)}
                            </SelectContent>
                        </Select>
                    ) : (
                        <Input aria-label="Key" value={k} disabled={disabled} onChange={e => rename(k, e.target.value)}
                            className="h-9 w-44 shrink-0 bg-background border-input text-foreground" />
                    )}
                    <Input aria-label={`Text for ${valueLabel(field.key, k, ctx)}`} value={v} maxLength={field.maxLength} disabled={disabled}
                        onChange={e => onChange({ ...value, [k]: e.target.value })}
                        className="h-9 flex-1 bg-background border-input text-foreground" />
                    <Button type="button" variant="ghost" size="icon" aria-label={`Remove ${valueLabel(field.key, k, ctx)}`} disabled={disabled}
                        onClick={() => remove(k)} className="h-8 w-8 text-muted-foreground hover:text-destructive">
                        <X className="h-3.5 w-3.5" />
                    </Button>
                </div>
            ))}
            {entries.length === 0 && <p className="text-xs text-muted-foreground">None: the defaults apply.</p>}
            <Button type="button" variant="outline" size="sm" className="h-7 gap-1 text-xs border-border"
                disabled={disabled || atMax || (keys !== null && unused.length === 0)}
                onClick={() => onChange({ ...value, [keys ? unused[0] : `key_${entries.length + 1}`]: '' })}>
                <Plus className="h-3 w-3" /> Add
            </Button>
        </div>
    );
}

/** A new item of a list field: each sub-field's default, else (when
 *  required) its first choice. */
function newListItem(itemFields: FieldSpec[]): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const f of itemFields) {
        if (f.default !== undefined) out[f.key] = f.default;
        else if (f.kind === 'enum') out[f.key] = f.options.find(o => o !== null) ?? null;
        else if (f.kind === 'boolean') out[f.key] = false;
        else out[f.key] = null;
    }
    return out;
}

function ObjectList({ field, value, disabled, ctx, onChange }: {
    field: Extract<FieldSpec, { kind: 'list' }>;
    value: Record<string, unknown>[];
    disabled?: boolean;
    ctx: OptionsContext;
    onChange: (v: Record<string, unknown>[]) => void;
}) {
    const atMax = field.maxItems !== undefined && value.length >= field.maxItems;
    const atMin = field.minItems !== undefined && value.length <= field.minItems;
    const set = (i: number, patch: Record<string, unknown>) => onChange(value.map((x, j) => (j === i ? { ...x, ...patch } : x)));
    return (
        <div className="space-y-2">
            {value.map((item, i) => (
                <div key={i} className="rounded-md border border-border bg-secondary/30 p-2.5 space-y-2" data-list-item={i}>
                    <div className="flex items-center gap-1">
                        <span className="flex-1 text-[11px] text-muted-foreground">{i + 1}</span>
                        <button type="button" aria-label="Move up" disabled={disabled || i === 0} onClick={() => onChange(moveItem(value, i, -1))}
                            className="p-0.5 text-muted-foreground hover:text-foreground disabled:opacity-30"><ArrowUp className="h-3.5 w-3.5" /></button>
                        <button type="button" aria-label="Move down" disabled={disabled || i === value.length - 1} onClick={() => onChange(moveItem(value, i, 1))}
                            className="p-0.5 text-muted-foreground hover:text-foreground disabled:opacity-30"><ArrowDown className="h-3.5 w-3.5" /></button>
                        <button type="button" aria-label="Remove" disabled={disabled || atMin} onClick={() => onChange(value.filter((_, j) => j !== i))}
                            className="p-0.5 text-muted-foreground hover:text-destructive disabled:opacity-30"><X className="h-3.5 w-3.5" /></button>
                    </div>
                    <div className="grid gap-2 sm:grid-cols-3">
                        {field.itemFields.map(sub => (
                            <div key={sub.key} className="space-y-1 min-w-0">
                                <Label className="text-[11px] text-muted-foreground">{sub.label}</Label>
                                <FieldControl field={sub} value={item[sub.key]} disabled={disabled} ctx={ctx}
                                    onChange={v => set(i, { [sub.key]: v })} />
                            </div>
                        ))}
                    </div>
                </div>
            ))}
            {value.length === 0 && <p className="text-xs text-muted-foreground">None.</p>}
            <Button type="button" variant="outline" size="sm" className="h-7 gap-1 text-xs border-border" disabled={disabled || atMax}
                onClick={() => onChange([...value, newListItem(field.itemFields)])}>
                <Plus className="h-3 w-3" /> Add
            </Button>
        </div>
    );
}
