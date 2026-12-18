import { useEffect, useRef } from 'react';
import { handleEscKeydown, OPEN_LAYER_SELECTOR, pushEscHandler } from '@/lib/esc-stack';

let listening = false;

function onKeydown(e: KeyboardEvent) {
    handleEscKeydown(e, () => !!document.querySelector(OPEN_LAYER_SELECTOR));
}

/**
 * While `active`, Esc calls `onExit` — e.g. leave a fullscreen view or close
 * an overlay drawn inside it. The innermost active view goes first; dialogs,
 * menus, popovers, selects and text fields above it keep their own Esc
 * (see lib/esc-stack.ts).
 */
export function useEscToExit(active: boolean, onExit: () => void) {
    const ref = useRef(onExit);
    ref.current = onExit;
    useEffect(() => {
        if (!active) return;
        if (!listening) {
            window.addEventListener('keydown', onKeydown);
            listening = true;
        }
        return pushEscHandler(() => ref.current());
    }, [active]);
}
