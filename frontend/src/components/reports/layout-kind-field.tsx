'use client';

import { Input } from '@/components/ui/input';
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

/** The cover's title and subtitle for this layout, over the theme's (an
 *  executive brief reads "Executive brief" whatever theme prints it).
 *  Report variables such as {{ client.name }} are filled in. Empty: the
 *  theme's. */
export function LayoutCoverFields({ title, subtitle, onChange, disabled }: {
    title: string;
    subtitle: string;
    onChange: (patch: { cover_title?: string | null; cover_subtitle?: string | null }) => void;
    disabled?: boolean;
}) {
    return (
        <>
            <div className="space-y-1.5 flex-1 min-w-[200px]">
                <Label htmlFor="layout-cover-title" className="text-xs text-slate-400 uppercase tracking-wide">Cover title</Label>
                <Input id="layout-cover-title" value={title} maxLength={500} disabled={disabled}
                    onChange={e => onChange({ cover_title: e.target.value || null })}
                    placeholder="The theme's title" title="Printed on the cover instead of the theme's title. Variables such as {{ client.name }} are filled in."
                    className="bg-slate-950/50 border-slate-800 text-white h-9" />
            </div>
            <div className="space-y-1.5 flex-1 min-w-[200px]">
                <Label htmlFor="layout-cover-subtitle" className="text-xs text-slate-400 uppercase tracking-wide">Cover subtitle</Label>
                <Input id="layout-cover-subtitle" value={subtitle} maxLength={500} disabled={disabled}
                    onChange={e => onChange({ cover_subtitle: e.target.value || null })}
                    placeholder="The theme's subtitle" title="Printed under the cover title instead of the theme's subtitle."
                    className="bg-slate-950/50 border-slate-800 text-white h-9" />
            </div>
        </>
    );
}
