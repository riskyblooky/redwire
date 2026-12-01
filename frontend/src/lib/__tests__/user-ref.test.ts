import { describe, expect, it } from 'vitest';
import { userRefAvatar, userRefName } from '../user-ref';

describe('userRefName', () => {
    it('prefers the full name, then the username, then the fallback', () => {
        expect(userRefName({ actor_full_name: 'Ada L', actor_username: 'ada' }, 'actor')).toBe('Ada L');
        expect(userRefName({ actor_full_name: null, actor_username: 'ada' }, 'actor')).toBe('ada');
        expect(userRefName({ actor: null }, 'actor')).toBe('Deleted user');
        expect(userRefName(undefined, 'actor', 'System')).toBe('System');
    });
    it('builds the avatar shape from the role', () => {
        expect(userRefAvatar({ created_by: 'u1', created_by_username: 'ada', created_by_profile_photo: 'p.png' }, 'created_by'))
            .toEqual({ id: 'u1', username: 'ada', profile_photo: 'p.png' });
    });
});
