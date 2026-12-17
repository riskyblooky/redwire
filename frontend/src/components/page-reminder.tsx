'use client';

/**
 * The reminder banner an admin sets per page or engagement tab
 * (Admin → Policies → Page reminders). Place it with the slot's key:
 * `<PageReminder slot="page.findings" />`. Renders nothing when the slot is
 * off. The app shell fetches the reminders on its first mount and keeps the
 * page hidden until they are known (components/layout/dashboard-layout.tsx),
 * so a banner never arrives late and pushes the page down. The user can hide it for the rest of the browser
 * session; it comes back if the admin changes the text.
 */

import { useState } from 'react';
import { AlertTriangle, Info, X } from 'lucide-react';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { usePageReminders, type PageReminder as Reminder, type PageReminderTone } from '@/lib/hooks/use-page-reminders';
import { cn } from '@/lib/utils';

const TONE: Record<PageReminderTone, { box: string; title: string; icon: typeof Info }> = {
    warning: { box: 'bg-amber-500/5 border-amber-500/20', title: 'text-amber-500', icon: AlertTriangle },
    info: { box: 'bg-sky-500/5 border-sky-500/20', title: 'text-sky-400', icon: Info },
};

/** Short stable fingerprint of the reminder, so an edit shows it again. */
function fingerprint(r: Reminder): string {
    const s = `${r.tone}\u0000${r.title}\u0000${r.text}`;
    let h = 0;
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
    return String(h);
}

const storageKey = (slot: string) => `rw-reminder-dismissed:${slot}`;

function readDismissed(slot: string): string | null {
    try { return sessionStorage.getItem(storageKey(slot)); } catch { return null; }
}

/** The banner itself; also the admin preview. */
export function PageReminderBanner({ reminder, onDismiss, className }: {
    reminder: Reminder; onDismiss?: () => void; className?: string;
}) {
    const tone = TONE[reminder.tone] ?? TONE.info;
    const Icon = tone.icon;
    return (
        <div role="note" className={cn('border rounded-2xl p-4 flex gap-4', tone.box, className)}>
            <Icon className={cn('h-5 w-5 shrink-0', tone.title)} />
            <div className="min-w-0 flex-1">
                {reminder.title && <h4 className={cn('text-sm font-bold mb-0.5', tone.title)}>{reminder.title}</h4>}
                <div className="text-xs opacity-90 [&_.wmde-markdown]:text-xs! [&_.wmde-markdown]:font-[inherit]! [&_.wmde-markdown_p]:my-0!">
                    <MarkdownPreview value={reminder.text} />
                </div>
            </div>
            {onDismiss && (
                <button type="button" onClick={onDismiss} aria-label="Hide this reminder for this session"
                    title="Hide for this session"
                    className="h-6 w-6 shrink-0 inline-flex items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground">
                    <X className="h-3.5 w-3.5" />
                </button>
            )}
        </div>
    );
}

export function PageReminder({ slot, className }: { slot: string; className?: string }) {
    const { data } = usePageReminders();
    const reminder = data?.[slot];
    const [dismissed, setDismissed] = useState<Record<string, string | null>>({});
    if (!reminder) return null;
    const fp = fingerprint(reminder);
    const hidden = (slot in dismissed ? dismissed[slot] : readDismissed(slot)) === fp;
    if (hidden) return null;
    const dismiss = () => {
        try { sessionStorage.setItem(storageKey(slot), fp); } catch { /* storage blocked: hide until reload */ }
        setDismissed((d) => ({ ...d, [slot]: fp }));
    };
    return <PageReminderBanner reminder={reminder} onDismiss={dismiss} className={className} />;
}
