import { describe, expect, it } from 'vitest';
import { hasLockedDownCsp } from '../report-html-trust';

// The policy backend/utils/reports/html_report.py `_with_csp` writes.
const REPORT_POLICY =
    "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; " +
    "script-src 'sha256-AbC123+/=='; base-uri 'none'; form-action 'none'";
const meta = (policy: string) => `<meta http-equiv="Content-Security-Policy" content="${policy}">`;
const doc = (head: string) => `<!DOCTYPE html><html><head><meta charset="utf-8">\n${head}</head><body><script>app()</script></body></html>`;

describe('hasLockedDownCsp', () => {
    it("accepts RedWire's own report policy", () => {
        expect(hasLockedDownCsp(doc(meta(REPORT_POLICY)))).toBe(true);
    });

    it('refuses HTML without a policy (an uploaded file)', () => {
        expect(hasLockedDownCsp('<html><body><script>fetch("https://x.invalid")</script></body></html>')).toBe(false);
    });

    it('refuses a policy that comes after the first script', () => {
        expect(hasLockedDownCsp(`<script>evil()</script>${meta(REPORT_POLICY)}`)).toBe(false);
    });

    it.each([
        ["default-src *; script-src 'sha256-a'; base-uri 'none'; form-action 'none'", 'network open'],
        ["default-src 'none'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'", 'inline scripts'],
        ["default-src 'none'; script-src 'sha256-a'; connect-src https://x.invalid; base-uri 'none'; form-action 'none'", 'a host'],
        ["default-src 'none'; script-src 'sha256-a'; base-uri 'none'", 'forms not shut'],
        ["default-src 'none'; script-src 'sha256-a'; form-action 'none'", 'base not shut'],
        ["default-src 'none'; img-src https:; script-src 'sha256-a'; base-uri 'none'; form-action 'none'", 'remote images'],
    ])('refuses a weaker policy (%s: %s)', (policy) => {
        expect(hasLockedDownCsp(doc(meta(policy)))).toBe(false);
    });
});
