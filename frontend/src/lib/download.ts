/**
 * Save a Blob as a file. The object URL is revoked a moment after the click,
 * not straight away: revoking synchronously can cancel the download before
 * the browser has started reading it.
 */
export function downloadBlob(blob: Blob, filename: string) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

/** Save text (CSV, JSON, a code list) as a file. */
export function downloadText(text: string, filename: string, type = 'text/plain') {
    downloadBlob(new Blob([text], { type }), filename);
}

/** The filename from a Content-Disposition header, or `fallback`. */
export function filenameFromDisposition(header: string | undefined | null, fallback: string): string {
    const m = header?.match(/filename\*=UTF-8''([^;]+)/i);
    if (m) {
        try { return decodeURIComponent(m[1]); } catch { /* fall through */ }
    }
    return header?.match(/filename="?([^";]+)"?/i)?.[1] || fallback;
}
