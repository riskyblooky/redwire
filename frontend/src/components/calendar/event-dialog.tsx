'use client';

/**
 * event-dialog.tsx — create / edit a calendar event or out-of-office block.
 *
 * Create opens with a prefilled date (the "New Event" button, a Month day,
 * a Week column or a Day-view hour). Edit takes the feed item; its type is
 * fixed at create (the API ignores a change), so it shows read-only.
 *
 * All-day uses date inputs, and the API stores whole days (00:00 of the
 * first day to 23:59:59 of the last), so the form sends the two dates and
 * lets the server normalise. The parent remounts the dialog (a new `key`)
 * each time it opens, so the form state starts from the props.
 */

import { useState } from 'react';
import { format, parseISO } from 'date-fns';
import { Clock, TreePalm } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { apiErrorMessage } from '@/lib/api';
import { cn } from '@/lib/utils';
import {
    useCreateCalendarEvent, useUpdateCalendarEvent, type FeedItem,
} from '@/lib/hooks/use-calendar';

type EventType = 'EVENT' | 'OOO';

export type EventDialogMode =
    | { kind: 'create'; start: Date; end: Date; allDay?: boolean }
    | { kind: 'edit'; event: FeedItem };

interface EventDialogProps {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    mode: EventDialogMode;
    /** calendar_create: without it only an out-of-office block can be added. */
    canCreateEvents: boolean;
    /** Used for the out-of-office default title. */
    userName: string;
    onSaved?: () => void;
}

const DATE = 'yyyy-MM-dd';
const DATE_TIME = "yyyy-MM-dd'T'HH:mm";

function initialState(mode: EventDialogMode, canCreateEvents: boolean, userName: string) {
    if (mode.kind === 'edit') {
        const ev = mode.event;
        const allDay = !!ev.is_all_day;
        const start = parseISO(ev.start);
        const end = parseISO(ev.end);
        return {
            eventType: (ev.type === 'ooo' ? 'OOO' : 'EVENT') as EventType,
            title: ev.title,
            description: ev.description ?? '',
            location: ev.location ?? '',
            allDay,
            start: format(start, allDay ? DATE : DATE_TIME),
            end: format(end, allDay ? DATE : DATE_TIME),
        };
    }
    const eventType: EventType = canCreateEvents ? 'EVENT' : 'OOO';
    const allDay = !!mode.allDay;
    return {
        eventType,
        title: eventType === 'OOO' ? `${userName} - OoO` : '',
        description: '',
        location: '',
        allDay,
        start: format(mode.start, allDay ? DATE : DATE_TIME),
        end: format(mode.end, allDay ? DATE : DATE_TIME),
    };
}

/** "2026-12-07" or "2026-12-07T09:00" → the wall-clock value the API takes. */
function toApi(value: string, allDay: boolean): string {
    return allDay ? `${value}T00:00:00` : value.length === 16 ? `${value}:00` : value;
}

export function EventDialog({ open, onOpenChange, mode, canCreateEvents, userName, onSaved }: EventDialogProps) {
    const [form, setForm] = useState(() => initialState(mode, canCreateEvents, userName));
    const createEvent = useCreateCalendarEvent();
    const updateEvent = useUpdateCalendarEvent();
    const isEdit = mode.kind === 'edit';
    const isOoo = form.eventType === 'OOO';
    const pending = createEvent.isPending || updateEvent.isPending;

    const setAllDay = (allDay: boolean) => setForm(f => {
        if (allDay === f.allDay) return f;
        // Keep the dates; a timed range gets a 09:00–10:00 default.
        const startDate = f.start.slice(0, 10);
        const endDate = f.end.slice(0, 10);
        return allDay
            ? { ...f, allDay, start: startDate, end: endDate }
            : { ...f, allDay, start: `${startDate}T09:00`, end: `${endDate}T10:00` };
    });

    const setType = (eventType: EventType) => setForm(f => ({
        ...f,
        eventType,
        title: eventType === 'OOO' ? `${userName} - OoO` : (f.eventType === 'OOO' ? '' : f.title),
    }));

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (form.end < form.start) {
            toast.error('The end must be on or after the start');
            return;
        }
        const times = {
            start_time: toApi(form.start, form.allDay),
            end_time: toApi(form.end, form.allDay),
            is_all_day: form.allDay,
        };
        try {
            if (mode.kind === 'edit') {
                await updateEvent.mutateAsync({
                    id: mode.event.id,
                    data: {
                        title: form.title,
                        description: isOoo ? undefined : (form.description || null),
                        location: form.location || null,
                        ...times,
                    },
                });
                toast.success(isOoo ? 'Out of office updated' : 'Event updated');
            } else {
                await createEvent.mutateAsync({
                    title: form.title,
                    description: isOoo ? undefined : (form.description || undefined),
                    location: form.location || undefined,
                    event_type: form.eventType,
                    ...times,
                });
                toast.success(isOoo ? 'Out of office added' : 'Event added');
            }
            onOpenChange(false);
            onSaved?.();
        } catch (error) {
            toast.error(apiErrorMessage(error, isEdit ? 'Failed to update event' : 'Failed to create event'));
        }
    };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-[460px]">
                <form onSubmit={handleSubmit}>
                    <DialogHeader>
                        <DialogTitle>
                            {isEdit ? (isOoo ? 'Edit Out of Office' : 'Edit Event') : 'Create Calendar Event'}
                        </DialogTitle>
                        <DialogDescription className="text-slate-500">
                            {isEdit
                                ? 'Changes show for everyone who can see the calendar.'
                                : 'Shared ops events are visible to the whole team; an out-of-office block is yours.'}
                        </DialogDescription>
                    </DialogHeader>
                    <div className="grid gap-4 py-4">
                        <div className="space-y-2">
                            <Label>Event Type</Label>
                            <div className="flex gap-2">
                                {(isEdit ? !isOoo : canCreateEvents) && (
                                    <Button
                                        type="button"
                                        size="sm"
                                        disabled={isEdit}
                                        variant={!isOoo ? 'default' : 'outline'}
                                        className={!isOoo
                                            ? 'bg-primary hover:bg-primary/90 text-white flex-1'
                                            : 'border-slate-700 text-slate-400 hover:text-white flex-1'}
                                        onClick={() => setType('EVENT')}
                                    >
                                        <Clock className="h-3.5 w-3.5 mr-1.5" />
                                        Ops Event
                                    </Button>
                                )}
                                {(!isEdit || isOoo) && (
                                    <Button
                                        type="button"
                                        size="sm"
                                        disabled={isEdit}
                                        variant={isOoo ? 'default' : 'outline'}
                                        className={isOoo
                                            ? 'bg-red-600 hover:bg-red-700 text-white flex-1'
                                            : 'border-slate-700 text-slate-400 hover:text-white flex-1'}
                                        onClick={() => setType('OOO')}
                                    >
                                        <TreePalm className="h-3.5 w-3.5 mr-1.5" />
                                        Out of Office
                                    </Button>
                                )}
                            </div>
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="cal-event-title">Title *</Label>
                            <Input
                                id="cal-event-title"
                                value={form.title}
                                onChange={e => setForm({ ...form, title: e.target.value })}
                                placeholder={isOoo ? 'Out of Office' : 'e.g., Daily Standup'}
                                className="bg-slate-800 border-slate-700"
                                maxLength={255}
                                required
                            />
                        </div>
                        <div className="flex items-center justify-between">
                            <Label htmlFor="cal-event-all-day">All day</Label>
                            <Switch id="cal-event-all-day" checked={form.allDay} onCheckedChange={setAllDay} />
                        </div>
                        <div className="grid grid-cols-2 gap-4">
                            <div className="space-y-2">
                                <Label htmlFor="cal-event-start">{form.allDay ? 'First day *' : 'Start *'}</Label>
                                <Input
                                    id="cal-event-start"
                                    type={form.allDay ? 'date' : 'datetime-local'}
                                    value={form.start}
                                    onChange={e => setForm({ ...form, start: e.target.value })}
                                    className="bg-slate-800 border-slate-700 text-xs"
                                    required
                                />
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="cal-event-end">{form.allDay ? 'Last day *' : 'End *'}</Label>
                                <Input
                                    id="cal-event-end"
                                    type={form.allDay ? 'date' : 'datetime-local'}
                                    value={form.end}
                                    onChange={e => setForm({ ...form, end: e.target.value })}
                                    className="bg-slate-800 border-slate-700 text-xs"
                                    required
                                />
                            </div>
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="cal-event-location">Location</Label>
                            <Input
                                id="cal-event-location"
                                value={form.location}
                                onChange={e => setForm({ ...form, location: e.target.value })}
                                placeholder={isOoo ? 'Optional' : 'e.g., Ops room, or a call link'}
                                className="bg-slate-800 border-slate-700"
                                maxLength={255}
                            />
                        </div>
                        {!isOoo && (
                            <div className="space-y-2">
                                <Label htmlFor="cal-event-description">Description</Label>
                                <Textarea
                                    id="cal-event-description"
                                    value={form.description}
                                    onChange={e => setForm({ ...form, description: e.target.value })}
                                    placeholder="Notes…"
                                    className="bg-slate-800 border-slate-700"
                                />
                            </div>
                        )}
                    </div>
                    <DialogFooter>
                        <Button
                            type="submit"
                            className={cn(isOoo ? 'bg-red-600 hover:bg-red-700' : 'bg-primary hover:bg-primary/90')}
                            disabled={pending}
                        >
                            {isEdit ? 'Save' : isOoo ? 'Add OOO' : 'Add Event'}
                        </Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}
