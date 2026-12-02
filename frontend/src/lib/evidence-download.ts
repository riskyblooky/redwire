import api, { API_URL } from './api';

/**
 * Build an authenticated evidence-download URL by first minting a
 * purpose-scoped 60s `evidence_dl` JWT via the backend, then
 * embedding it in the `?token=` query param. This keeps the user's
 * long-lived session JWT off URL sinks (browser history, proxy
 * logs, Referer headers). GHSA-gjcp-hxgm-2vx7.
 */
export async function getEvidenceDownloadUrl(evidenceId: string, cacheBust = false): Promise<string> {
    const { data } = await api.post(`/evidence/${evidenceId}/download-token`);
    const bust = cacheBust ? `&t=${Date.now()}` : '';
    return `${API_URL}/evidence/${evidenceId}/download?token=${data.token}${bust}`;
}

/** A short-lived presigned storage URL for an evidence file (opens in a new tab). */
export async function getEvidenceUrl(evidenceId: string): Promise<string> {
    const { data } = await api.get<{ url: string }>(`/evidence/${evidenceId}/url`);
    return data.url;
}
