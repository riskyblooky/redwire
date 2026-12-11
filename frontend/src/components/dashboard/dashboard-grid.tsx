/**
 * DashboardGrid — Dynamically loaded wrapper around react-grid-layout
 *
 * react-grid-layout v1.x CJS exports don't survive Next.js webpack's ESM
 * resolution. This component dynamically creates the grid component on mount
 * using a state-based pattern that bypasses static import analysis.
 */
'use client';

import React, { useCallback, useEffect, useState } from 'react';
import type { Layout, Layouts, ResponsiveProps, WidthProviderProps } from 'react-grid-layout';

/** The width-measuring responsive grid built on mount. */
type GridComponentType = React.ComponentType<ResponsiveProps & WidthProviderProps & { children?: React.ReactNode }>;

interface DashboardGridProps {
    layout: Layout[];
    isEditing: boolean;
    onLayoutChange: (layout: Layout[]) => void;
    children: React.ReactNode;
}

export default function DashboardGrid({ layout, isEditing, onLayoutChange, children }: DashboardGridProps) {
    const [GridComponent, setGridComponent] = useState<GridComponentType | null>(null);

    useEffect(() => {
        // Dynamic import at runtime — completely bypasses webpack's static ESM analysis
        import('react-grid-layout').then((mod) => {
            // v1.x: default export is ReactGridLayout, named exports include Responsive + WidthProvider
            // v2.x: different export structure
            // Try named first, then default.WidthProvider, then module.WidthProvider
            const RGL = mod.default || mod;
            const Responsive = mod.Responsive || RGL.Responsive;
            const WidthProvider = mod.WidthProvider || RGL.WidthProvider;

            if (Responsive && WidthProvider) {
                setGridComponent(() => WidthProvider(Responsive));
            } else if (RGL && typeof RGL === 'function') {
                // Fallback: just use the default export directly
                const WP = mod.WidthProvider || RGL.WidthProvider;
                if (WP) {
                    // Last-resort non-responsive grid; it is handed the same props.
                    setGridComponent(() => WP(RGL) as unknown as GridComponentType);
                }
            }
        });
    }, []);

    // The saved layout is the 6-column (lg) one. Narrower breakpoints are
    // derived from it by react-grid-layout and never saved: handing every
    // breakpoint the same 6-column layout made a 4- or 2-column render
    // squeeze it and report the squeezed copy, which then overwrote lg.
    const [breakpoint, setBreakpoint] = useState('lg');
    const editable = isEditing && breakpoint === 'lg';

    const handleChange = useCallback((_current: Layout[], all: Layouts) => {
        if (!editable || !all?.lg) return;
        onLayoutChange(all.lg);
    }, [editable, onLayoutChange]);

    if (!GridComponent) {
        return (
            <div className="grid grid-cols-6 gap-3 auto-rows-[130px]">
                {children}
            </div>
        );
    }

    const ResponsiveGridLayout = GridComponent;

    return (
        <>
        {isEditing && !editable && (
            <p className="mb-3 rounded-md border border-slate-800 bg-slate-900/50 px-3 py-2 text-xs text-muted-foreground">
                Widen the window to rearrange widgets: the layout is arranged on the full-width grid and reflowed for smaller screens.
            </p>
        )}
        <ResponsiveGridLayout
            className="dashboard-grid"
            layouts={{ lg: layout }}
            // Measured on the grid's container (window minus the sidebar), so lg
            // starts where a desktop window's content area does.
            breakpoints={{ lg: 900, md: 600, sm: 0 }}
            cols={{ lg: 6, md: 4, sm: 2 }}
            rowHeight={130}
            margin={[12, 12]}
            containerPadding={[0, 0]}
            isDraggable={editable}
            isResizable={editable}
            compactType="vertical"
            onLayoutChange={handleChange}
            onBreakpointChange={(bp: string) => setBreakpoint(bp)}
            draggableHandle=".rgl-drag-handle"
            resizeHandles={['se']}
            useCSSTransforms={true}
        >
            {children}
        </ResponsiveGridLayout>
        </>
    );
}
