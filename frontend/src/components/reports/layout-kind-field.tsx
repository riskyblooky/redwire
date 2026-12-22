'use client';

import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

/** Report or letter: a letter prints a letterhead (logo, date, reference,
 *  client) on its first page instead of a cover, and no contents, in the new
 *  PDF; other formats print its blocks as for a report. */
export function LayoutKindField({ value, onChange, disabled }: {
    value: 'report' | 'letter';
    onChange: (kind: 'report' | 'letter') => void;
    disabled?: boolean;
}) {
    return (
        <div className="space-y-1.5">
            <Label htmlFor="layout-kind" className="text-xs text-slate-400 uppercase tracking-wide">Kind</Label>
            <Select value={value} onValueChange={v => onChange(v === 'letter' ? 'letter' : 'report')} disabled={disabled}>
                <SelectTrigger id="layout-kind" className="bg-slate-950/50 border-slate-800 text-white h-9 w-[140px]"
                    title="A letter has a letterhead instead of a cover, and no contents (new PDF)">
                    <SelectValue />
                </SelectTrigger>
                <SelectContent className="bg-slate-900 border-slate-800 text-white">
                    <SelectItem value="report" className="focus:bg-primary/20 focus:text-primary">Report</SelectItem>
                    <SelectItem value="letter" className="focus:bg-primary/20 focus:text-primary">Letter</SelectItem>
                </SelectContent>
            </Select>
        </div>
    );
}
