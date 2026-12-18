'use client';

/**
 * Truncated record names, the sidebar pinned / recent way: the title on one
 * truncated line, an optional muted second line (the engagement or other
 * context), and on hover a tooltip with the full title and
 * "<record type> · <context>". The tooltip only opens when something is
 * actually cut off (measured on hover / focus), unless ``alwaysTooltip``.
 *
 *  - ``RecordLabel``: title + optional second line + tooltip (optionally a link
 *    with an icon). Use it where a row shows a record and its engagement.
 *  - ``TruncatedText``: a single truncated line whose full text shows on hover
 *    only when it doesn't fit. Use it for any other cut-off name.
 *  - ``RecordLines`` / ``RecordTooltipBody``: the presentational pieces, for
 *    rows that own their tooltip trigger (the sidebar's NavRow).
 */
import { useCallback, useRef, useState, type ElementType, type ReactNode } from 'react';
import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';
import { isTruncated, recordDetail, tooltipMayOpen } from '@/lib/record-label';

export { isTruncated, recordDetail, tooltipMayOpen };

type Side = 'top' | 'right' | 'bottom' | 'left';

/** Tooltip body: the full title, then "kind · context" muted. */
export function RecordTooltipBody({ title, kind, context }: { title: ReactNode; kind?: string; context?: string | null }) {
    const extra = recordDetail(kind, context);
    return (
        <>
            <div className="break-words">{title}</div>
            {extra && <div className="mt-0.5 break-words text-xs text-slate-400">{extra}</div>}
        </>
    );
}

interface RecordLinesProps {
    title: ReactNode;
    sub?: ReactNode;
    /** On a selected / primary-filled row: the second line in white/70. */
    active?: boolean;
    className?: string;
    titleClassName?: string;
    subClassName?: string;
}

/** The title line and the muted second line, both truncated. */
export function RecordLines({ title, sub, active, className, titleClassName, subClassName }: RecordLinesProps) {
    if (!sub) return <span data-truncate className={cn('min-w-0 flex-1 truncate', className, titleClassName)}>{title}</span>;
    return (
        <span className={cn('flex min-w-0 flex-1 flex-col leading-tight', className)}>
            <span data-truncate className={cn('truncate', titleClassName)}>{title}</span>
            <span
                data-truncate
                className={cn('truncate text-[11px] font-normal', active ? 'text-white/70' : 'text-slate-500', subClassName)}
            >
                {sub}
            </span>
        </span>
    );
}

/** Controlled tooltip open state that refuses to open unless the trigger's
 *  text is cut off (or ``always``). */
function useOverflowTooltip(always?: boolean) {
    const ref = useRef<HTMLElement | null>(null);
    const [open, setOpen] = useState(false);
    const onOpenChange = useCallback((o: boolean) => {
        setOpen(tooltipMayOpen(o, always, ref.current));
    }, [always]);
    return { ref, open, onOpenChange };
}

interface TipProps {
    side?: Side;
    align?: 'start' | 'center' | 'end';
    /** Hover delay in ms (default 500, like the sidebar's expanded rows). */
    delay?: number;
}

export interface TruncatedTextProps extends TipProps {
    /** The full text (shown in the tooltip; also the content when no children). */
    text: string;
    children?: ReactNode;
    className?: string;
    /** Element to render (default span). */
    as?: ElementType;
    /** Extra tooltip line (e.g. "Finding · Meridian"). */
    detail?: string;
}

/** One truncated line; the full text on hover only when it doesn't fit. */
export function TruncatedText({ text, children, className, as: As = 'span', detail, side = 'top', align = 'start', delay = 500 }: TruncatedTextProps) {
    const { ref, open, onOpenChange } = useOverflowTooltip();
    return (
        <TooltipProvider delayDuration={delay}>
            <Tooltip open={open} onOpenChange={onOpenChange}>
                <TooltipTrigger asChild>
                    <As ref={ref} data-truncate className={cn('block min-w-0 truncate', className)}>
                        {children ?? text}
                    </As>
                </TooltipTrigger>
                <TooltipContent side={side} align={align} sideOffset={6} className="max-w-xs">
                    <RecordTooltipBody title={text} context={detail} />
                </TooltipContent>
            </Tooltip>
        </TooltipProvider>
    );
}

export interface RecordLabelProps extends TipProps {
    /** The record's full title. */
    title: string;
    /** Muted second line (the engagement / context). Omit for one line. */
    sub?: string | null;
    /** Record type for the tooltip ("Finding", "Test case"). */
    kind?: string;
    /** Tooltip context after the kind; defaults to ``sub``. */
    context?: string | null;
    /** Render as a link. */
    href?: string;
    icon?: LucideIcon;
    iconClassName?: string;
    /** Tooltip even when nothing is cut off (the type / context line is useful). */
    alwaysTooltip?: boolean;
    active?: boolean;
    className?: string;
    titleClassName?: string;
    subClassName?: string;
    onClick?: React.MouseEventHandler;
}

/** Title + muted second line + the full-title tooltip. */
export function RecordLabel({
    title, sub, kind, context, href, icon: Icon, iconClassName, alwaysTooltip, active,
    className, titleClassName, subClassName, onClick, side = 'top', align = 'start', delay = 500,
}: RecordLabelProps) {
    const { ref, open, onOpenChange } = useOverflowTooltip(alwaysTooltip);
    const body = (
        <>
            {Icon && <Icon className={cn('h-4 w-4 shrink-0', iconClassName)} aria-hidden />}
            <RecordLines title={title} sub={sub || undefined} active={active} titleClassName={titleClassName} subClassName={subClassName} />
        </>
    );
    const cls = cn('flex min-w-0 items-center gap-2', className);
    const ctx = context === undefined ? sub : context;
    return (
        <TooltipProvider delayDuration={delay}>
            <Tooltip open={open} onOpenChange={onOpenChange}>
                <TooltipTrigger asChild>
                    {href ? (
                        <Link ref={ref as React.Ref<HTMLAnchorElement>} href={href} onClick={onClick} className={cls}>{body}</Link>
                    ) : (
                        <span ref={ref} onClick={onClick} className={cls}>{body}</span>
                    )}
                </TooltipTrigger>
                <TooltipContent side={side} align={align} sideOffset={6} className="max-w-xs">
                    <RecordTooltipBody title={title} kind={kind} context={ctx} />
                </TooltipContent>
            </Tooltip>
        </TooltipProvider>
    );
}
