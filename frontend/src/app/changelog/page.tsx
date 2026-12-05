'use client';

import { ScrollText } from 'lucide-react';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { useChangelog } from '@/lib/hooks/use-changelog';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { PageLoader } from '@/components/ui/spinner';

export default function ChangelogPage() {
    const { data, isLoading } = useChangelog();

    return (
        <DashboardLayout>
            <PageShell width="prose">
                <PageHeader
                    icon={ScrollText}
                    title="Changelog"
                    subtitle={data?.current_version ? `Currently running v${data.current_version}` : undefined}
                />

                {isLoading ? (
                    <PageLoader className="py-16" />
                ) : !data || data.entries.length === 0 ? (
                    <Card className="border-slate-800 bg-slate-900/50">
                        <CardContent className="py-16 text-center text-slate-500">No release notes yet.</CardContent>
                    </Card>
                ) : (
                    <div className="space-y-3">
                        {data.entries.map((e) => (
                            <Card key={e.version} className="border-slate-800 bg-slate-900/50">
                                <CardContent className="p-4">
                                    <div className="mb-2 flex items-baseline gap-2">
                                        <h2 className="text-lg font-semibold text-white">v{e.version}</h2>
                                        <span className="text-xs text-slate-500">{e.date}</span>
                                        {e.version === data.current_version && (
                                            <Badge className="border-emerald-500/30 bg-emerald-500/15 text-[10px] text-emerald-400">current</Badge>
                                        )}
                                    </div>
                                    <MarkdownPreview value={e.body} />
                                </CardContent>
                            </Card>
                        ))}
                    </div>
                )}
            </PageShell>
        </DashboardLayout>
    );
}
