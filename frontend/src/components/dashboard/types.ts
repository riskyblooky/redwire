/**
 * Local shapes for dashboard widget data, shared by the dashboard renderer
 * and the admin widget builder. Candidates to move into
 * `lib/hooks/use-dashboard-widgets.ts`.
 */
import type { DashboardWidgetDef, QueryDefinition, QueryResultRow } from '@/lib/hooks/use-dashboard-widgets';

/** One row of chart data: a built-in /stats row or a custom-query row.
 *  Keys vary by data source, so values are read and narrowed per use. */
export type ChartRow = Record<string, unknown>;

/** The fields of `DashboardWidgetDef.config` the UI reads. */
export type WidgetConfig = {
    query?: QueryDefinition;
    queries?: QueryDefinition[];
    series_labels?: string[];
    variant?: string;
    layout?: string;
    list_type?: string;
    colors?: Record<string, string>;
};

/** Typed view of a widget's free-form config. */
export function widgetConfig(widget: Pick<DashboardWidgetDef, 'config'>): WidgetConfig | undefined {
    return widget.config as WidgetConfig | undefined;
}

/** The labels[] of a multi-column row. Callers check the first row of a
 *  result for labels before reading them off every row. */
export function rowLabels(row: QueryResultRow): string[] {
    return row.labels as string[];
}
