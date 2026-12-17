'use client';

import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react';
import { cn } from '@/lib/utils';

// Layout effects only run in the browser; on the server use the no-op path.
const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

const DURATION = 200;

/**
 * Wraps a list whose skeleton is swapped for the loaded content. The skeleton
 * is already sized to the expected rows (useExpectedRows); when the real
 * content still ends up taller or shorter, this slides the height from the
 * skeleton's to the content's (~200ms ease-out) and fades the content in,
 * instead of a jump.
 *
 * Only the loading → loaded swap animates: not a first paint from cache (it
 * never was loading), and not later resizes (typing, expanding rows, live
 * updates). Nothing animates under prefers-reduced-motion. The height and
 * overflow are set only while the animation runs (Web Animations, no fill),
 * so popovers and sticky headers inside aren't clipped afterwards.
 */
export function LoadSwap({ loading, children, className }: {
    loading: boolean;
    children: ReactNode;
    className?: string;
}) {
    const ref = useRef<HTMLDivElement>(null);
    // The skeleton's height, kept current while loading (counts can land late).
    const skeletonHeight = useRef<number | null>(null);
    const wasLoading = useRef(loading);

    useIsoLayoutEffect(() => {
        const el = ref.current;
        if (!el) return;
        if (loading) {
            skeletonHeight.current = el.getBoundingClientRect().height;
            if (typeof ResizeObserver === 'undefined') return;
            const ro = new ResizeObserver(() => { skeletonHeight.current = el.getBoundingClientRect().height; });
            ro.observe(el);
            return () => ro.disconnect();
        }
    }, [loading]);

    useIsoLayoutEffect(() => {
        const el = ref.current;
        const from = skeletonHeight.current;
        const swapped = wasLoading.current && !loading;
        wasLoading.current = loading;
        if (!swapped || !el || from === null || typeof el.animate !== 'function') return;
        skeletonHeight.current = null;
        if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
        const to = el.getBoundingClientRect().height;
        el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 150, easing: 'ease-out' });
        if (Math.abs(to - from) < 1) return;
        const overflow = el.style.overflow;
        el.style.overflow = 'hidden';
        const anim = el.animate([{ height: `${from}px` }, { height: `${to}px` }], { duration: DURATION, easing: 'ease-out' });
        const done = () => { el.style.overflow = overflow; };
        anim.onfinish = done;
        anim.oncancel = done;
    }, [loading]);

    return <div ref={ref} data-load-swap="" className={cn(className)}>{children}</div>;
}
