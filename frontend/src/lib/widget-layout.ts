/**
 * Shared react-grid-layout conversion for widget grids. Used by both the
 * per-user dashboard and the shared stats pages so their layout math can't
 * drift apart.
 */
import type { Layout } from 'react-grid-layout';
import type { DashboardWidgetDef, LayoutItem } from '@/lib/hooks/use-dashboard-widgets';

/** Widget size → default grid span (6-col grid). */
export const SIZE_SPANS: Record<string, { col: number; row: number }> = {
    small: { col: 1, row: 1 },
    medium: { col: 2, row: 1 },
    large: { col: 2, row: 2 },
    wide: { col: 3, row: 1 },
    full: { col: 6, row: 1 },
};

export function layoutToRGL(items: LayoutItem[], widgets: DashboardWidgetDef[]): Layout[] {
    const widgetMap = new Map(widgets.map(w => [w.id, w]));
    return items.map((item, idx) => {
        const widget = widgetMap.get(item.widget_id);
        const defaults = SIZE_SPANS[widget?.size || 'medium'] || SIZE_SPANS.medium;
        return {
            i: item.widget_id,
            x: item.x ?? (idx % 6),
            y: item.y ?? Math.floor(idx / 3),
            w: item.w || defaults.col,
            h: item.h || defaults.row,
            minW: 1,
            maxW: 6,
            minH: 1,
            maxH: 4,
        };
    });
}

export function rglToLayout(rglLayout: readonly Layout[]): LayoutItem[] {
    return rglLayout.map(l => ({
        widget_id: l.i,
        x: l.x,
        y: l.y,
        w: l.w,
        h: l.h,
    }));
}

/** Widget category → tinted badge classes: the widget picker and the admin
 *  widget list share it. */
export const WIDGET_CATEGORY_COLORS: Record<string, string> = {
    overview: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
    findings: 'bg-red-500/10 text-red-400 border-red-500/20',
    engagements: 'bg-purple-500/10 text-purple-400 border-purple-500/20',
    operators: 'bg-green-500/10 text-green-400 border-green-500/20',
    clients: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
    custom: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
};
