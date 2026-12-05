/**
 * Client-side upload size gates.
 *
 * The server enforces these caps (`read_upload_capped()` in
 * `backend/utils/uploads.py`; env-tunable) and reports them at
 * GET /upload-limits. The browser checks them only so the user gets an
 * immediate, named toast instead of a 413 after uploading the whole file.
 * The defaults below are the server's own defaults, used until the request
 * resolves or if it fails.
 */

import { useQuery } from '@tanstack/react-query';
import api from '@/lib/api';

export interface UploadLimits {
    /** findings / testcases / engagements `/evidence` (EVIDENCE_MAX_BYTES). */
    evidence: number;
    /** `/intel/items/{id}/attachments` (INTEL_ATTACHMENT_MAX_BYTES). */
    intel_attachment: number;
    /** `/vault/upload`, `/infra/items/{id}/vault/upload` (VAULT_FILE_MAX_BYTES). */
    vault_file: number;
}

export const DEFAULT_UPLOAD_LIMITS: UploadLimits = {
    evidence: 100 * 1024 * 1024,
    intel_attachment: 50 * 1024 * 1024,
    vault_file: 25 * 1024 * 1024,
};

/** The server's upload caps (fixed for the process lifetime, so fetched once). */
export function useUploadLimits(): UploadLimits {
    const { data } = useQuery({
        queryKey: ['upload-limits'],
        queryFn: async () => (await api.get<UploadLimits>('/upload-limits')).data,
        staleTime: Infinity,
        retry: false,
    });
    return data ?? DEFAULT_UPLOAD_LIMITS;
}
