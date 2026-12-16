'use client';

import type { ReactNode } from 'react';
import { useSelectedLayoutSegment } from 'next/navigation';
import { PluginPageFrame } from '@/components/plugins/plugin-page-frame';

// Every plugin page (/plugins/<slug>/...) renders inside the app shell with
// the plugin's name as its header, and gets one disabled / failed / restart
// state instead of a page whose API calls 503. Hand-authored (tracked, see
// .gitignore); synced plugin dirs sit beside it.
export default function PluginsLayout({ children }: { children: ReactNode }) {
    const slug = useSelectedLayoutSegment();
    return <PluginPageFrame slug={slug}>{children}</PluginPageFrame>;
}
