'use client';

import { useEffect, useMemo, type RefObject } from 'react';
import { writeJsonPref } from '@/lib/prefs';
import { count, expectedRows, height, readRemembered, rememberedKey, type Remembered } from '@/lib/expected-rows';
import { useAuthStore } from '@/stores/auth-store';

/**
 * ``expectedRows`` (lib/expected-rows) for a component, remembering the rendered count under
 * ``key`` (null: don't remember). Pass ``rendered`` (and ``total``) once the
 * list has loaded; leave them undefined while it loads or after a failure.
 *
 * Returns ``rows`` for the skeleton, ``total`` (``known``, else the
 * remembered total, else null) for a pager that should hold its place, and
 * the remembered ``rowHeight`` (null when none).
 */
export function useExpectedRows(key: string | null, { known, skip, cap, fallback, knownIsExact, rendered, total, bodyRef }: {
    known?: number | null;
    skip?: number;
    cap?: number;
    fallback: number;
    knownIsExact?: boolean;
    rendered?: number | null;
    total?: number | null;
    /** The loaded rows' container (a ``<tbody>``), to remember their height. */
    bodyRef?: RefObject<HTMLElement | null>;
}): { rows: number; total: number | null; rowHeight: number | null } {
    const userId = useAuthStore((s) => s.user?.id);
    const prefKey = rememberedKey(userId, key);
    // Read once per key: what the list showed on the last visit.
    const remembered = useMemo(() => readRemembered(prefKey), [prefKey]);

    useEffect(() => {
        const rows = count(rendered);
        if (!prefKey || rows === null) return;
        const next: Remembered = { rows };
        const t = count(total);
        if (t !== null) next.total = t;
        const body = bodyRef?.current;
        const save = () => {
            const h = rows > 0 && body ? height(body.getBoundingClientRect().height / rows) : null;
            if (h !== null) next.rowHeight = h;
            writeJsonPref(prefKey, next);
        };
        save();
        // Rows can grow after their first paint (rendered markdown, images):
        // keep the remembered height current while the list is shown.
        if (!body || rows === 0 || typeof ResizeObserver === 'undefined') return;
        let timer: ReturnType<typeof setTimeout> | null = null;
        const ro = new ResizeObserver(() => {
            if (timer) clearTimeout(timer);
            timer = setTimeout(save, 500);
        });
        ro.observe(body);
        return () => { ro.disconnect(); if (timer) clearTimeout(timer); };
    }, [prefKey, rendered, total, bodyRef]);

    return {
        rows: expectedRows({ known, remembered: remembered?.rows, skip, cap, fallback, knownIsExact }),
        total: count(known) ?? remembered?.total ?? null,
        rowHeight: remembered?.rowHeight ?? null,
    };
}
