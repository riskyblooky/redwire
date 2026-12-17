'use client';

/** "Reschedule…" — the date-entry alternative to dragging a Gantt bar. */
import { useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import type { DateRange } from '@/lib/gantt-drag';

interface Props {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    engagementName: string;
    range: DateRange;
    onSave: (range: DateRange) => void;
}

const datePart = (iso: string | null) => (iso ? iso.slice(0, 10) : '');
/** A picked "yyyy-MM-dd" with the original time kept (midnight when there was none). */
const withTime = (date: string, original: string | null) => date + (original && original.length > 10 ? original.slice(10) : 'T00:00:00');

export function RescheduleDialog({ open, onOpenChange, engagementName, range, onSave }: Props) {
    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="bg-card border-border sm:max-w-[420px]">
                {/* Keyed on the range so reopening starts from the saved dates. */}
                {open && <RescheduleForm key={`${range.start}|${range.end}`} engagementName={engagementName}
                    range={range} onSave={onSave} onCancel={() => onOpenChange(false)} />}
            </DialogContent>
        </Dialog>
    );
}

function RescheduleForm({ engagementName, range, onSave, onCancel }: {
    engagementName: string; range: DateRange; onSave: (r: DateRange) => void; onCancel: () => void;
}) {
    const [start, setStart] = useState(datePart(range.start));
    const [end, setEnd] = useState(datePart(range.end));
    const invalid = !start || (!!end && end < start);

    const submit = (e: FormEvent) => {
        e.preventDefault();
        if (invalid) return;
        onSave({ start: withTime(start, range.start), end: end ? withTime(end, range.end ?? range.start) : null });
    };

    return (
        <form onSubmit={submit}>
            <DialogHeader>
                <DialogTitle>Reschedule {engagementName}</DialogTitle>
            </DialogHeader>
            <div className="grid grid-cols-2 gap-4 py-4">
                <div className="space-y-2">
                    <Label htmlFor="reschedule-start">Start *</Label>
                    <Input id="reschedule-start" type="date" value={start} required
                        onChange={e => setStart(e.target.value)} className="bg-secondary border-border text-sm" />
                </div>
                <div className="space-y-2">
                    <Label htmlFor="reschedule-end">End</Label>
                    <Input id="reschedule-end" type="date" value={end} min={start || undefined}
                        onChange={e => setEnd(e.target.value)} className="bg-secondary border-border text-sm" />
                </div>
                {!!end && end < start && (
                    <p className="col-span-2 text-xs text-destructive">The end can&apos;t be before the start.</p>
                )}
                {!end && <p className="col-span-2 text-xs text-muted-foreground">No end date: the engagement stays ongoing.</p>}
            </div>
            <DialogFooter>
                <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
                <Button type="submit" disabled={invalid}>Save dates</Button>
            </DialogFooter>
        </form>
    );
}
