/** Pure helpers behind components/ui/record-label.tsx (truncation detection,
 *  tooltip text), kept JSX-free so they unit-test in the node environment. */

/** True when ``el`` (or a ``[data-truncate]`` line inside it) is cut off. */
export function isTruncated(el: Element | null | undefined): boolean {
    if (!el) return false;
    const cut = (e: Element) => e.scrollWidth > e.clientWidth + 0.5 || e.scrollHeight > e.clientHeight + 0.5;
    if (el.hasAttribute('data-truncate') && cut(el)) return true;
    return Array.from(el.querySelectorAll('[data-truncate]')).some(cut);
}

/** Whether a hover / focus asking to open the tooltip may: only when the
 *  text is cut off, or always when ``always``. */
export function tooltipMayOpen(requested: boolean, always: boolean | undefined, el: Element | null | undefined): boolean {
    return requested && (!!always || isTruncated(el));
}

/** The tooltip's muted line: "kind · context", empty parts left out. */
export function recordDetail(kind?: string | null, context?: string | null): string {
    return [kind, context].filter(Boolean).join(' · ');
}
