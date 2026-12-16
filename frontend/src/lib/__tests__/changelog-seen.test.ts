import { describe, expect, it } from 'vitest';
import { compareVersions, countNewSince, hasUnseenRelease, latestVersion } from '@/lib/changelog-seen';

const ENTRIES = [{ version: '2.3.0' }, { version: '2.2.0' }, { version: '2.1.1' }, { version: '2.1.0' }];

describe('compareVersions', () => {
    it('orders numerically, not lexically', () => {
        expect(compareVersions('2.10.0', '2.9.0')).toBeGreaterThan(0);
        expect(compareVersions('1.9.8', '2.0.0')).toBeLessThan(0);
        expect(compareVersions('2.3', '2.3.0')).toBe(0);
    });
});

describe('latestVersion', () => {
    it('takes the newest of the running version and the entries', () => {
        expect(latestVersion('2.3.0', ENTRIES)).toBe('2.3.0');
        expect(latestVersion('2.2.0', ENTRIES)).toBe('2.3.0');
        expect(latestVersion('2.4.0', ENTRIES)).toBe('2.4.0');
        expect(latestVersion(undefined, [])).toBeNull();
    });
});

describe('hasUnseenRelease', () => {
    it('is unseen until the newest release has been opened', () => {
        expect(hasUnseenRelease('2.3.0', null)).toBe(true);
        expect(hasUnseenRelease('2.3.0', '2.2.0')).toBe(true);
        expect(hasUnseenRelease('2.3.0', '2.3.0')).toBe(false);
        // Seen a newer one (downgrade): nothing new.
        expect(hasUnseenRelease('2.3.0', '2.4.0')).toBe(false);
        expect(hasUnseenRelease(null, null)).toBe(false);
    });
});

describe('countNewSince', () => {
    it('counts the leading entries newer than the last visit', () => {
        expect(countNewSince(ENTRIES, '2.1.1')).toBe(2);
        expect(countNewSince(ENTRIES, '2.3.0')).toBe(0);
        expect(countNewSince(ENTRIES, '1.0.0')).toBe(4);
    });
    it('has no divider on a first visit', () => {
        expect(countNewSince(ENTRIES, null)).toBe(0);
    });
});
