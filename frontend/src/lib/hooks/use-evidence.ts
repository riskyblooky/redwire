import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '@/lib/fetch-page';
import { fetchPage } from '../fetch-page';
import { Evidence } from '../types';

// Get all evidence for an engagement
export function useEngagementEvidence(engagementId: string) {
    return useQuery({
        queryKey: ['evidence', 'engagement', engagementId],
        staleTime: 30_000,
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<Evidence>>(`/engagements/${engagementId}/evidence`);
            return data.items;
        },
        enabled: !!engagementId,
    });
}

/** Query parameters of ``GET /engagements/{id}/evidence`` for one page. */
export interface EvidencePageParams {
    q?: string;
    sort_by?: string;
    sort_order?: 'asc' | 'desc';
    skip: number;
    limit: number;
    /** Only the files that are reports. */
    reports_only?: boolean;
}

/** One page of an engagement's evidence and the total matching. Under
 *  ['evidence', 'engagement', id], so the evidence mutations refresh it. */
export function useEngagementEvidencePage(engagementId: string, params: EvidencePageParams) {
    return useQuery({
        queryKey: ['evidence', 'engagement', engagementId, 'page', params],
        queryFn: () => fetchPage<Evidence>(`/engagements/${engagementId}/evidence`, { ...params }),
        enabled: !!engagementId,
        placeholderData: (prev) => prev,
        staleTime: 30_000,
    });
}

// Get single evidence metadata
export function useEvidence(evidenceId: string) {
    return useQuery({
        queryKey: ['evidence', evidenceId],
        queryFn: async () => {
            const { data } = await api.get<Evidence>(`/evidence/${evidenceId}`);
            return data;
        },
        enabled: !!evidenceId,
    });
}

// Upload evidence (can be linked to finding, testcase, or just engagement)
export function useUploadEvidence(ids: { findingId?: string; testcaseId?: string; engagementId?: string }) {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ file, description, includeInReport = true }: { file: File; description?: string; includeInReport?: boolean }) => {
            const formData = new FormData();
            formData.append('file', file);
            if (description) formData.append('description', description);
            formData.append('include_in_report', String(includeInReport));

            let endpoint = '';
            if (ids.findingId) {
                endpoint = `/findings/${ids.findingId}/evidence`;
            } else if (ids.testcaseId) {
                endpoint = `/testcases/${ids.testcaseId}/evidence`;
            } else if (ids.engagementId) {
                endpoint = `/engagements/${ids.engagementId}/evidence`;
            } else {
                throw new Error("Either findingId, testcaseId, or engagementId must be provided");
            }

            const { data } = await api.post<Evidence>(endpoint, formData, {
                headers: {
                    'Content-Type': 'multipart/form-data',
                },
            });
            return data;
        },
        onSuccess: (data) => {
            // Invalidate relevant queries
            if (data.finding_id) {
                queryClient.invalidateQueries({ queryKey: ['findings', data.finding_id] });
                queryClient.invalidateQueries({ queryKey: ['findings'] });
            }
            if (data.testcase_id) {
                queryClient.invalidateQueries({ queryKey: ['testcases', data.testcase_id] });
                queryClient.invalidateQueries({ queryKey: ['testcases'] });
            }
            if (data.engagement_id) {
                queryClient.invalidateQueries({ queryKey: ['evidence', 'engagement', data.engagement_id] });
                queryClient.invalidateQueries({ queryKey: ['engagements', data.engagement_id, 'counts'] });
            }
        },
    });
}

// Update evidence metadata
export function useUpdateEvidence() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, description, includeInReport, classificationLevel, classificationSuffix, findingId, testcaseId }: { id: string; description?: string; includeInReport?: boolean; classificationLevel?: string | null; classificationSuffix?: string | null; findingId?: string | null; testcaseId?: string | null }) => {
            const updateData: {
                description?: string;
                include_in_report?: boolean;
                classification_level?: string | null;
                classification_suffix?: string | null;
                finding_id?: string | null;
                testcase_id?: string | null;
            } = {};
            if (description !== undefined) updateData.description = description;
            if (includeInReport !== undefined) updateData.include_in_report = includeInReport;
            if (classificationLevel !== undefined) updateData.classification_level = classificationLevel;
            if (classificationSuffix !== undefined) updateData.classification_suffix = classificationSuffix;
            // Re-link to a finding or test case (null clears). Send both keys
            // together so the backend enforces single-target exclusivity.
            if (findingId !== undefined) updateData.finding_id = findingId;
            if (testcaseId !== undefined) updateData.testcase_id = testcaseId;

            const { data } = await api.put<Evidence>(`/evidence/${id}`, updateData);
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['evidence', data.id] });
            // A re-link moves the evidence off its previous finding / test
            // case too, which the response doesn't name: refresh them all.
            queryClient.invalidateQueries({ queryKey: ['findings'] });
            queryClient.invalidateQueries({ queryKey: ['testcases'] });
            if (data.engagement_id) {
                queryClient.invalidateQueries({ queryKey: ['evidence', 'engagement', data.engagement_id] });
            }
        },
    });
}

// Delete evidence
export function useDeleteEvidence() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async (evidence: Evidence) => {
            await api.delete(`/evidence/${evidence.id}`);
            return evidence;
        },
        onSuccess: (evidence) => {
            queryClient.invalidateQueries({ queryKey: ['evidence', evidence.id] });
            if (evidence.finding_id) {
                queryClient.invalidateQueries({ queryKey: ['findings', evidence.finding_id] });
            }
            if (evidence.testcase_id) {
                queryClient.invalidateQueries({ queryKey: ['testcases', evidence.testcase_id] });
            }
            if (evidence.engagement_id) {
                queryClient.invalidateQueries({ queryKey: ['evidence', 'engagement', evidence.engagement_id] });
                queryClient.invalidateQueries({ queryKey: ['engagements', evidence.engagement_id, 'counts'] });
            }
        },
    });
}

// Replace evidence file (for image editor)
export function useReplaceEvidenceFile() {
    const queryClient = useQueryClient();

    return useMutation({
        mutationFn: async ({ id, file, filename }: { id: string; file: Blob; filename?: string }) => {
            const formData = new FormData();
            formData.append('file', file, filename || 'edited-image.png');

            const { data } = await api.put<Evidence>(`/evidence/${id}/replace-file`, formData, {
                headers: {
                    'Content-Type': 'multipart/form-data',
                },
            });
            return data;
        },
        onSuccess: (data) => {
            queryClient.invalidateQueries({ queryKey: ['evidence', data.id] });
            if (data.finding_id) {
                queryClient.invalidateQueries({ queryKey: ['findings', data.finding_id] });
            }
            if (data.testcase_id) {
                queryClient.invalidateQueries({ queryKey: ['testcases', data.testcase_id] });
            }
            if (data.engagement_id) {
                queryClient.invalidateQueries({ queryKey: ['evidence', 'engagement', data.engagement_id] });
            }
        },
    });
}

/** One EXIF tag's value (routers/evidence.py _extract_exif_dict): JSON-safe, else stringified. */
export type ExifValue = string | number | boolean | null | Array<string | number>;

// Get EXIF data for an image evidence
export function useEvidenceExif(evidenceId: string, mimeType?: string | null) {
    return useQuery({
        queryKey: ['evidence', evidenceId, 'exif'],
        queryFn: async () => {
            const { data } = await api.get<{ exif: Record<string, ExifValue>; has_exif: boolean }>(`/evidence/${evidenceId}/exif`);
            return data;
        },
        enabled: !!evidenceId && !!mimeType?.startsWith('image/'),
    });
}

// Strip EXIF from image evidence
export function useStripExif() {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (evidenceId: string) => {
            const { data } = await api.post<{ message: string; date_taken: string | null; new_file_size: number }>(`/evidence/${evidenceId}/strip-exif`);
            return data;
        },
        onSuccess: (_, evidenceId) => {
            queryClient.invalidateQueries({ queryKey: ['evidence', evidenceId] });
            queryClient.invalidateQueries({ queryKey: ['evidence', evidenceId, 'exif'] });
        },
    });
}
