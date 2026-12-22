import { describe, expect, it } from 'vitest';
import registryJson from './fixtures/report-blocks.json';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import {
    changedKeys, compactOptions, fieldsFromSchema, groupBlocks, missingFormats, moveItem, patternChoices,
    resetOption, resolveOptions, sectionErrorsFrom, setOption, summariseOptions, toggleChoice, toggleOrdered,
    valueLabel, type FieldSpec,
} from '@/lib/report-blocks';

// GET /report-blocks as the backend serves it (regenerated at M10).
const registry = registryJson as unknown as ReportBlockKind[];
const kind = (k: string) => registry.find(b => b.kind === k)!;
const field = (k: string, key: string) => fieldsFromSchema(kind(k).options_schema).find(f => f.key === key)!;

describe('fieldsFromSchema', () => {
    it('maps every option of every kind to a known control (none unsupported)', () => {
        for (const b of registry) {
            const fields = fieldsFromSchema(b.options_schema);
            expect(fields.map(f => f.key).sort()).toEqual(Object.keys(b.options_schema.properties ?? {}).sort());
            expect(fields.filter(f => f.kind === 'unsupported').map(f => `${b.kind}.${f.key}`)).toEqual([]);
        }
    });

    it('puts the block-specific options before the ones every block has', () => {
        const keys = fieldsFromSchema(kind('finding_details').options_schema).map(f => f.key);
        expect(keys.slice(-4)).toEqual(['show_title', 'numbered', 'landscape', 'hide_when_empty']);
        expect(keys[0]).toBe('severities');
    });

    it('boolean → switch, with its default', () => {
        expect(field('finding_details', 'show_vector')).toMatchObject({ kind: 'boolean', default: true, label: 'Score vector' });
    });

    it('enum → select; anyOf [enum, null] → nullable select with None first', () => {
        expect(field('finding_details', 'layout')).toMatchObject({ kind: 'enum', options: ['page_each', 'flow'], nullable: false });
        expect(field('finding_details', 'compact_from')).toMatchObject({ kind: 'enum', options: [null, 'MEDIUM', 'LOW', 'INFO'], nullable: true, default: 'LOW' });
        expect(field('findings_summary', 'group_by')).toMatchObject({ kind: 'enum', nullable: true, default: null });
        // Integer enums keep their numbers.
        expect(field('contents', 'depth')).toMatchObject({ kind: 'enum', options: [1, 2] });
    });

    it('const → read-only', () => {
        const schema = { type: 'object', properties: { mode: { const: 'graph', title: 'Mode' } } } as unknown as Parameters<typeof fieldsFromSchema>[0];
        expect(fieldsFromSchema(schema)[0]).toMatchObject({ kind: 'const', value: 'graph' });
    });

    it('the M10 kinds: narrative mode, coverage style, detection outcomes, retest baseline', () => {
        expect(field('attack_narrative', 'mode')).toMatchObject({ kind: 'enum', options: ['graph', 'timeline', 'both'], default: 'graph' });
        expect(field('attack_coverage', 'style')).toMatchObject({ kind: 'enum', options: ['table', 'heatmap'], label: 'Style' });
        expect(field('detection_results', 'outcomes')).toMatchObject({ kind: 'multi', options: ['detected', 'partial', 'missed', 'not_assessed'] });
        expect(field('retest_results', 'baseline')).toMatchObject({ kind: 'string', default: 'latest_issued', label: 'Compare with' });
        expect(valueLabel('mode', 'both')).toBe('Graph and timeline');
        expect(valueLabel('outcomes', 'missed')).toBe('Not detected');
        expect(valueLabel('group_by', 'result')).toBe('Detection result');
    });

    it('array of enum → multi; "in order" descriptions make it ordered', () => {
        const sev = field('finding_details', 'severities') as Extract<FieldSpec, { kind: 'multi' }>;
        expect(sev).toMatchObject({ kind: 'multi', ordered: false, maxItems: 5, options: ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'] });
        expect(field('findings_summary', 'columns')).toMatchObject({ kind: 'multi', ordered: true, maxItems: 8 });
        expect(field('scope_assets', 'columns')).toMatchObject({ kind: 'multi', ordered: true, minItems: 1 });
    });

    it('array of a pattern → multi with the literals and the cf: prefix for custom fields', () => {
        expect(field('finding_details', 'fields')).toMatchObject({
            kind: 'multi', ordered: true, prefixes: ['cf:'],
            options: ['description', 'impact', 'steps_to_reproduce', 'technical_details', 'mitigations', 'fix_verification', 'references'],
        });
    });

    it('object of strings → key/value rows, keys from patternProperties or propertyNames', () => {
        expect(field('finding_details', 'field_labels')).toMatchObject({
            kind: 'map', maxLength: 80, maxProperties: 40, keyPrefixes: ['cf:'],
            keyOptions: ['description', 'impact', 'steps_to_reproduce', 'technical_details', 'mitigations', 'fix_verification', 'references'],
        });
        expect(field('severity_definitions', 'definitions')).toMatchObject({
            kind: 'map', maxLength: 500, keyOptions: ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'],
        });
    });

    it('array of $ref objects → repeatable sub-form', () => {
        const facts = field('key_facts', 'facts') as Extract<FieldSpec, { kind: 'list' }>;
        expect(facts).toMatchObject({ kind: 'list', maxItems: 4 });
        expect(facts.itemFields.map(f => [f.key, f.kind])).toEqual([['figure', 'enum'], ['label', 'string'], ['value', 'string']]);
        expect(facts.itemFields[1]).toMatchObject({ nullable: true, maxLength: 40 });
    });

    it('nullable strings and plain numbers', () => {
        const f = fieldsFromSchema({
            type: 'object',
            properties: {
                note: { anyOf: [{ type: 'string', maxLength: 12 }, { type: 'null' }], default: null },
                count: { type: 'integer', minimum: 1, maximum: 9, default: 3 },
                weird: { type: 'object', properties: { a: { type: 'string' } } },
            },
        });
        expect(f[0]).toMatchObject({ kind: 'string', nullable: true, maxLength: 12 });
        expect(f[1]).toMatchObject({ kind: 'number', integer: true, minimum: 1, maximum: 9 });
        expect(f[2].kind).toBe('unsupported');
    });
});

describe('patternChoices', () => {
    it('splits literals from open prefixes, ignoring bars inside groups', () => {
        expect(patternChoices('^(a|b_c|cf:[a-z0-9_]{1,64})$')).toEqual({ literals: ['a', 'b_c'], prefixes: ['cf:'] });
        expect(patternChoices('^(x|y:(1|2))$')).toEqual({ literals: ['x'], prefixes: ['y:'] });
        expect(patternChoices(undefined)).toEqual({ literals: [], prefixes: [] });
    });
});

describe('option values', () => {
    const fd = kind('finding_details');

    it('resolves stored options over the defaults', () => {
        expect(resolveOptions({ layout: 'flow' }, fd.default_options)).toMatchObject({ layout: 'flow', evidence: 'inline' });
        expect(resolveOptions(null, fd.default_options)).toEqual(fd.default_options);
    });

    it('stores only what differs from the defaults (null when nothing does)', () => {
        expect(setOption(null, fd.default_options, 'layout', 'flow')).toEqual({ layout: 'flow' });
        expect(setOption({ layout: 'flow' }, fd.default_options, 'layout', 'page_each')).toBeNull();
        expect(setOption(null, fd.default_options, 'severities', ['CRITICAL', 'HIGH'])).toEqual({ severities: ['CRITICAL', 'HIGH'] });
        // Arrays compare by value, not identity.
        expect(setOption(null, fd.default_options, 'severities', [...(fd.default_options.severities as string[])])).toBeNull();
        expect(compactOptions({ ...fd.default_options, compact_from: null }, fd.default_options)).toEqual({ compact_from: null });
    });

    it('resets one option, or all of them', () => {
        expect(resetOption({ layout: 'flow', evidence: 'none' }, 'layout')).toEqual({ evidence: 'none' });
        expect(resetOption({ layout: 'flow' }, 'layout')).toBeNull();
        expect(resetOption(null, 'layout')).toBeNull();
    });

    it('lists the changed keys (a stored value equal to its default is not a change)', () => {
        expect(changedKeys({ mode: 'graph' }, kind('attack_narrative').default_options)).toEqual([]);
        expect(changedKeys({ show_title: false, attack_path: true }, fd.default_options).sort()).toEqual(['attack_path', 'show_title']);
    });
});

describe('multi-select helpers', () => {
    const sev = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'];
    it('toggleChoice keeps the options order', () => {
        expect(toggleChoice(['HIGH'], 'CRITICAL', sev)).toEqual(['CRITICAL', 'HIGH']);
        expect(toggleChoice(['CRITICAL', 'HIGH'], 'CRITICAL', sev)).toEqual(['HIGH']);
        expect(toggleChoice(['cf:x', 'HIGH'], 'LOW', sev)).toEqual(['HIGH', 'LOW', 'cf:x']);
    });
    it('toggleOrdered appends or removes in place; moveItem swaps neighbours', () => {
        expect(toggleOrdered(['b', 'a'], 'c')).toEqual(['b', 'a', 'c']);
        expect(toggleOrdered(['b', 'a', 'c'], 'a')).toEqual(['b', 'c']);
        expect(moveItem(['a', 'b', 'c'], 2, -1)).toEqual(['a', 'c', 'b']);
        expect(moveItem(['a', 'b', 'c'], 0, -1)).toEqual(['a', 'b', 'c']);
        expect(moveItem(['a', 'b', 'c'], 2, 1)).toEqual(['a', 'b', 'c']);
    });
});

describe('labels and summary', () => {
    it('pretty-prints known values, custom fields and nulls', () => {
        expect(valueLabel('severities', 'CRITICAL')).toBe('Critical');
        expect(valueLabel('status_groups', 'progress')).toBe('In progress');
        expect(valueLabel('fields', 'mitigations')).toBe('Remediation');
        expect(valueLabel('field_labels', 'steps_to_reproduce')).toBe('Steps to reproduce');
        expect(valueLabel('definitions', 'HIGH')).toBe('High');
        expect(valueLabel('compact_from', null)).toBe('None');
        expect(valueLabel('compact_from', 'LOW')).toBe('Low and below');
        expect(valueLabel('group_by', null)).toBe('No grouping');
        expect(valueLabel('depth', 1)).toBe('Chapters only');
        expect(valueLabel('fields', 'cf:cwe_id', { customFields: { cwe_id: 'CWE' } })).toBe('CWE (custom)');
        expect(valueLabel('fields', 'cf:gone')).toBe('Custom field gone');
        expect(valueLabel('anything', 'some_value')).toBe('Some value');
    });

    it('summarises only what differs, block options before the shared ones', () => {
        const fd = kind('finding_details');
        expect(summariseOptions(fd, null)).toBe('');
        expect(summariseOptions(fd, { show_title: false, severities: ['CRITICAL', 'HIGH'], layout: 'flow' }))
            .toBe('Severities: Critical, High · Layout: One after another · Print the title: off');
        expect(summariseOptions(fd, { compact_from: null })).toBe('Compact from: None');
        expect(summariseOptions(fd, { fields: ['impact', 'description', 'mitigations', 'fix_verification', 'steps_to_reproduce', 'technical_details', 'references'] }))
            .toBe('Fields: reordered');
        expect(summariseOptions(fd, { fields: ['impact', 'cf:cwe'] }, { customFields: { cwe: 'CWE' } })).toBe('Fields: Impact, CWE (custom)');
        expect(summariseOptions(fd, { field_labels: { impact: 'Business impact' } })).toBe('Field headings: 1 set');
        expect(summariseOptions(kind('key_facts'), { facts: [{ figure: 'critical', label: null, value: null }, { figure: 'custom', label: 'Hosts', value: '12' }] }))
            .toBe('Figures: Critical, Hosts');
    });
});

describe('formats and groups', () => {
    it('names the formats that leave a block out', () => {
        expect(missingFormats(kind('finding_details'))).toEqual([]);
        expect(missingFormats(kind('key_facts'))).toEqual(['pdf_classic', 'docx', 'html', 'markdown']);
        expect(missingFormats(kind('contents'))).toEqual(['markdown']);
    });

    it('groups every kind once, unknown kinds under Other', () => {
        const groups = groupBlocks([...registry, { ...kind('text'), kind: 'future_kind', label: 'Future' }]);
        const all = groups.flatMap(g => g.blocks.map(b => b.kind));
        expect(all.sort()).toEqual([...registry.map(b => b.kind), 'future_kind'].sort());
        expect(groups.at(-1)).toMatchObject({ label: 'Other' });
        expect(groups.find(g => g.label === 'Findings')!.blocks.map(b => b.kind)).toEqual(['findings_summary', 'finding_details', 'retest_results']);
        expect(groups.find(g => g.label === 'Attack and detection')!.blocks.map(b => b.kind)).toEqual(['attack_narrative', 'fix_priorities', 'detection_results', 'attack_coverage']);
    });
});

describe('sectionErrorsFrom', () => {
    it('reads a 422 by section index and drops the "Value error," prefix', () => {
        const err = { response: { status: 422, data: { detail: [
            { loc: ['body', 'sections', 0], msg: "Value error, Cover block (cover): unknown option 'bogus'." },
            { loc: ['body', 'sections', 3, 'title'], msg: 'String should have at most 500 characters' },
            { loc: ['body', 'name'], msg: 'Field required' },
        ] } } };
        expect(sectionErrorsFrom(err)).toEqual({
            bySection: { 0: "Cover block (cover): unknown option 'bogus'.", 3: 'String should have at most 500 characters' },
            general: ['Field required'],
        });
        expect(sectionErrorsFrom({ response: { data: { detail: 'Nope' } } })).toEqual({ bySection: {}, general: [] });
        expect(sectionErrorsFrom(null)).toEqual({ bySection: {}, general: [] });
    });
});
