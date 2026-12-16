'use client';

import { useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { HelpCircle, BookOpen } from 'lucide-react';
import { getPageHelp, helpForTab, pageHelpHref, type PageHelp } from '@/lib/page-help';
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { Button } from '@/components/ui/button';
import { track } from '@/lib/usage-features';

/**
 * Header "?" button. Reads the current pathname, looks up its page help, and
 * opens a modal explaining what the page is for with an optional deep-link into
 * the full /help guide, landing on the page's section (lib/page-help anchors). Renders nothing on pages with no registered help.
 */
export function PageHelpButton() {
    const pathname = usePathname();
    const router = useRouter();
    // The help shown, with the open tab's own title and body (read when
    // opened: useSearchParams here would need a Suspense boundary on every page).
    const [shown, setShown] = useState<PageHelp | null>(null);
    const help = getPageHelp(pathname || '');
    if (!help) return null;
    const open = shown !== null;
    const setOpen = (o: boolean) => setShown(o ? helpForTab(help, window.location.search) : null);
    const view = shown ?? help;

    return (
        <>
            <button
                onClick={() => setOpen(true)}
                title="What is this page?"
                {...track('ui.page_help.open')}
                aria-label="Page help"
                className="flex h-9 w-9 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-800/60 hover:text-white"
            >
                <HelpCircle className="h-5 w-5" />
            </button>

            <Dialog open={open} onOpenChange={setOpen}>
                <DialogContent className="max-w-lg">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <HelpCircle className="h-5 w-5 text-blue-400" />
                            {view.title}
                        </DialogTitle>
                    </DialogHeader>
                    <div className="text-sm text-slate-300">
                        <MarkdownPreview value={view.body} />
                    </div>
                    {help.doc && (
                        <Button
                            variant="outline"
                            className="mt-2 gap-2 border-slate-700"
                            onClick={() => {
                                // Read the tab at click time (useSearchParams here would
                                // need a Suspense boundary on every page).
                                const href = pageHelpHref(help, window.location.search);
                                setOpen(false);
                                if (href) router.push(href);
                            }}
                        >
                            <BookOpen className="h-4 w-4" />
                            {help.anchor || help.tabAnchors ? 'Read this in the guide' : 'Open the full guide'}
                        </Button>
                    )}
                </DialogContent>
            </Dialog>
        </>
    );
}
