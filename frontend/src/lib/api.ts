import type { AssetCard, AssetDetail, AssetPage, BrandBox, FeedPage, GroupCard, GroupPage, HeaderPreview, MoveOp, SessionSummary, TabName } from './types';

export class ApiError extends Error {
	status: number;

	constructor(message: string, status: number) {
		super(message);
		this.status = status;
	}
}

async function fail(response: Response): Promise<never> {
	let detail = response.statusText || 'Request failed';
	try {
		const body = (await response.json()) as { detail?: string };
		if (body.detail) detail = body.detail;
	} catch {
		/* response had no JSON body */
	}
	throw new ApiError(detail, response.status);
}

const DEFAULT_TIMEOUT_MS = 12000;

function withTimeout(init: RequestInit | undefined, timeoutMs: number): RequestInit {
	const timeout = AbortSignal.timeout(timeoutMs);
	const signal = init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout;
	return { ...init, signal };
}

async function send<T>(url: string, init?: RequestInit, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<T> {
	const response = await fetch(url, withTimeout(init, timeoutMs));
	if (!response.ok) await fail(response);
	return (await response.json()) as T;
}

export function previewHeaders(file: File): Promise<HeaderPreview> {
	const body = new FormData();
	body.set('file', file);
	return send<HeaderPreview>('/api/spreadsheet-headers', { method: 'POST', body }, 60_000);
}

export function createSession(file: File, columns?: { urlColumn?: string; brandColumn?: string }): Promise<SessionSummary> {
	const body = new FormData();
	body.set('file', file);
	if (columns?.urlColumn) body.set('url_column', columns.urlColumn);
	if (columns?.brandColumn) body.set('brand_column', columns.brandColumn);
	return send<SessionSummary>('/api/sessions', { method: 'POST', body }, 60_000);
}

export function getSession(id: string, signal?: AbortSignal): Promise<SessionSummary> {
	return send<SessionSummary>(`/api/sessions/${id}`, { signal });
}

export function getFeed(id: string, tab: TabName, cursor: string | null, signal?: AbortSignal): Promise<FeedPage> {
	const params = new URLSearchParams({ tab, limit: '60' });
	if (cursor) params.set('cursor', cursor);
	return send<FeedPage>(`/api/sessions/${id}/feed?${params}`, { signal });
}

export function getGroupAssets(id: string, groupId: string, cursor: string | null): Promise<AssetPage> {
	const params = new URLSearchParams({ group_id: groupId, limit: '60' });
	if (cursor) params.set('cursor', cursor);
	return send<AssetPage>(`/api/sessions/${id}/assets?${params}`);
}

export function getBrandBox(id: string, brand: string | null, signal?: AbortSignal): Promise<BrandBox> {
	const params = new URLSearchParams();
	if (brand) params.set('brand', brand);
	const query = params.toString();
	return send<BrandBox>(`/api/sessions/${id}/brand-box${query ? `?${query}` : ''}`, { signal });
}

export function getAsset(id: string, assetId: string): Promise<AssetDetail> {
	return send<AssetDetail>(`/api/sessions/${id}/assets/${assetId}`);
}

export function setFaulty(id: string, assetId: string, faulty: boolean): Promise<AssetCard> {
	return send<AssetCard>(`/api/sessions/${id}/assets/${assetId}/faulty`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ faulty })
	});
}

export function applyMoves(id: string, moves: MoveOp[]): Promise<{ applied: number }> {
	return send<{ applied: number }>(`/api/sessions/${id}/moves`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ moves })
	});
}

export function listGroups(id: string): Promise<GroupPage> {
	return send<GroupPage>(`/api/sessions/${id}/groups?limit=200`);
}

export function mergeGroups(id: string, sourceId: string, targetId: string): Promise<{ merged: number }> {
	return send<{ merged: number }>(
		`/api/sessions/${id}/groups/${sourceId}/merge`,
		{
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ target_group_id: targetId })
		},
		60_000
	);
}

export function renameGroup(id: string, groupId: string, name: string): Promise<GroupCard> {
	return send<GroupCard>(`/api/sessions/${id}/groups/${groupId}`, {
		method: 'PATCH',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ name })
	});
}

export function createGroup(id: string, name: string): Promise<GroupCard> {
	return send<GroupCard>(`/api/sessions/${id}/groups`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ name })
	});
}

export function removeFromGroup(id: string, assetId: string): Promise<AssetCard> {
	return send<AssetCard>(`/api/sessions/${id}/assets/${assetId}/remove`, { method: 'POST' });
}

export function moveAsset(id: string, assetId: string, target: { group_id?: string; new_group_name?: string }): Promise<AssetCard> {
	return send<AssetCard>(`/api/sessions/${id}/assets/${assetId}/move`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(target)
	});
}

export function markIrrelevant(id: string, assetId: string): Promise<AssetCard> {
	return send<AssetCard>(`/api/sessions/${id}/assets/${assetId}/irrelevant`, { method: 'POST' });
}

export function restoreAsset(id: string, assetId: string): Promise<AssetCard> {
	return send<AssetCard>(`/api/sessions/${id}/assets/${assetId}/restore`, { method: 'POST' });
}

export function regroup(id: string): Promise<SessionSummary> {
	return send<SessionSummary>(`/api/sessions/${id}/regroup`, { method: 'POST' }, 60_000);
}

export async function downloadExport(id: string, format: 'xlsx' | 'json'): Promise<void> {
	const response = await fetch(`/api/sessions/${id}/export?format=${format}`, {
		method: 'POST',
		signal: AbortSignal.timeout(60_000)
	});
	if (!response.ok) await fail(response);
	const blob = await response.blob();
	const url = URL.createObjectURL(blob);
	const anchor = document.createElement('a');
	anchor.href = url;
	anchor.download = `review-${id}.${format}`;
	anchor.click();
	URL.revokeObjectURL(url);
}

export function finishSession(id: string): Promise<void> {
	return fetch(`/api/sessions/${id}/finish`, { method: 'POST', signal: AbortSignal.timeout(20_000) }).then(async (response) => {
		if (!response.ok) await fail(response);
	});
}
