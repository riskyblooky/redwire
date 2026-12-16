import { describe, expect, it } from 'vitest';
import { checkPasswordRules, passwordBytes, passwordChars, passwordRulesMet } from '@/lib/password-rules';

const met = (pw: string, confirm?: string) =>
    Object.fromEntries(checkPasswordRules(pw, confirm).map((r) => [r.id, r.met]));

describe('lib/password-rules', () => {
    it('needs at least 8 characters', () => {
        expect(met('').min).toBe(false);
        expect(met('abcdefg').min).toBe(false);
        expect(met('abcdefgh').min).toBe(true);
    });

    it('counts code points like the server, not UTF-16 units', () => {
        // 4 emoji = 8 UTF-16 units but 4 code points: too short for Pydantic.
        const emoji = '\u{1F600}'.repeat(4);
        expect(emoji.length).toBe(8);
        expect(passwordChars(emoji)).toBe(4);
        expect(met(emoji).min).toBe(false);
    });

    it('caps the UTF-8 byte length at 72 (bcrypt)', () => {
        expect(met('a'.repeat(72)).max).toBe(true);
        expect(met('a'.repeat(73)).max).toBe(false);
        // 36 two-byte letters = 72 bytes fine; 37 = 74 bytes too long.
        expect(passwordBytes('é'.repeat(37))).toBe(74);
        expect(met('é'.repeat(36)).max).toBe(true);
        expect(met('é'.repeat(37)).max).toBe(false);
        expect(met('\u{1F600}'.repeat(19)).max).toBe(false); // 76 bytes
    });

    it('the empty password meets nothing', () => {
        expect(met('')).toEqual({ min: false, max: false });
    });

    it('adds the match rule only when a confirmation is given', () => {
        expect(checkPasswordRules('abcdefgh').map((r) => r.id)).toEqual(['min', 'max']);
        expect(met('abcdefgh', '').match).toBe(false);
        expect(met('abcdefgh', 'abcdefgH').match).toBe(false);
        expect(met('abcdefgh', 'abcdefgh').match).toBe(true);
    });

    it('passwordRulesMet needs every rule', () => {
        expect(passwordRulesMet('abcdefgh', 'abcdefgh')).toBe(true);
        expect(passwordRulesMet('abcdefgh', 'abcdefgx')).toBe(false);
        expect(passwordRulesMet('short', 'short')).toBe(false);
        expect(passwordRulesMet('a'.repeat(80), 'a'.repeat(80))).toBe(false);
    });
});
