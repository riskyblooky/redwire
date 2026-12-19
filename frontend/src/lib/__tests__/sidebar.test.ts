import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    MAX_PINS, MAX_RECENTS, NAV_SECTIONS, SECTION_TITLES, SIDEBAR_SECTIONS, addRecent, canLinkRecord, clipEngagementName,
    clipLabel, forgetRecent, groupNav, isPinActive, isPinned, movePin, navPageFor, navPin, readRecents, recordHref, recordPin,
    recordRecent, relabelPin, searchHitPin, togglePin, toggleSection, visibleRecents,
    type PinnedItem, type RecentItem,
} from '@/lib/sidebar';

const rec = (key: string, kind: RecentItem['kind'] = 'engagement'): RecentItem =>
    ({ kind, key, label: key, href: recordHref(kind, key), at: 0 });
const pin = (key: string, kind: PinnedItem['kind'] = 'engagement'): PinnedItem =>
    ({ kind, key, label: key, href: kind === 'nav' ? key : recordHref(kind, key, 'e1') });

describe('recents', () => {
    it('moves a revisit to the front without duplicating, capped', () => {
        let list: RecentItem[] = [];
        for (const k of ['a', 'b', 'c']) list = addRecent(list, rec(k));
        list = addRecent(list, rec('a'));
        expect(list.map(r => r.key)).toEqual(['a', 'c', 'b']);
        // Same id, other kind, is another record.
        expect(addRecent(list, rec('a', 'finding'))).toHaveLength(4);
        for (let i = 0; i < 20; i++) list = addRecent(list, rec(`x${i}`));
        expect(list).toHaveLength(MAX_RECENTS);
    });

    it('hides pinned records from the visible recents', () => {
        const list = ['a', 'b', 'c'].map(k => rec(k));
        expect(visibleRecents(list, [pin('b')], 5).map(r => r.key)).toEqual(['a', 'c']);
        expect(visibleRecents(list, [], 2)).toHaveLength(2);
    });
});

describe('pins', () => {
    it('toggles on and off by kind + key', () => {
        let pins = togglePin([], pin('e1'));
        expect(isPinned(pins, { kind: 'engagement', key: 'e1' })).toBe(true);
        expect(isPinned(pins, { kind: 'finding', key: 'e1' })).toBe(false);
        pins = togglePin(pins, pin('e1'));
        expect(pins).toEqual([]);
    });

    it('refuses to grow past the cap (same array back)', () => {
        const full = Array.from({ length: MAX_PINS }, (_, i) => pin(`k${i}`));
        expect(togglePin(full, pin('new'))).toBe(full);
        expect(togglePin(full, pin('k3'))).toHaveLength(MAX_PINS - 1);
    });

    it('relabels only when the label changed', () => {
        const pins = [pin('e1'), pin('/stats', 'nav')];
        expect(relabelPin(pins, { kind: 'engagement', key: 'e1', label: 'e1' })).toBeNull();
        expect(relabelPin(pins, { kind: 'engagement', key: 'zz', label: 'New' })).toBeNull();
        expect(relabelPin(pins, { kind: 'engagement', key: 'e1', label: 'Renamed' })?.[0].label).toBe('Renamed');
    });

    it('clips long and blank labels to what the server accepts', () => {
        expect(clipLabel('x'.repeat(400))).toHaveLength(255);
        expect(clipLabel('   ')).toBe('Untitled');
    });
});

describe('record kinds', () => {
    it('links every kind, engagement-scoped ones through their engagement', () => {
        expect(recordHref('asset', 'a1')).toBe('/assets/a1');
        expect(recordHref('note', 'n1', 'e1')).toBe('/engagements/e1?tab=notes&noteId=n1');
        expect(recordHref('vault_item', 'v1', 'e1')).toBe('/engagements/e1?tab=vault&vaultItemId=v1');
        expect(recordHref('evidence', 'x/y', 'e1')).toBe('/engagements/e1/evidence/x%2Fy');
        expect(recordHref('cleanup', 'c1', 'e1')).toBe('/engagements/e1?tab=cleanup&cleanupId=c1');
        expect(canLinkRecord('cleanup', 'c1', undefined)).toBe(false);
        expect(canLinkRecord('note', 'n1', undefined)).toBe(false);
        expect(canLinkRecord('asset', 'a1', undefined)).toBe(true);
        expect(canLinkRecord('asset', undefined, 'e1')).toBe(false);
    });

    it('builds a pin with an engagement line only where it belongs, clipped', () => {
        expect(recordPin('note', 'n1', 'Recon', { engagementId: 'e1', engagementName: 'Acme' })).toEqual(
            { kind: 'note', key: 'n1', label: 'Recon', href: '/engagements/e1?tab=notes&noteId=n1', engagement_name: 'Acme' });
        expect(recordPin('engagement', 'e1', 'Acme', { engagementName: 'Acme' })).not.toHaveProperty('engagement_name');
        expect(recordPin('asset', 'a1', 'dc01', { engagementName: '  ' })).not.toHaveProperty('engagement_name');
        expect(clipEngagementName('asset', 'x'.repeat(400))).toHaveLength(255);
        expect(clipEngagementName('nav', 'Acme')).toBeUndefined();
    });

    it('relabel refreshes the engagement line too, and only when it changed', () => {
        const pins = [{ ...pin('n1', 'note'), engagement_name: 'Old' }, pin('e1')];
        expect(relabelPin(pins, { kind: 'note', key: 'n1', label: 'n1', engagement_name: 'Old' })).toBeNull();
        expect(relabelPin(pins, { kind: 'note', key: 'n1', label: 'n1' })).toBeNull();  // unknown: left alone
        expect(relabelPin(pins, { kind: 'note', key: 'n1', label: 'n1', engagement_name: 'New' })?.[0].engagement_name).toBe('New');
        // An engagement pin never gets one.
        expect(relabelPin(pins, { kind: 'engagement', key: 'e1', label: 'e1', engagement_name: 'X' })).toBeNull();
    });

    it('marks query-string pins active only on their own record', () => {
        const note = pin('n1', 'note');
        const sp = (q: string) => new URLSearchParams(q);
        expect(isPinActive(note, '/engagements/e1', sp('tab=notes&noteId=n1&x=1'))).toBe(true);
        expect(isPinActive(note, '/engagements/e1', sp('tab=notes&noteId=n2'))).toBe(false);
        expect(isPinActive(note, '/engagements/e1', null)).toBe(false);
        expect(isPinActive(pin('a1', 'asset'), '/assets/a1', null)).toBe(true);
        expect(isPinActive(pin('a1', 'asset'), '/assets/a1/edit', null)).toBe(false);
        expect(isPinActive(pin('/stats', 'nav'), '/stats/x', null)).toBe(true);
    });
});

describe('reordering pins', () => {
    const pins = ['a', 'b', 'c', 'd'].map(k => pin(k));
    const keys = (l: PinnedItem[]) => l.map(p => p.key);

    it('moves up, down and across, clamped', () => {
        expect(keys(movePin(pins, 2, 1))).toEqual(['a', 'c', 'b', 'd']);
        expect(keys(movePin(pins, 0, 1))).toEqual(['b', 'a', 'c', 'd']);
        expect(keys(movePin(pins, 3, 0))).toEqual(['d', 'a', 'b', 'c']);
        expect(keys(movePin(pins, 1, 99))).toEqual(['a', 'c', 'd', 'b']);
    });

    it('returns the same array when nothing moves', () => {
        expect(movePin(pins, 0, 0)).toBe(pins);
        expect(movePin(pins, 0, -1)).toBe(pins);
        expect(movePin(pins, 7, 0)).toBe(pins);
    });
});

describe('sidebar sections', () => {
    it('keeps every title in one list, with stable ids', () => {
        expect(SIDEBAR_SECTIONS.map(s => s.id)).toEqual(['pinned', 'work', 'knowledge', 'operations', 'admin', 'plugins', 'recent']);
        expect(NAV_SECTIONS.map(s => s.id)).toEqual(['work', 'knowledge', 'operations', 'admin']);
        expect(SECTION_TITLES.work).toBe('Ops');
        expect(NAV_SECTIONS.map(s => s.label)).toEqual(['Ops', 'Intel', 'Arsenal', 'Command']);
    });

    it('toggles a section, kept in sidebar order and once each', () => {
        expect(toggleSection([], 'recent')).toEqual(['recent']);
        expect(toggleSection(['recent'], 'pinned')).toEqual(['pinned', 'recent']);
        expect(toggleSection(['pinned', 'recent'], 'pinned')).toEqual(['recent']);
        expect(toggleSection(['bogus', 'work', 'work'], 'admin')).toEqual(['work', 'admin']);
    });
});

describe('groupNav', () => {
    const items = [
        { href: '/dashboard', section: 'work' },
        { href: '/tags', section: 'knowledge' },
        { href: '/stats', section: 'work' },
        { href: '/odd', section: 'nowhere' },
    ];
    const order = [{ id: 'work', label: 'Ops' }, { id: 'knowledge', label: 'Intel' }, { id: 'ops', label: 'Arsenal' }];

    it('groups in section order, drops empty sections, puts unknown under More', () => {
        const g = groupNav(items, order);
        expect(g.map(s => s.label)).toEqual(['Ops', 'Intel', 'More']);
        expect(g[0].items.map(i => i.href)).toEqual(['/dashboard', '/stats']);
    });

    it('leaves out pinned pages', () => {
        const g = groupNav(items, order, new Set(['/tags']));
        expect(g.map(s => s.label)).toEqual(['Ops', 'More']);
    });
});

describe('recents store', () => {
    let store: Record<string, string>;
    beforeEach(() => {
        store = {};
        vi.stubGlobal('localStorage', {
            getItem: (k: string) => (k in store ? store[k] : null),
            setItem: (k: string, v: string) => { store[k] = v; },
            removeItem: (k: string) => { delete store[k]; },
        });
        vi.stubGlobal('window', { dispatchEvent: vi.fn() });
        vi.stubGlobal('CustomEvent', class { constructor(public type: string) {} });
    });
    afterEach(() => vi.unstubAllGlobals());

    it('records per user and reads back newest first', () => {
        recordRecent('u1', 'engagement', 'e1', 'Acme');
        recordRecent('u1', 'finding', 'f1', 'SQLi');
        recordRecent('u2', 'engagement', 'e9', 'Other');
        expect(readRecents('u1').map(r => r.key)).toEqual(['f1', 'e1']);
        expect(readRecents('u1')[0].href).toBe('/findings/f1');
        expect(readRecents('u2').map(r => r.key)).toEqual(['e9']);
        expect(readRecents(undefined)).toEqual([]);
        forgetRecent('u1', 'finding', 'f1');
        expect(readRecents('u1').map(r => r.key)).toEqual(['e1']);
    });

    it('drops malformed or off-site entries', () => {
        store['redwire_recent_items_u1'] = JSON.stringify([
            rec('ok'), { kind: 'vault', key: 'v', label: 'v', href: '/v', at: 0 },
            { ...rec('badeng'), engagement_name: 5 },
            { ...rec('evil'), href: '//evil.example' }, { ...rec('js'), href: 'javascript:x' }, 'junk',
        ]);
        expect(readRecents('u1').map(r => r.key)).toEqual(['ok']);
        store['redwire_recent_items_u1'] = '{not json';
        expect(readRecents('u1')).toEqual([]);
    });

    it('never throws when storage is blocked', () => {
        vi.stubGlobal('localStorage', {
            getItem: () => { throw new Error('blocked'); },
            setItem: () => { throw new Error('blocked'); },
            removeItem: () => { throw new Error('blocked'); },
        });
        expect(() => recordRecent('u1', 'engagement', 'e1', 'x')).not.toThrow();
        expect(readRecents('u1')).toEqual([]);
    });

    it('records engagement-scoped kinds with their engagement, skips them without', () => {
        recordRecent('u1', 'note', 'n1', 'Recon', { engagementId: 'e1', engagementName: 'Acme' });
        recordRecent('u1', 'vault_item', 'v1', 'Creds');  // no engagement: no link, not recorded
        const [r] = readRecents('u1');
        expect(r).toMatchObject({ kind: 'note', href: '/engagements/e1?tab=notes&noteId=n1', engagement_name: 'Acme' });
        expect(readRecents('u1')).toHaveLength(1);
    });

    it('encodes ids in hrefs', () => {
        expect(recordHref('testcase', 'a/b')).toBe('/testcases/a%2Fb');
    });
});

describe('cleanup pins', () => {
    it('link through the engagement and carry its name', () => {
        expect(recordPin('cleanup', 'c1', 'Implant on dc01', { engagementId: 'e1', engagementName: 'Acme' })).toEqual({
            kind: 'cleanup', key: 'c1', label: 'Implant on dc01',
            href: '/engagements/e1?tab=cleanup&cleanupId=c1', engagement_name: 'Acme',
        });
    });

    it('are active on their engagement page with the artifact open', () => {
        const p = recordPin('cleanup', 'c1', 'x', { engagementId: 'e1' });
        expect(isPinActive(p, '/engagements/e1', new URLSearchParams('tab=cleanup&cleanupId=c1&c_page=2'))).toBe(true);
        expect(isPinActive(p, '/engagements/e1', new URLSearchParams('tab=cleanup'))).toBe(false);
    });
});

describe('nav page for a path', () => {
    const pages = [{ href: '/admin', title: 'Admin' }, { href: '/engagements', title: 'Engagements' }, { href: '/admin/x', title: 'X' }];
    it('matches the page or a sub-page, longest first', () => {
        expect(navPageFor('/admin', pages)?.title).toBe('Admin');
        expect(navPageFor('/admin/x/y', pages)?.title).toBe('X');
        expect(navPageFor('/engagements/new', pages)?.title).toBe('Engagements');
        expect(navPageFor('/administrator', pages)).toBeNull();
        expect(navPageFor(null, pages)).toBeNull();
    });
    it('builds a nav pin keyed by its path', () => {
        expect(navPin('/calendar', 'Calendar')).toEqual({ kind: 'nav', key: '/calendar', label: 'Calendar', href: '/calendar' });
    });
});

describe('search hit pins', () => {
    const hit = (category: string, url: string, engagement_name?: string) => ({ category, id: 'r1', title: 'Thing', url, engagement_name });
    it('pins record kinds, reading a scoped kind\'s engagement off its link', () => {
        expect(searchHitPin(hit('findings', '/findings/r1?engagementId=e1', 'Acme'))).toEqual(
            { kind: 'finding', key: 'r1', label: 'Thing', href: '/findings/r1', engagement_name: 'Acme' });
        expect(searchHitPin(hit('cleanup', '/engagements/e1?tab=cleanup', 'Acme'))?.href).toBe('/engagements/e1?tab=cleanup&cleanupId=r1');
        expect(searchHitPin(hit('vault', '/engagements/e1?tab=vault'))?.href).toBe('/engagements/e1?tab=vault&vaultItemId=r1');
        expect(searchHitPin(hit('evidence', '/engagements/e%2F1/evidence/r1'))?.href).toBe('/engagements/e%2F1/evidence/r1');
        expect(searchHitPin(hit('engagements', '/engagements/r1', 'Acme'))).toEqual(
            { kind: 'engagement', key: 'r1', label: 'Thing', href: '/engagements/r1' });
    });
    it('returns null for kinds that are not records, or a scoped hit without its engagement', () => {
        expect(searchHitPin(hit('intel', '/intelligence?q=x'))).toBeNull();
        expect(searchHitPin(hit('comments', '/findings/f1#c1'))).toBeNull();
        expect(searchHitPin(hit('notes', '/notes/r1'))).toBeNull();
    });
});
