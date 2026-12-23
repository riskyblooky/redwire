/**
 * Report blocks: what the layout editor needs to know about a block kind,
 * worked out from the registry (GET /report-blocks), with no React.
 *
 * - `fieldsFromSchema`: a block's options JSON Schema as a list of form
 *   fields (the options form renders these; nothing is hard-coded per kind);
 * - option values: stored options are only the keys that differ from the
 *   defaults (the backend writes what is sent, so a later default change
 *   reaches untouched blocks): `resolveOptions`, `setOption`, `resetOption`;
 * - labels for keys and values, a one-line summary of what differs;
 * - which formats leave a block out, and the picker's groups.
 */
import type { JsonSchema, ReportBlockKind } from '@/lib/hooks/use-report-blocks';

// ── Formats ──

export const DOCUMENT_FORMATS = ['pdf', 'docx', 'html', 'markdown'] as const;
export const FORMAT_LABELS: Record<string, string> = {
    pdf: 'PDF', docx: 'Word', html: 'HTML', markdown: 'Markdown',
};

/** Document formats that leave this block out. */
export function missingFormats(block: Pick<ReportBlockKind, 'formats'>): string[] {
    return DOCUMENT_FORMATS.filter(f => !block.formats.includes(f));
}

// ── Picker groups ──

const GROUPS: { label: string; kinds: string[] }[] = [
    { label: 'Front matter', kinds: ['cover', 'contents', 'key_facts', 'risk_overview'] },
    { label: 'Text', kinds: ['text', 'severity_definitions'] },
    { label: 'Findings', kinds: ['findings_summary', 'finding_details', 'retest_results', 'previous_findings'] },
    { label: 'Attack and detection', kinds: ['attack_narrative', 'fix_priorities', 'detection_results', 'attack_coverage'] },
    { label: 'Engagement records', kinds: ['test_cases', 'cleanup', 'scope_assets', 'team', 'document_control'] },
];

/** The registry in picker groups, registry order kept within a group; a kind
 *  this list doesn't know yet goes under "Other". */
export function groupBlocks(registry: ReportBlockKind[]): { label: string; blocks: ReportBlockKind[] }[] {
    const out = GROUPS.map(g => ({ label: g.label, blocks: registry.filter(b => g.kinds.includes(b.kind)) }));
    const known = new Set(GROUPS.flatMap(g => g.kinds));
    const other = registry.filter(b => !known.has(b.kind));
    if (other.length) out.push({ label: 'Other', blocks: other });
    return out.filter(g => g.blocks.length > 0);
}

// ── Schema → fields ──

/** Options every block has; the form shows them after the block's own. */
export const COMMON_OPTION_KEYS = ['show_title', 'numbered', 'landscape', 'hide_when_empty'];

interface FieldBase {
    key: string;
    label: string;
    description?: string;
    default?: unknown;
}

export type FieldSpec =
    | FieldBase & { kind: 'boolean' }
    | FieldBase & { kind: 'enum'; options: (string | number | null)[]; nullable: boolean }
    | FieldBase & { kind: 'const'; value: unknown }
    /** An array of choices. `ordered`: the order matters (columns, fields).
     *  `prefixes`: open-ended choices such as `cf:<key>` (custom fields). */
    | FieldBase & { kind: 'multi'; options: string[]; prefixes: string[]; ordered: boolean; minItems?: number; maxItems?: number }
    | FieldBase & { kind: 'string'; maxLength?: number; nullable: boolean }
    | FieldBase & { kind: 'number'; integer: boolean; minimum?: number; maximum?: number; nullable: boolean }
    /** An object of strings (field_labels, definitions): key/value rows. */
    | FieldBase & { kind: 'map'; keyOptions: string[] | null; keyPrefixes: string[]; maxLength?: number; maxProperties?: number }
    /** An array of objects (key_facts' facts): a repeatable sub-form. */
    | FieldBase & { kind: 'list'; itemFields: FieldSpec[]; minItems?: number; maxItems?: number }
    | FieldBase & { kind: 'unsupported' };

function deref(node: JsonSchema | undefined, root: JsonSchema): JsonSchema {
    let n = node ?? {};
    for (let i = 0; i < 8 && n.$ref; i++) {
        const name = n.$ref.replace(/^#\/(\$defs|definitions)\//, '');
        const target = root.$defs?.[name];
        const { $ref: _ref, ...rest } = n;
        void _ref;
        n = { ...(target ?? {}), ...rest };
    }
    return n;
}

const typeIs = (s: JsonSchema, t: string) => s.type === t || (Array.isArray(s.type) && s.type.includes(t));

/** Literal choices and open prefixes in a pattern like
 *  `^(description|impact|cf:[a-z0-9_]{1,64})$`. */
export function patternChoices(pattern?: string): { literals: string[]; prefixes: string[] } {
    if (!pattern) return { literals: [], prefixes: [] };
    let p = pattern.replace(/^\^/, '').replace(/\$$/, '');
    if (p.startsWith('(') && p.endsWith(')')) p = p.slice(1, -1);
    const alts: string[] = [];
    let depth = 0, cur = '';
    for (const ch of p) {
        if (ch === '(' || ch === '[' || ch === '{') depth++;
        if (ch === ')' || ch === ']' || ch === '}') depth--;
        if (ch === '|' && depth === 0) { alts.push(cur); cur = ''; } else cur += ch;
    }
    alts.push(cur);
    const literals: string[] = [], prefixes: string[] = [];
    for (const a of alts) {
        if (/^[A-Za-z0-9_]+$/.test(a)) literals.push(a);
        else {
            const m = /^([A-Za-z0-9_]+:)/.exec(a);
            if (m) prefixes.push(m[1]);
        }
    }
    return { literals, prefixes };
}

function fieldFromProperty(key: string, raw: JsonSchema, root: JsonSchema): FieldSpec {
    const outer = deref(raw, root);
    const base: FieldBase = {
        key, label: optionLabel(key, outer.title), description: outer.description, default: outer.default,
    };
    if ('const' in outer) return { ...base, kind: 'const', value: outer.const };

    // Nullable: anyOf [X, {type: null}].
    let s = outer;
    let nullable = false;
    const alts = outer.anyOf ?? outer.oneOf;
    if (alts) {
        const nonNull = alts.filter(a => !typeIs(a, 'null'));
        nullable = nonNull.length < alts.length;
        if (nonNull.length === 1) s = { ...deref(nonNull[0], root), title: outer.title, description: outer.description, default: outer.default };
        else return { ...base, kind: 'unsupported' };
    }
    if (typeIs(s, 'null')) nullable = true;

    if (s.enum) {
        const hasNull = s.enum.includes(null);
        const options = s.enum.filter(v => v !== null && typeof v !== 'boolean') as (string | number)[];
        const isNullable = nullable || hasNull;
        return { ...base, kind: 'enum', options: isNullable ? [null, ...options] : options, nullable: isNullable };
    }
    if (typeIs(s, 'boolean')) return { ...base, kind: 'boolean' };
    if (typeIs(s, 'string')) return { ...base, kind: 'string', maxLength: s.maxLength, nullable };
    if (typeIs(s, 'integer') || typeIs(s, 'number')) {
        return { ...base, kind: 'number', integer: typeIs(s, 'integer'), minimum: s.minimum, maximum: s.maximum, nullable };
    }
    if (typeIs(s, 'array')) {
        const items = deref(s.items, root);
        // "Fields, in order" / "in the order they print": the order matters.
        const ordered = /\bin (the )?order\b/i.test(s.description ?? '');
        if (items.enum) {
            return { ...base, kind: 'multi', options: items.enum.filter(v => typeof v === 'string') as string[], prefixes: [],
                ordered, minItems: s.minItems, maxItems: s.maxItems };
        }
        if (items.pattern) {
            const { literals, prefixes } = patternChoices(items.pattern);
            return { ...base, kind: 'multi', options: literals, prefixes, ordered, minItems: s.minItems, maxItems: s.maxItems };
        }
        if (typeIs(items, 'object') && items.properties) {
            const itemFields = Object.entries(items.properties).map(([k, v]) => fieldFromProperty(k, v, root));
            return { ...base, kind: 'list', itemFields, minItems: s.minItems, maxItems: s.maxItems };
        }
        return { ...base, kind: 'unsupported' };
    }
    if (typeIs(s, 'object') && !s.properties) {
        let valueSchema: JsonSchema | undefined;
        let keyOptions: string[] | null = null;
        let keyPrefixes: string[] = [];
        if (s.patternProperties) {
            const [[pat, v]] = Object.entries(s.patternProperties);
            valueSchema = deref(v, root);
            const c = patternChoices(pat);
            keyOptions = c.literals;
            keyPrefixes = c.prefixes;
        } else if (s.additionalProperties && typeof s.additionalProperties === 'object') {
            valueSchema = deref(s.additionalProperties, root);
            const names = s.propertyNames?.enum?.filter(v => typeof v === 'string') as string[] | undefined;
            keyOptions = names ?? null;
        }
        if (valueSchema && typeIs(valueSchema, 'string')) {
            return { ...base, kind: 'map', keyOptions, keyPrefixes, maxLength: valueSchema.maxLength, maxProperties: s.maxProperties };
        }
    }
    return { ...base, kind: 'unsupported' };
}

/** A block's options as form fields: its own options first, then the ones
 *  every block has (COMMON_OPTION_KEYS). */
export function fieldsFromSchema(schema: JsonSchema): FieldSpec[] {
    const props = Object.entries(schema.properties ?? {}).map(([k, v]) => fieldFromProperty(k, v, schema));
    const own = props.filter(f => !COMMON_OPTION_KEYS.includes(f.key));
    const common = props.filter(f => COMMON_OPTION_KEYS.includes(f.key));
    return [...own, ...common];
}

// ── Labels ──

const KEY_LABELS: Record<string, string> = {
    show_title: 'Print the title', numbered: 'Number the heading', landscape: 'Landscape pages',
    hide_when_empty: 'Hide when empty', severities: 'Severities', status_groups: 'Statuses', fields: 'Fields',
    field_labels: 'Field headings', layout: 'Layout', compact_from: 'Compact from', evidence: 'Evidence',
    show_assets: 'Affected assets', show_vector: 'Score vector', attack_path: 'Attack path graph',
    columns: 'Columns', group_by: 'Group by', show_distribution: 'Severity bar', show_exposure: 'Exposure chart',
    show_table: 'Table', show_details: 'Details', only_in_scope: 'In-scope assets only',
    only_with_findings: 'Only assets with findings', show_scores: 'Score ranges', definitions: 'Own wording',
    show_role: 'Roles', show_email: 'E-mail addresses', show_history: 'Earlier versions', show_issuer: 'Who issued each',
    facts: 'Figures', figure: 'Figure', label: 'Caption', value: 'Value', depth: 'Depth', mode: 'Mode',
    show_hash: 'File hash (SHA-256)', show_techniques: 'ATT&CK techniques', show_detection: 'Detection',
    show_findings: 'Findings each step led to', show_not_executed: 'Test cases not run yet',
    outcomes: 'Results listed', show_summary: 'Headline figures', show_executed_at: 'When each ran',
    show_notes: 'Notes', style: 'Style', sources: 'Techniques from', show_names: 'Technique names',
    show_refs: 'Findings and test cases', all_tactics: 'Every tactic', baseline: 'Compare with',
    show_new: 'New findings', only_in_document: 'Only findings in this report',
    show_paths: 'Paths each fix breaks', paths_each: 'Paths listed per fix', show_graph: 'Attack graph with the fixes',
    view: 'Graph',
};

function sentenceCase(s: string): string {
    const words = s.replace(/_/g, ' ').trim().split(/\s+/);
    return words.map((w, i) => (i === 0 ? w[0].toUpperCase() + w.slice(1).toLowerCase() : w.toLowerCase())).join(' ');
}

/** A pretty label for an option key (falls back on the schema's title). */
export function optionLabel(key: string, schemaTitle?: string): string {
    return KEY_LABELS[key] ?? sentenceCase(schemaTitle || key);
}

export const SEVERITY_LABELS: Record<string, string> = {
    CRITICAL: 'Critical', HIGH: 'High', MEDIUM: 'Medium', LOW: 'Low', INFO: 'Info',
};

const VALUE_LABELS: Record<string, Record<string, string>> = {
    status_groups: { open: 'Open', progress: 'In progress', remediated: 'Remediated', accepted: 'Accepted' },
    fields: {
        description: 'Description', impact: 'Impact', steps_to_reproduce: 'Steps to reproduce',
        technical_details: 'Technical details', mitigations: 'Remediation', fix_verification: 'How to confirm the fix',
        references: 'References',
    },
    layout: { page_each: 'Each finding on a new page', flow: 'One after another' },
    compact_from: { null: 'None', MEDIUM: 'Medium and below', LOW: 'Low and below', INFO: 'Info only' },
    evidence: { inline: 'Under each finding', appendix: 'In an appendix', none: 'Left out' },
    group_by: {
        null: 'No grouping', severity: 'Severity', status: 'Status', category: 'Category', asset: 'Asset',
        result: 'Detection result', time: 'In the order they ran',
    },
    columns: {
        ref: 'Ref', title: 'Title', severity: 'Severity', score: 'Score', status: 'Status', assets: 'Assets',
        category: 'Category', page: 'Page', name: 'Name', type: 'Type', identifier: 'Identifier', findings: 'Findings',
    },
    depth: { 1: 'Chapters only', 2: 'Chapters and their findings' },
    figure: {
        findings: 'Findings', critical: 'Critical', high: 'High', medium: 'Medium', low: 'Low', info: 'Info',
        open: 'Open', in_progress: 'In progress', remediated: 'Remediated', accepted: 'Accepted',
        testcases: 'Test cases', testcases_executed: 'Test cases executed', attacks_succeeded: 'Attacks succeeded',
        attacks_blocked: 'Attacks blocked', detected: 'Detected', missed: 'Missed', custom: 'Custom value',
    },
    mode: { graph: 'Attack graph', timeline: 'Timeline', both: 'Graph and timeline' },
    view: { path: 'Attack path', everything: 'Everything' },
    unlinked_findings: { group: 'Group by asset', show: 'Show each one', hide: 'Leave out' },
    outcomes: { detected: 'Detected', partial: 'Partially detected', missed: 'Not detected', not_assessed: 'Not assessed' },
    style: { table: 'Table', heatmap: 'Heat map' },
    sources: { findings: 'Findings', testcases: 'Test cases' },
    baseline: { latest_issued: 'Latest issued report' },
};
// Keys whose values (or map keys) are another key's values.
const VALUE_ALIAS: Record<string, string> = { field_labels: 'fields', definitions: 'severities' };

export interface OptionsContext {
    /** Custom finding fields shown in reports, by field_key. */
    customFields?: Record<string, string>;
}

/** A pretty label for one value of an option. */
export function valueLabel(key: string, value: unknown, ctx: OptionsContext = {}): string {
    const k = VALUE_ALIAS[key] ?? key;
    if (value === null || value === undefined) return VALUE_LABELS[k]?.null ?? 'None';
    const v = String(value);
    if (v.startsWith('cf:')) {
        const name = ctx.customFields?.[v.slice(3)];
        return name ? `${name} (custom)` : `Custom field ${v.slice(3)}`;
    }
    return VALUE_LABELS[k]?.[v] ?? SEVERITY_LABELS[v] ?? sentenceCase(v);
}

// ── Values ──

export function deepEqual(a: unknown, b: unknown): boolean {
    if (a === b) return true;
    if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    if (Array.isArray(a)) {
        const bb = b as unknown[];
        return a.length === bb.length && a.every((x, i) => deepEqual(x, bb[i]));
    }
    const ak = Object.keys(a as object), bk = Object.keys(b as object);
    return ak.length === bk.length
        && ak.every(k => deepEqual((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]));
}

export type Options = Record<string, unknown>;

/** Every option's value: the stored ones over the defaults. */
export function resolveOptions(stored: Options | null | undefined, defaults: Options): Options {
    return { ...defaults, ...(stored ?? {}) };
}

/** Only the keys that differ from the defaults (null when none do). */
export function compactOptions(values: Options, defaults: Options): Options | null {
    const out: Options = {};
    for (const [k, v] of Object.entries(values)) {
        if (!(k in defaults) || !deepEqual(v, defaults[k])) out[k] = v;
    }
    return Object.keys(out).length ? out : null;
}

export function setOption(stored: Options | null | undefined, defaults: Options, key: string, value: unknown): Options | null {
    return compactOptions({ ...resolveOptions(stored, defaults), [key]: value }, defaults);
}

export function resetOption(stored: Options | null | undefined, key: string): Options | null {
    if (!stored) return null;
    const { [key]: _drop, ...rest } = stored;
    void _drop;
    return Object.keys(rest).length ? rest : null;
}

/** Option keys whose value differs from the default. */
export function changedKeys(stored: Options | null | undefined, defaults: Options): string[] {
    return Object.keys(compactOptions(resolveOptions(stored, defaults), defaults) ?? {});
}

// ── Multi-select helpers ──

/** Unordered choice: toggled, kept in the options' order (open-ended values
 *  such as custom fields after them). */
export function toggleChoice(value: string[], option: string, options: string[]): string[] {
    const on = value.includes(option);
    const next = on ? value.filter(v => v !== option) : [...value, option];
    const known = options.filter(o => next.includes(o));
    return [...known, ...next.filter(v => !options.includes(v))];
}

/** Ordered choice: removed where it is, or added at the end. */
export function toggleOrdered(value: string[], option: string): string[] {
    return value.includes(option) ? value.filter(v => v !== option) : [...value, option];
}

/** Moves item `i` one place up (-1) or down (+1). */
export function moveItem<T>(list: T[], i: number, dir: -1 | 1): T[] {
    const j = i + dir;
    if (j < 0 || j >= list.length) return list;
    const next = [...list];
    [next[i], next[j]] = [next[j], next[i]];
    return next;
}

// ── Summary ──

function formatValue(field: FieldSpec | undefined, key: string, v: unknown, ctx: OptionsContext, dflt?: unknown): string {
    if (typeof v === 'boolean') return v ? 'on' : 'off';
    if (Array.isArray(v)) {
        if (v.length === 0) return 'none';
        // The default choices in another order.
        if (Array.isArray(dflt) && dflt.length === v.length && v.every(x => dflt.includes(x))) return 'reordered';
        if (field?.kind === 'list') {
            const sub = (x: unknown) => {
                const o = (x ?? {}) as Record<string, unknown>;
                return (o.label as string) || valueLabel('figure', o.figure, ctx);
            };
            return v.map(sub).join(', ');
        }
        if (field?.kind === 'multi' && !field.ordered && field.prefixes.length === 0 && v.length === field.options.length) return 'all';
        if (v.length > 4) return `${v.length} chosen`;
        return v.map(x => valueLabel(key, x, ctx)).join(', ');
    }
    if (v && typeof v === 'object') {
        const n = Object.keys(v).length;
        return `${n} set`;
    }
    return valueLabel(key, v, ctx);
}

/** One line of what differs from the block's defaults, e.g.
 *  "Severities: Critical, High · Layout: One after another". Empty when
 *  nothing does. */
export function summariseOptions(block: ReportBlockKind, stored: Options | null | undefined, ctx: OptionsContext = {}): string {
    const keys = changedKeys(stored, block.default_options);
    if (!keys.length) return '';
    const fields = new Map(fieldsFromSchema(block.options_schema).map(f => [f.key, f]));
    const values = resolveOptions(stored, block.default_options);
    // Block-specific options first, then the shared ones.
    keys.sort((a, b) => Number(COMMON_OPTION_KEYS.includes(a)) - Number(COMMON_OPTION_KEYS.includes(b)));
    return keys.map(k => `${fields.get(k)?.label ?? optionLabel(k)}: ${formatValue(fields.get(k), k, values[k], ctx, block.default_options[k])}`).join(' · ');
}

// ── API errors ──

/** A failed layout / template save's 422, by section index ("Value error,"
 *  dropped), plus anything not about one section. */
export function sectionErrorsFrom(error: unknown): { bySection: Record<number, string>; general: string[] } {
    const detail = (error as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response?.data?.detail;
    const bySection: Record<number, string> = {};
    const general: string[] = [];
    if (!Array.isArray(detail)) return { bySection, general };
    for (const d of detail) {
        const item = d as { loc?: unknown[]; msg?: string } | null;
        const msg = (item?.msg ?? String(d)).replace(/^Value error, /, '');
        const loc = Array.isArray(item?.loc) ? item!.loc : [];
        const at = loc.indexOf('sections');
        const idx = at >= 0 ? loc[at + 1] : undefined;
        if (typeof idx === 'number') bySection[idx] = bySection[idx] ? `${bySection[idx]} ${msg}` : msg;
        else general.push(msg);
    }
    return { bySection, general };
}
