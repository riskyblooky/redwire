/**
 * May an HTML report's own scripts run in the in-app preview?
 *
 * RedWire's HTML report is a small offline app: it needs its one script,
 * which it pins by hash in a Content-Security-Policy <meta> that also shuts
 * off the network, forms and <base> (backend/utils/reports/html_report.py,
 * `_with_csp`). Any other stored HTML (an uploaded file, say) previews with
 * scripts off. Only a policy at least that strict counts, placed before the
 * first <script> so it applies to it: whatever runs under it can't load,
 * send or submit anything. The frame stays sandboxed without
 * allow-same-origin either way, so it never reaches the app.
 */
export function hasLockedDownCsp(html: string): boolean {
    const firstScript = html.search(/<script\b/i);
    const head = firstScript === -1 ? html.slice(0, 4000) : html.slice(0, firstScript);
    const meta = head.match(/<meta\s+http-equiv\s*=\s*["']content-security-policy["']\s+content\s*=\s*"([^"]*)"/i);
    if (!meta) return false;
    const directives = new Map<string, string[]>();
    for (const part of meta[1].split(';')) {
        const [name, ...sources] = part.trim().split(/\s+/);
        if (name) directives.set(name.toLowerCase(), sources);
    }
    const only = (name: string, ok: (s: string) => boolean) => (directives.get(name) ?? []).every(ok);
    const isNone = (s: string) => s === "'none'";
    if (!(directives.get('default-src') ?? []).every(isNone) || !directives.has('default-src')) return false;
    if (!directives.has('form-action') || !only('form-action', isNone)) return false;
    if (!directives.has('base-uri') || !only('base-uri', isNone)) return false;
    if (!only('script-src', (s) => /^'sha256-[A-Za-z0-9+/=]+'$/.test(s) || isNone(s))) return false;
    // Every other directive may only allow inline data, never a host.
    for (const [name, sources] of directives) {
        if (['default-src', 'form-action', 'base-uri', 'script-src'].includes(name)) continue;
        if (!sources.every((s) => isNone(s) || s === 'data:' || (name === 'style-src' && s === "'unsafe-inline'"))) return false;
    }
    return true;
}
