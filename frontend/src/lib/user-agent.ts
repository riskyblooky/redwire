/**
 * A short "Browser on OS" label for a User-Agent string (sign-in history).
 * Deliberately small: the common browsers and platforms, then the raw
 * product token (curl/8.1, python-requests/2.31) for scripts and tools.
 */
export function describeUserAgent(ua: string | null | undefined): string {
    if (!ua) return 'Unknown client';
    const browser =
        /Edg(?:e|A|iOS)?\//.test(ua) ? 'Edge'
            : /OPR\/|Opera/.test(ua) ? 'Opera'
                : /Firefox\/|FxiOS\//.test(ua) ? 'Firefox'
                    : /Chrome\/|CriOS\//.test(ua) ? 'Chrome'
                        : /Safari\//.test(ua) && /Version\//.test(ua) ? 'Safari'
                            : null;
    const os =
        /iPhone|iPad|iPod/.test(ua) ? 'iOS'
            : /Android/.test(ua) ? 'Android'
                : /Windows/.test(ua) ? 'Windows'
                    : /Mac OS X|Macintosh/.test(ua) ? 'macOS'
                        : /CrOS/.test(ua) ? 'ChromeOS'
                            : /Linux/.test(ua) ? 'Linux'
                                : null;
    if (browser) return os ? `${browser} on ${os}` : browser;
    const product = ua.trim().split(/\s+/)[0];
    return product.length > 40 ? `${product.slice(0, 40)}…` : product;
}
