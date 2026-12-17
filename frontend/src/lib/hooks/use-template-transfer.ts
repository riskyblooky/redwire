'use client';

/**
 * Template-library import / export (docs/template-import-export.md):
 * export the selected rows or the current filtered list as a portable JSON
 * document, preview an import (new / identical / conflict / exists per
 * item) and apply it with a keep-or-replace decision per conflict.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { downloadText } from '../download';
import type { TemplateStatus } from '../types';

export type TransferType = 'finding' | 'testcase' | 'runbook';
export type ImportDecision = 'keep_existing' | 'replace';

/** The parsed export file, sent back as-is (the server validates it). */
export type TemplateTransferDocument = Record<string, unknown> & { kind?: string; version?: number; type?: TransferType };

export interface TemplateExportRequest {
    type: TransferType;
    /** Selected rows; when absent, the filters below pick the rows. */
    ids?: string[];
    q?: string;
    category?: string[];
    runbook_type?: string;
    status?: TemplateStatus;
    mine?: boolean;
    /** "Never used" / "Not updated in 12 months". */
    unused?: boolean;
    stale?: boolean;
}

export interface ImportPreviewItem {
    name: string;
    action: 'new' | 'identical' | 'conflict' | 'exists';
    existing_id?: string | null;
    existing_status?: TemplateStatus | null;
    can_replace: boolean;
    diff: Record<string, { old?: string | null; new?: string | null }>;
    used_by: string[];
    missing_templates: string[];
}

export interface TemplateImportPreview {
    type: TransferType;
    items: ImportPreviewItem[];
    testcases: ImportPreviewItem[];
    runbooks: ImportPreviewItem[];
    can_publish: boolean;
    warnings: string[];
}

export interface TemplateImportResult {
    type: TransferType;
    created: number;
    updated: number;
    skipped: number;
    testcases_created: number;
    testcases_reused: number;
    items_skipped: number;
    status: TemplateStatus;
    warnings: string[];
}

/** Largest file the browser sends (the server's default cap). */
export const TEMPLATE_IMPORT_MAX_BYTES = 16 * 1024 * 1024;

const FILE_NAME: Record<TransferType, string> = {
    finding: 'redwire-finding-templates.json',
    testcase: 'redwire-testcase-templates.json',
    runbook: 'redwire-runbooks.json',
};

/**
 * Fetch the export and save it as a .json file. Returns how many rows it
 * holds and what the server changed to keep the file importable (duplicate
 * names numbered, ...), which is shown rather than saved in the file.
 */
export async function exportTemplates(body: TemplateExportRequest): Promise<{ count: number; warnings: string[] }> {
    const { data } = await api.post('/template-transfer/export', body);
    const { export_warnings: warnings = [], ...document } = data as Record<string, unknown> & { export_warnings?: string[] };
    downloadText(JSON.stringify(document, null, 2), FILE_NAME[body.type], 'application/json');
    const key = body.type === 'finding' ? 'finding_templates' : body.type === 'testcase' ? 'testcase_templates' : 'runbooks';
    return { count: (document[key] as unknown[]).length, warnings };
}

export function usePreviewTemplateImport() {
    return useMutation({
        mutationFn: async (document: TemplateTransferDocument) => {
            const { data } = await api.post<TemplateImportPreview>('/template-transfer/import/preview', document);
            return data;
        },
    });
}

export function useApplyTemplateImport() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (body: { document: TemplateTransferDocument; decisions: Record<string, ImportDecision>; publish: boolean }) => {
            const { data } = await api.post<TemplateImportResult>('/template-transfer/import', body);
            return data;
        },
        onSuccess: (result) => {
            queryClient.invalidateQueries({ queryKey: [result.type === 'finding' ? 'finding-templates' : result.type === 'testcase' ? 'testcase-templates' : 'runbooks'] });
            if (result.type === 'runbook') queryClient.invalidateQueries({ queryKey: ['testcase-templates'] });
        },
    });
}
