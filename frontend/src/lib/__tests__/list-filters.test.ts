import { describe, expect, it } from 'vitest';
import {
    clearedFilters, filtersToApiParams, hasActiveFilters, listFilterHref, parseListFilters, pruneFilters,
    sameQuery, savedViewQuery, serializeListFilters,
} from '@/lib/list-filters';

const UUID = '3f2b8c1e-1d2a-4c5b-9e8f-0a1b2c3d4e5f';
const UUID2 = '7a6b5c4d-3e2f-4a1b-8c9d-0e1f2a3b4c5d';

describe('parseListFilters', () => {
    it('gives empty filters for an empty query', () => {
        expect(parseListFilters('findings', '')).toEqual({
            severity: [], status: [], category: [], tag: [], created_after: '', created_before: '', created_by_id: [],
            import_id: '', engagement_id: [], client_id: [], include_descendants: 'true',
        });
        expect(parseListFilters('testcases', '')).toEqual({
            result: [], detection: [], category: [], tag: [], created_after: '', created_before: '',
            engagement_id: [], client_id: [], include_descendants: 'true',
        });
        expect(parseListFilters('engagements', '')).toEqual({
            status: [], type: [], tag: [], from: '', to: '', created_after: '', created_before: '',
            client_id: [], include_descendants: 'true', include_proposed: 'false',
        });
        expect(parseListFilters('assets', '')).toEqual({
            asset_type: [], is_pwned: '', import_id: '', engagement_id: [], client_id: [], include_descendants: 'true',
        });
    });

    it('reads repeated keys and drops unknown enum values', () => {
        const f = parseListFilters('findings', 'severity=CRITICAL&severity=bogus&severity=HIGH&severity=CRITICAL');
        expect(f.severity).toEqual(['CRITICAL', 'HIGH']);
        expect(parseListFilters('testcases', 'result=passed&result=maybe&result=not_run').result).toEqual(['passed', 'not_run']);
    });

    it('drops malformed ids and over-long values', () => {
        const f = parseListFilters('findings', `tag=${UUID}&tag=../etc&tag=a%20b&engagement_id=${UUID2}&category=${'x'.repeat(256)}&category=Web`);
        expect(f.tag).toEqual([UUID]);
        expect(f.engagement_id).toEqual([UUID2]);
        expect(f.category).toEqual(['Web']);
    });

    it('falls back to the default on a bad enum', () => {
        expect(parseListFilters('assets', 'is_pwned=yes').is_pwned).toBe('');
        expect(parseListFilters('assets', 'is_pwned=true').is_pwned).toBe('true');
        expect(parseListFilters('findings', 'include_descendants=nope').include_descendants).toBe('true');
        expect(parseListFilters('findings', 'include_descendants=false').include_descendants).toBe('false');
    });

    it('ignores keys of other lists and the page keys', () => {
        const f = parseListFilters('assets', 'severity=HIGH&q=x&page=3&asset_type=Host');
        expect(f).toEqual({ asset_type: ['Host'], is_pwned: '', import_id: '', engagement_id: [], client_id: [], include_descendants: 'true' });
    });
});

describe('serializeListFilters / listFilterHref', () => {
    it('leaves defaults out and repeats multi-value keys', () => {
        expect(serializeListFilters('findings', { severity: ['CRITICAL', 'HIGH'], include_descendants: 'true' }))
            .toBe('severity=CRITICAL&severity=HIGH');
        expect(listFilterHref('findings', {})).toBe('/findings');
        expect(listFilterHref('findings', { severity: ['CRITICAL'], engagement_id: [UUID] }))
            .toBe(`/findings?severity=CRITICAL&engagement_id=${UUID}`);
        expect(listFilterHref('assets', { client_id: [UUID], include_descendants: 'false', is_pwned: 'true' }))
            .toBe(`/assets?is_pwned=true&client_id=${UUID}&include_descendants=false`);
    });

    it('round-trips through the parser', () => {
        const state = { ...parseListFilters('testcases', ''), result: ['failed'], detection: ['NOT_DETECTED'], client_id: [UUID] };
        expect(parseListFilters('testcases', serializeListFilters('testcases', state))).toEqual(state);
    });
});

describe('hasActiveFilters / clearedFilters', () => {
    it('is false for defaults and true for any filter', () => {
        expect(hasActiveFilters('findings', parseListFilters('findings', ''))).toBe(false);
        expect(hasActiveFilters('findings', parseListFilters('findings', 'status=OPEN'))).toBe(true);
        expect(hasActiveFilters('assets', parseListFilters('assets', 'is_pwned=false'))).toBe(true);
    });

    it('clears every filter key back to its default', () => {
        const cleared = clearedFilters('findings');
        expect(serializeListFilters('findings', cleared)).toBe('');
        expect(Object.keys(cleared).sort()).toEqual(
            ['category', 'client_id', 'created_after', 'created_before', 'created_by_id', 'engagement_id', 'import_id', 'include_descendants', 'severity', 'status', 'tag']);
    });
});

describe('pruneFilters', () => {
    it('drops values the reference lists no longer know', () => {
        const f = parseListFilters('findings', `tag=${UUID}&tag=${UUID2}&engagement_id=${UUID}&status=GONE&status=OPEN`);
        const pruned = pruneFilters(f, { tag: [UUID2], engagement_id: new Set<string>(), status: ['OPEN', 'CLOSED'] });
        expect(pruned.tag).toEqual([UUID2]);
        expect(pruned.engagement_id).toEqual([]);
        expect(pruned.status).toEqual(['OPEN']);
    });

    it('leaves a key alone while its list is still loading', () => {
        const f = parseListFilters('findings', `tag=${UUID}`);
        expect(pruneFilters(f, { tag: undefined }).tag).toEqual([UUID]);
    });
});

describe('created range', () => {
    it('keeps only calendar days and sends them as strings', () => {
        const f = parseListFilters('findings', 'created_after=2026-11-13&created_before=yesterday');
        expect(f.created_after).toBe('2026-11-13');
        expect(f.created_before).toBe('');
        expect(filtersToApiParams(f)).toEqual({ created_after: '2026-11-13' });
        expect(listFilterHref('findings', { severity: ['HIGH'], created_after: '2026-11-13', created_before: '2026-12-13' }))
            .toBe('/findings?severity=HIGH&created_after=2026-11-13&created_before=2026-12-13');
    });
});

describe('test case created range', () => {
    it('reads, links and sends the day range like findings', () => {
        const f = parseListFilters('testcases', 'created_after=2026-11-13&created_before=2026-12-13&created_before=bad');
        expect([f.created_after, f.created_before]).toEqual(['2026-11-13', '2026-12-13']);
        expect(parseListFilters('testcases', 'created_before=13/12/2026').created_before).toBe('');
        expect(filtersToApiParams(f)).toEqual({ created_after: '2026-11-13', created_before: '2026-12-13' });
        expect(listFilterHref('testcases', { category: ['Web'], result: ['passed', 'failed', 'no_result'], created_after: '2026-11-13', created_before: '2026-12-13' }))
            .toBe('/testcases?result=passed&result=failed&result=no_result&category=Web&created_after=2026-11-13&created_before=2026-12-13');
        expect(hasActiveFilters('testcases', parseListFilters('testcases', 'created_before=2026-12-13'))).toBe(true);
    });
});

describe('findings created_by_id', () => {
    it('keeps well-formed user ids, repeats, and sends them as a list', () => {
        const f = parseListFilters('findings', `created_by_id=${UUID}&created_by_id=../x&created_by_id=${UUID2}`);
        expect(f.created_by_id).toEqual([UUID, UUID2]);
        expect(filtersToApiParams(f)).toEqual({ created_by_id: [UUID, UUID2] });
        expect(listFilterHref('findings', { created_by_id: [UUID], created_after: '2026-11-13', created_before: '2026-12-13' }))
            .toBe(`/findings?created_after=2026-11-13&created_before=2026-12-13&created_by_id=${UUID}`);
    });
});

describe('import_id (what one scanner import created)', () => {
    it('keeps a well-formed id on findings and assets and sends it', () => {
        const f = parseListFilters('findings', `import_id=${UUID}`);
        expect(f.import_id).toBe(UUID);
        expect(filtersToApiParams(f)).toEqual({ import_id: UUID });
        expect(hasActiveFilters('findings', f)).toBe(true);
        expect(parseListFilters('assets', 'import_id=../x').import_id).toBe('');
        expect(listFilterHref('assets', { import_id: UUID, engagement_id: [UUID2] }))
            .toBe(`/assets?import_id=${UUID}&engagement_id=${UUID2}`);
    });
});

describe('engagements', () => {
    it('reads status / type / client / created / proposed, dropping bad values', () => {
        const f = parseListFilters('engagements',
            `status=IN_PROGRESS&status=bogus&status=PROPOSED&type=Red%20Team&type=${'x'.repeat(101)}&client_id=${UUID}`
            + '&include_descendants=false&created_after=2026-11-13&created_before=nope&from=2026-01-01&include_proposed=true');
        expect(f.status).toEqual(['IN_PROGRESS', 'PROPOSED']);
        expect(f.type).toEqual(['Red Team']);
        expect(f.client_id).toEqual([UUID]);
        expect(f.include_descendants).toBe('false');
        expect([f.created_after, f.created_before, f.from]).toEqual(['2026-11-13', '', '2026-01-01']);
        expect(f.include_proposed).toBe('true');
        // An old link's single "all" status reads as no filter.
        expect(parseListFilters('engagements', 'status=all&type=all').status).toEqual([]);
    });

    it('links the Stats engagement charts', () => {
        expect(listFilterHref('engagements', { status: ['IN_PROGRESS'], client_id: [UUID], created_after: '2026-11-13', created_before: '2026-12-13' }))
            .toBe(`/engagements?status=IN_PROGRESS&created_after=2026-11-13&created_before=2026-12-13&client_id=${UUID}`);
        expect(listFilterHref('engagements', { type: ['Red Team'], include_proposed: 'true' }))
            .toBe('/engagements?type=Red+Team&include_proposed=true');
        expect(listFilterHref('engagements', { client_id: [UUID], include_descendants: 'false', include_proposed: 'false' }))
            .toBe(`/engagements?client_id=${UUID}&include_descendants=false`);
    });

    it('counts filters and clears them all', () => {
        expect(hasActiveFilters('engagements', parseListFilters('engagements', ''))).toBe(false);
        expect(hasActiveFilters('engagements', parseListFilters('engagements', 'type=Pentest'))).toBe(true);
        expect(serializeListFilters('engagements', clearedFilters('engagements'))).toBe('');
    });
});

describe('filtersToApiParams', () => {
    it('sends only set filters, booleans as booleans, include_descendants only with a client', () => {
        expect(filtersToApiParams(parseListFilters('assets', 'is_pwned=true&include_descendants=false')))
            .toEqual({ is_pwned: true });
        expect(filtersToApiParams(parseListFilters('findings', `client_id=${UUID}&include_descendants=false&severity=LOW`)))
            .toEqual({ client_id: [UUID], include_descendants: false, severity: ['LOW'] });
        expect(filtersToApiParams(parseListFilters('findings', `client_id=${UUID}`))).toEqual({ client_id: [UUID] });
    });
});

describe('saved view queries', () => {
    it('drops the page number and a leading ?', () => {
        expect(savedViewQuery('?severity=HIGH&page=4&q=sql')).toBe('severity=HIGH&q=sql');
    });

    it('compares queries regardless of key order and page', () => {
        expect(sameQuery('severity=HIGH&status=OPEN', 'status=OPEN&severity=HIGH&page=2')).toBe(true);
        expect(sameQuery('severity=HIGH', 'severity=LOW')).toBe(false);
    });
    it('saves state the URL left out because it equals this browser\'s default', () => {
        // Sort = the remembered default, so the URL has no sort key.
        expect(savedViewQuery('severity=HIGH', { sort: 'created_at', dir: 'desc' }))
            .toBe('severity=HIGH&sort=created_at&dir=desc');
        expect(savedViewQuery('include_proposed=false', { include_proposed: 'true' })).toBe('include_proposed=false');
        expect(savedViewQuery('sort=title', { sort: 'created_at', dir: 'asc' })).toBe('sort=title&dir=asc');
        expect(savedViewQuery('q=x', { include_proposed: undefined })).toBe('q=x');
    });
});
