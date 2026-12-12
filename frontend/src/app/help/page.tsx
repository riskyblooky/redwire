'use client';

import { Suspense } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { useHelpDocs, useHelpDoc } from '@/lib/hooks/use-help';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { Card, CardContent } from '@/components/ui/card';
import { ArrowLeft, BookOpen, FileQuestion, Shield } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { QueryError, queryErrorDetail } from '@/components/ui/query-error';
import { cn } from '@/lib/utils';
import { PageLoader } from '@/components/ui/spinner';

function HelpInner() {
    const searchParams = useSearchParams();
    const router = useRouter();
    const docsQuery = useHelpDocs();
    const { data: docs = [], isLoading: loadingDocs } = docsQuery;
    const requested = searchParams?.get('doc');
    const slug = requested || docs[0]?.slug || null;
    const docQuery = useHelpDoc(slug);
    const { data: doc, isLoading: loadingDoc } = docQuery;
    const docStatus = (docQuery.error as { response?: { status?: number } } | null)?.response?.status;

    const select = (s: string) => router.push(`/help?doc=${s}`, { scroll: false });

    return (
        <DashboardLayout>
            <PageShell width="medium">
                <PageHeader icon={BookOpen} title="Help & Guides" subtitle="Documentation for using and administering RedWire." />

                <div className="grid gap-6 lg:grid-cols-4">
                    {/* Nav */}
                    <div className="space-y-1.5 lg:col-span-1">
                        {loadingDocs ? (
                            <PageLoader size="lg" className="py-8" />
                        ) : docsQuery.isError ? (
                            <QueryError compact title="Couldn't load the guides" error={docsQuery.error}
                                onRetry={() => { void docsQuery.refetch(); }} />
                        ) : (
                            docs.map(d => (
                                <button
                                    key={d.slug}
                                    onClick={() => select(d.slug)}
                                    className={cn(
                                        'w-full rounded-lg border p-3 text-left transition-colors',
                                        d.slug === slug
                                            ? 'border-blue-500/40 bg-blue-500/5'
                                            : 'border-slate-800 bg-slate-900/50 hover:border-slate-700',
                                    )}
                                >
                                    <div className="flex items-center gap-1.5">
                                        <span className="text-sm font-semibold text-white">{d.title}</span>
                                        {d.admin_only && <Shield className="h-3 w-3 text-amber-400" />}
                                    </div>
                                    <p className="mt-0.5 text-[11px] leading-snug text-slate-500">{d.description}</p>
                                </button>
                            ))
                        )}
                    </div>

                    {/* Content */}
                    <div className="lg:col-span-3">
                        <Card className="border-slate-800 bg-slate-900/50">
                            <CardContent className="p-6">
                                {docQuery.isError ? (
                                    docStatus === 404 || docStatus === 403 ? (
                                        <EmptyState
                                            icon={FileQuestion}
                                            title={docStatus === 403 ? "You can't read this guide" : 'Guide not found'}
                                            description={docStatus === 403
                                                ? queryErrorDetail(docQuery.error)
                                                : `There's no guide called "${requested ?? slug}".`}
                                            action={<Button size="sm" variant="outline" onClick={() => router.push('/help')}>
                                                <ArrowLeft className="mr-1.5 h-3.5 w-3.5" /> Back to Help
                                            </Button>}
                                        />
                                    ) : (
                                        <QueryError title="Couldn't load this guide" error={docQuery.error}
                                            onRetry={() => { void docQuery.refetch(); }} />
                                    )
                                ) : doc ? (
                                    <MarkdownPreview value={doc.content} />
                                ) : loadingDocs || loadingDoc ? (
                                    <PageLoader className="py-16" />
                                ) : docsQuery.isError ? (
                                    <QueryError title="Couldn't load the guides" error={docsQuery.error}
                                        onRetry={() => { void docsQuery.refetch(); }} />
                                ) : (
                                    <EmptyState icon={BookOpen} title="No guides available" />
                                )}
                            </CardContent>
                        </Card>
                    </div>
                </div>
            </PageShell>
        </DashboardLayout>
    );
}

export default function HelpPage() {
    return (
        <Suspense fallback={null}>
            <HelpInner />
        </Suspense>
    );
}
