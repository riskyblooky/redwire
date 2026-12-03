import { useMemo } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import {
    buildDetectionResults, DEFAULT_DETECTION,
    type DetectionOutcome, type DetectionResultDef, type DetectionResults,
} from '../detection-result';

export type { DetectionOutcome, DetectionResultDef, DetectionResults };

export interface DetectionResultCatalog {
    results: DetectionResultDef[];
    outcomes: { outcome: DetectionOutcome; description: string }[];
}

export interface DetectionResultInput {
    key?: string;
    label?: string;
    color?: string;
    outcome?: DetectionOutcome;
}

const KEY = ['detection-results'];

/** The configured results with the outcome catalog (admin page). */
export function useDetectionResultCatalog() {
    return useQuery({
        queryKey: KEY,
        queryFn: async () => (await api.get<DetectionResultCatalog>('/detection-results')).data,
        staleTime: 60_000,
    });
}

/** The configured detection results; the built-in defaults until loaded. */
export function useDetectionResults(): DetectionResults {
    const { data } = useDetectionResultCatalog();
    return useMemo(() => (data ? buildDetectionResults(data.results) : DEFAULT_DETECTION), [data]);
}

function useResultMutation<V>(fn: (v: V) => Promise<unknown>) {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: fn,
        onSuccess: () => {
            qc.invalidateQueries({ queryKey: KEY });
            qc.invalidateQueries({ queryKey: ['testcases'] });
            qc.invalidateQueries({ queryKey: ['stats'] });
        },
    });
}

export function useCreateDetectionResult() {
    return useResultMutation(async (body: DetectionResultInput & { label: string; outcome: DetectionOutcome }) =>
        (await api.post<DetectionResultDef>('/detection-results', body)).data);
}

export function useUpdateDetectionResult() {
    return useResultMutation(async ({ key, ...body }: DetectionResultInput & { key: string }) =>
        (await api.put<DetectionResultDef>(`/detection-results/${encodeURIComponent(key)}`, body)).data);
}

export function useReorderDetectionResults() {
    return useResultMutation(async (keys: string[]) =>
        (await api.put<DetectionResultDef[]>('/detection-results/order', { keys })).data);
}

export function useDeleteDetectionResult() {
    return useResultMutation(async ({ key, moveTo }: { key: string; moveTo?: string }) => {
        await api.delete(`/detection-results/${encodeURIComponent(key)}`, { params: moveTo ? { move_to: moveTo } : undefined });
    });
}
