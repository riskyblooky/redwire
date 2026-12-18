'use client';

import { useEffect, useMemo, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useEngagementContext } from '@/stores/engagement-store';
import { useEngagement, useEngagements } from '@/lib/hooks/use-engagements';
import {
    Popover,
    PopoverContent,
    PopoverTrigger,
} from '@/components/ui/popover';
import {
    Command,
    CommandEmpty,
    CommandGroup,
    CommandInput,
    CommandItem,
    CommandList,
    CommandSeparator,
} from '@/components/ui/command';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { RecordTooltipBody, TruncatedText, recordDetail } from '@/components/ui/record-label';
import { Briefcase, Check, ChevronsUpDown, Globe } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ENGAGEMENT_ACTIVE } from '@/lib/engagement-status';
import { track } from '@/lib/usage-features';

export default function EngagementSelector() {
    const pathname = usePathname();
    const router = useRouter();
    const searchParams = useSearchParams();
    const { selectedEngagementId, setSelectedEngagement, clearSelectedEngagement } = useEngagementContext();
    const { data: engagements, isLoading } = useEngagements();
    const hasSelection = !!selectedEngagementId && selectedEngagementId !== 'global';
    const { error: selectedError } = useEngagement(hasSelection ? selectedEngagementId : '');
    const [open, setOpen] = useState(false);

    // The scope applies on the dashboard, engagements, findings, assets, test
    // cases and stats. Elsewhere the selector stays in place, disabled, so the
    // header doesn't shift between pages.
    const isDashboard = pathname === '/dashboard';
    const isEngagements = pathname?.startsWith('/engagements');
    const isFindings = pathname?.startsWith('/findings');
    const isAssets = pathname?.startsWith('/assets');
    const isTestcases = pathname?.startsWith('/testcases');
    const isStats = pathname?.startsWith('/stats');
    const shouldShow = isDashboard || isEngagements || isFindings || isAssets || isTestcases || isStats;

    // Sync store with URL on mount or path change
    useEffect(() => {
        if (pathname?.startsWith('/engagements/')) {
            const id = pathname?.split('/')[2];
            // /engagements/new is the create form, not an engagement id.
            if (id && id !== 'new' && id !== selectedEngagementId) {
                setSelectedEngagement(id);
            }
        } else if (pathname === '/engagements') {
            // When on the list page, the context should be 'global'
            if (selectedEngagementId !== 'global') {
                setSelectedEngagement('global');
            }
        }
    }, [pathname, selectedEngagementId, setSelectedEngagement]);

    // The selection is persisted in localStorage: an engagement since deleted
    // or no longer accessible stayed selected, and the dashboard / stats kept
    // querying it. Drop it when the backend says it's gone (404) or not ours
    // (403). Engagement detail routes set the id from the URL and show their
    // own error for a missing one.
    useEffect(() => {
        if (pathname?.startsWith('/engagements/')) return;
        const status = (selectedError as { response?: { status?: number } } | null)?.response?.status;
        if (status === 404 || status === 403) clearSelectedEngagement();
    }, [selectedError, pathname, clearSelectedEngagement]);

    // PLANNING, IN_PROGRESS, REPORTING — the three "still in flight" states
    // where the operator might want quick context-switching. COMPLETED /
    // ON_HOLD / PROPOSED are deliberately excluded so the list stays short;
    // those live on the full engagements list page.
    const activeEngagements = useMemo(
        () => engagements?.filter(
            (eng) => ENGAGEMENT_ACTIVE.has(eng.status),
        ) ?? [],
        [engagements],
    );

    const selected = useMemo(() => {
        if (!selectedEngagementId || selectedEngagementId === 'global') return null;
        return engagements?.find(e => e.id === selectedEngagementId) ?? null;
    }, [engagements, selectedEngagementId]);
    const selectedName = selected?.name ?? null;

    const handleValueChange = (value: string) => {
        const currentTab = searchParams?.get('tab');

        if (value === 'global') {
            setSelectedEngagement('global');
            if (isDashboard || isStats) {
                return;
            }
            if (pathname?.startsWith('/engagements/')) {
                router.push('/engagements');
            }
        } else {
            setSelectedEngagement(value);
            if (isDashboard || isStats) {
                return;
            }
            if (pathname?.startsWith('/engagements/')) {
                const tabQuery = currentTab ? `?tab=${currentTab}` : '';
                router.push(`/engagements/${value}${tabQuery}`);
            } else {
                router.push(`/engagements/${value}`);
            }
        }
    };

    const disabled = !shouldShow || isLoading;

    return (
        // Disabled buttons take no pointer events, so the hint sits on a wrapper.
        <span className="inline-flex" title={!shouldShow ? "The engagement scope doesn't apply on this page" : undefined}>
        <Popover open={open && !disabled} onOpenChange={o => setOpen(o && !disabled)}>
            <TooltipProvider delayDuration={500}>
            <Tooltip>
                {/* Full name on hover (the trigger truncates it), styled like the sidebar's pinned items. */}
                <TooltipTrigger asChild>
                    <PopoverTrigger asChild>
                        <Button
                            variant="outline"
                            role="combobox"
                            aria-expanded={open && !disabled}
                            disabled={disabled}
                            className="w-[280px] justify-between bg-slate-900 border-slate-700 text-white font-normal hover:bg-slate-800 hover:text-white disabled:opacity-50"
                        >
                            <div className="flex items-center gap-2 min-w-0">
                                <Briefcase className="h-4 w-4 shrink-0" />
                                <span className="truncate">
                                    {selectedName ?? 'Global (All Engagements)'}
                                </span>
                            </div>
                            <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
                        </Button>
                    </PopoverTrigger>
                </TooltipTrigger>
                {selected && !open && (
                    <TooltipContent side="bottom" align="start" sideOffset={6} className="max-w-xs">
                        <RecordTooltipBody title={selected.name} kind="Engagement" context={selected.client_name} />
                    </TooltipContent>
                )}
            </Tooltip>
            </TooltipProvider>
            <PopoverContent
                className="w-[320px] p-0 bg-slate-900 border-slate-700"
                align="start"
            >
                <Command className="bg-slate-900">
                    <CommandInput placeholder="Search engagements…" className="text-white" />
                    <CommandList className="max-h-80">
                        <CommandEmpty>No engagement found.</CommandEmpty>
                        <CommandGroup>
                            <CommandItem
                                value="__global__ Global All Engagements"
                                {...track('ui.engagement_switcher')}
                                onSelect={() => {
                                    handleValueChange('global');
                                    setOpen(false);
                                }}
                                className="text-slate-200"
                            >
                                <Check
                                    className={cn(
                                        'mr-2 h-3.5 w-3.5',
                                        (!selectedEngagementId || selectedEngagementId === 'global')
                                            ? 'opacity-100' : 'opacity-0',
                                    )}
                                />
                                <Globe className="h-3.5 w-3.5 text-slate-400 mr-1.5" />
                                <span>Global (All Engagements)</span>
                            </CommandItem>
                        </CommandGroup>
                        {activeEngagements.length > 0 && (
                            <>
                                <CommandSeparator />
                                <CommandGroup heading="Active Engagements">
                                    {activeEngagements.map(eng => (
                                        <CommandItem
                                            key={eng.id}
                                            value={`${eng.name} ${eng.client_name ?? ''}`}
                                            {...track('ui.engagement_switcher')}
                                            onSelect={() => {
                                                handleValueChange(eng.id);
                                                setOpen(false);
                                            }}
                                            className="text-slate-200"
                                        >
                                            <Check
                                                className={cn(
                                                    'mr-2 h-3.5 w-3.5',
                                                    selectedEngagementId === eng.id ? 'opacity-100' : 'opacity-0',
                                                )}
                                            />
                                            <Briefcase className="h-3 w-3 text-primary mr-1.5" />
                                            <TruncatedText
                                                text={eng.name}
                                                detail={recordDetail('Engagement', eng.client_name)}
                                                className="flex-1"
                                                side="right"
                                            />
                                            {eng.client_name && (
                                                <TruncatedText text={eng.client_name} className="ml-2 text-[10px] text-slate-500" side="right" />
                                            )}
                                        </CommandItem>
                                    ))}
                                </CommandGroup>
                            </>
                        )}
                    </CommandList>
                </Command>
            </PopoverContent>
        </Popover>
        </span>
    );
}
