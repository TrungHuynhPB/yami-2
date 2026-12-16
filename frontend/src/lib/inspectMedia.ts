const YOUTUBE_ID = /^[A-Za-z0-9_-]{11}$/;
const VIDEO_EXT = /\.(mp4|webm|mov|m4v)$/i;

export type InspectPreview =
	| { kind: 'youtube'; id: string }
	| { kind: 'tiktok'; id: string; username: string | null; cite: string }
	| { kind: 'video' }
	| { kind: 'image' };

export function classifyInspectMedia(url: string): InspectPreview {
	const youtube = youtubeVideoId(url);
	const tiktok = youtube ? null : tiktokPost(url);
	if (youtube) return { kind: 'youtube', id: youtube };
	if (tiktok) return { kind: 'tiktok', ...tiktok };
	if (isDirectVideo(url)) return { kind: 'video' };
	return { kind: 'image' };
}

function parsedUrl(url: string): URL | null {
	try {
		return new URL(url.trim());
	} catch {
		return null;
	}
}

function hostName(url: URL): string {
	const host = url.hostname.toLowerCase();
	return host.startsWith('www.') ? host.slice(4) : host;
}

/** Same id rules as app/retrieval/youtube.py. */
function youtubeVideoId(url: string): string | null {
	const parsed = parsedUrl(url);
	if (!parsed) return null;
	const host = hostName(parsed);
	const parts = parsed.pathname.split('/').filter(Boolean);
	if (host === 'youtu.be') {
		const candidate = parts[0] ?? '';
		return YOUTUBE_ID.test(candidate) ? candidate : null;
	}
	if (!(host.endsWith('youtube.com') || host.endsWith('youtube-nocookie.com'))) return null;
	if (parts[0] === 'watch') {
		const videoId = parsed.searchParams.get('v') ?? '';
		return YOUTUBE_ID.test(videoId) ? videoId : null;
	}
	if (parts.length >= 2 && (parts[0] === 'shorts' || parts[0] === 'embed' || parts[0] === 'live' || parts[0] === 'v')) {
		const candidate = parts[1] ?? '';
		return YOUTUBE_ID.test(candidate) ? candidate : null;
	}
	const videoId = parsed.searchParams.get('v') ?? '';
	return YOUTUBE_ID.test(videoId) ? videoId : null;
}

/** Numeric post id from a TikTok video, photo, embed, or player URL. Short links have none. */
function tiktokPost(url: string): { id: string; username: string | null; cite: string } | null {
	const parsed = parsedUrl(url);
	if (!parsed) return null;
	const host = hostName(parsed);
	if (!(host === 'tiktok.com' || host.endsWith('.tiktok.com'))) return null;
	const match = parsed.pathname.match(/\/(?:video|photo|player\/v1|embed(?:\/v\d+)?|v)\/(\d+)/);
	const id = match?.[1];
	if (!id) return null;
	const username = tiktokUsername(parsed.pathname);
	const cite = username
		? `https://www.tiktok.com/@${encodeURIComponent(username)}/${/\/photo\/\d+/.test(parsed.pathname) ? 'photo' : 'video'}/${id}`
		: url.trim();
	return { id, username, cite };
}

function tiktokUsername(pathname: string): string | null {
	const match = pathname.match(/\/@([^/]+)/);
	if (!match?.[1]) return null;
	try {
		const username = decodeURIComponent(match[1]);
		if (!username || /[\s/?#]/.test(username)) return null;
		return username;
	} catch {
		return null;
	}
}

function isDirectVideo(url: string): boolean {
	const parsed = parsedUrl(url);
	if (!parsed) return false;
	return VIDEO_EXT.test(parsed.pathname.toLowerCase());
}
