'use client';

import { useEffect } from 'react';
import { AlertTriangle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { PluginPageState } from '@/components/plugins/plugin-page-frame';

/** A plugin page that throws while rendering: shown inside the plugin layout,
 *  so the shell and the plugin's header stay. */
export default function PluginPageError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
    useEffect(() => { console.error(error); }, [error]);
    return (
        <PluginPageState
            icon={AlertTriangle}
            tone="text-red-400"
            title="This plugin page hit an error"
            action={<Button size="sm" onClick={reset}>Try again</Button>}
        >
            The rest of RedWire is unaffected. Details are in the browser console.
        </PluginPageState>
    );
}
