/**
 * The password rules the backend enforces on a new password
 * (`schemas/user.py`: `UserCreate.password` min_length=8 and
 * `_validate_password_bcrypt_safe`, the 72-byte bcrypt cap). There is no
 * admin-configurable policy; if one is added, extend this list from it.
 *
 * Lengths follow the server: Pydantic's min_length counts code points (not
 * UTF-16 units), and the cap is on UTF-8 bytes.
 */

export const PASSWORD_MIN_CHARS = 8;
export const PASSWORD_MAX_BYTES = 72;

export interface PasswordRuleResult {
    id: 'min' | 'max' | 'match';
    label: string;
    met: boolean;
}

export function passwordChars(pw: string): number {
    return Array.from(pw).length;
}

export function passwordBytes(pw: string): number {
    return new TextEncoder().encode(pw).length;
}

/** Each rule and whether `password` (and `confirm`, when given) meets it. */
export function checkPasswordRules(password: string, confirm?: string): PasswordRuleResult[] {
    const rules: PasswordRuleResult[] = [
        {
            id: 'min',
            label: `At least ${PASSWORD_MIN_CHARS} characters`,
            met: passwordChars(password) >= PASSWORD_MIN_CHARS,
        },
        {
            id: 'max',
            label: `No more than ${PASSWORD_MAX_BYTES} bytes (accented letters and emoji count as 2 to 4)`,
            met: password.length > 0 && passwordBytes(password) <= PASSWORD_MAX_BYTES,
        },
    ];
    if (confirm !== undefined) {
        rules.push({
            id: 'match',
            label: 'Both passwords match',
            met: confirm.length > 0 && confirm === password,
        });
    }
    return rules;
}

export function passwordRulesMet(password: string, confirm?: string): boolean {
    return checkPasswordRules(password, confirm).every((r) => r.met);
}
