import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    MAX_PINS, MAX_RECENTS, addRecent, clipLabel, forgetRecent, groupNav, isPinned, readRecents,
    recordHref, recordRecent, relabelPin, togglePin, visibleRecents,
    type PinnedItem, type RecentItem,
} from '@/lib/sidebar';

const rec = (key: string, kind: RecentItem['kind'] = 'engagement'): RecentItem =>
    ({ kind, key, label: key, href: recordHref(kind, key), at: 0 });
const pin = (key: string, kind: PinnedItem['kind'] = 'engagement'): PinnedItem =>
    ({ kind, key, label: key, href: kind === 'nav' ? key : recordHref(kind, key) });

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

describe('groupNav', () => {
    const items = [
        { href: '/dashboard', section: 'work' },
        { href: '/tags', section: 'knowledge' },
        { href: '/stats', section: 'work' },
        { href: '/odd', section: 'nowhere' },
    ];
    const order = [{ id: 'work', label: 'Work' }, { id: 'knowledge', label: 'Knowledge' }, { id: 'ops', label: 'Ops' }];

    it('groups in section order, drops empty sections, puts unknown under More', () => {
        const g = groupNav(items, order);
        expect(g.map(s => s.label)).toEqual(['Work', 'Knowledge', 'More']);
        expect(g[0].items.map(i => i.href)).toEqual(['/dashboard', '/stats']);
    });

    it('leaves out pinned pages', () => {
        const g = groupNav(items, order, new Set(['/tags']));
        expect(g.map(s => s.label)).toEqual(['Work', 'More']);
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

    it('encodes ids in hrefs', () => {
        expect(recordHref('testcase', 'a/b')).toBe('/testcases/a%2Fb');
    });
});
