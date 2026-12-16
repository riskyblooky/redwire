'use client';

import { Check, ListOrdered, Rows3 } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import { usePagingMode } from '@/lib/hooks/use-list-paging';
import { useUpdateUiPreferences } from '@/lib/hooks/use-ui-preferences';
import type { PagingMode } from '@/lib/list-paging';

const OPTIONS: { id: PagingMode; label: string; description: string; icon: typeof Rows3 }[] = [
    { id: 'pages', label: 'Pages', icon: ListOrdered, description: 'Numbered pages with previous / next and a rows-per-page choice. The page is kept in the link.' },
    { id: 'infinite', label: 'Infinite scroll', icon: Rows3, description: 'More rows load as you reach the bottom of the list (or with Load more), up to 500 at a time.' },
];

/** Profile → how the long lists (findings, test cases, assets, engagements,
 *  the engagement tabs, ...) page. Saved in ui_preferences.list_paging. */
export function ListPagingCard() {
    const mode = usePagingMode();
    const update = useUpdateUiPreferences();

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
            <CardHeader>
                <CardTitle className="text-white flex items-center gap-2 text-lg">
                    <Rows3 className="h-5 w-5 text-primary" />
                    Lists
                </CardTitle>
                <CardDescription>How long lists such as findings, test cases, assets and engagements show more rows.</CardDescription>
            </CardHeader>
            <CardContent>
                <div role="radiogroup" aria-label="List paging" className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {OPTIONS.map((o) => {
                        const active = mode === o.id;
                        return (
                            <button
                                key={o.id}
                                type="button"
                                role="radio"
                                aria-checked={active}
                                disabled={update.isPending}
                                onClick={() => { if (!active) update.mutate({ list_paging: o.id }); }}
                                className={cn(
                                    'flex flex-col items-start gap-1.5 rounded-lg border p-3 text-left transition-all',
                                    active
                                        ? 'border-primary/50 bg-primary/10'
                                        : 'border-slate-800 hover:border-slate-700 hover:bg-slate-800/40',
                                )}
                            >
                                <span className="flex w-full items-center gap-2 text-sm font-medium text-white">
                                    <o.icon className="h-4 w-4 text-muted-foreground" />
                                    {o.label}
                                    {active && <Check className="ml-auto h-3.5 w-3.5 text-primary" />}
                                </span>
                                <span className="text-[11px] leading-tight text-slate-500">{o.description}</span>
                            </button>
                        );
                    })}
                </div>
            </CardContent>
        </Card>
    );
}
