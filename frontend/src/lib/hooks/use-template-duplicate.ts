'use client';

/**
 * Duplicate / save-as-copy for the five template types: creates "Copy of …"
 * through the type's own create endpoint (finding / test case templates and
 * runbooks start as a DRAFT owned by the caller) and opens it in the editor.
 * Payloads come from lib/template-copy.ts.
 */
import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { apiErrorMessage } from '../api';
import {
    copyReportLayout, copyReportTheme, copyRunbook, copyTitledTemplate,
} from '../template-copy';
import { useCreateFindingTemplate, type FindingTemplate } from './use-finding-templates';
import { useCreateTestCaseTemplate, type TestCaseTemplate, type TestCaseTemplateCreate } from './use-testcase-templates';
import { useCreateRunbook, type Runbook } from './use-runbooks';
import { useCreateReportLayoutTemplate } from './use-report-layout-templates';
import { useCreateReportTheme, type ReportTheme, type ReportThemeCreate } from './use-report-themes';
import type { ReportLayoutTemplate } from '../types';

export type DuplicateTarget =
    | { kind: 'finding'; record: FindingTemplate }
    | { kind: 'testcase'; record: TestCaseTemplate }
    | { kind: 'runbook'; record: Runbook }
    | { kind: 'report-layout'; record: ReportLayoutTemplate }
    | { kind: 'report-theme'; record: ReportTheme };

/** Editor route segment under /templates for each kind. */
const SEGMENT: Record<DuplicateTarget['kind'], string> = {
    finding: 'findings',
    testcase: 'testcases',
    runbook: 'runbooks',
    'report-layout': 'report-layouts',
    'report-theme': 'report-themes',
};

export function useTemplateDuplicate() {
    const router = useRouter();
    const createFT = useCreateFindingTemplate();
    const createTC = useCreateTestCaseTemplate();
    const createRB = useCreateRunbook();
    const createRLT = useCreateReportLayoutTemplate();
    const createRT = useCreateReportTheme();
    const [pending, setPending] = useState(false);

    /** Create the copy and open it; returns the new id (undefined on failure). */
    const duplicate = async (target: DuplicateTarget): Promise<string | undefined> => {
        setPending(true);
        try {
            let id: string;
            switch (target.kind) {
                case 'finding': {
                    const body = copyTitledTemplate(target.record) as unknown as Parameters<typeof createFT.mutateAsync>[0];
                    id = (await createFT.mutateAsync(body)).id;
                    break;
                }
                case 'testcase': {
                    const body = copyTitledTemplate(target.record) as unknown as TestCaseTemplateCreate;
                    id = (await createTC.mutateAsync(body)).id;
                    break;
                }
                case 'runbook':
                    id = (await createRB.mutateAsync(copyRunbook(target.record))).id;
                    break;
                case 'report-layout':
                    id = (await createRLT.mutateAsync(copyReportLayout(target.record))).id;
                    break;
                case 'report-theme': {
                    const body = copyReportTheme(target.record) as unknown as ReportThemeCreate;
                    id = (await createRT.mutateAsync(body)).id;
                    break;
                }
            }
            toast.success('Copy created');
            router.push(`/templates/${SEGMENT[target.kind]}/${id}/edit`);
            return id;
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to duplicate'));
            return undefined;
        } finally {
            setPending(false);
        }
    };

    return { duplicate, isPending: pending };
}
