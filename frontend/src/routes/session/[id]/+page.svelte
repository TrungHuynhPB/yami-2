<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { untrack } from 'svelte';
	import {
		ApiError,
		createGroup,
		downloadExport,
		finishSession,
		getFeed,
		getGroupAssets,
		getSession,
		listGroups,
		markIrrelevant,
		moveAsset,
		regroup,
		removeFromGroup,
		renameGroup,
		restoreAsset
	} from '$lib/api';
	import BrandDesk from '$lib/components/BrandDesk.svelte';
	import Thumb from '$lib/components/Thumb.svelte';
	import VirtualGrid from '$lib/components/VirtualGrid.svelte';
	import { placeAtCursor, readMenuFit } from '$lib/menuPlace';
	import type { AssetCard, FeedItem, GroupCard, SessionSummary, TabName } from '$lib/types';

	const LOAD_TIMEOUT_MS = 8000;
	const sessionId = $derived($page.params.id ?? '');
	const tabs: TabName[] = ['all', 'groups', 'ungrouped', 'failed'];

	let summary = $state<SessionSummary | null>(null);
	let tab = $state<TabName>('all');
	let items = $state<FeedItem[]>([]);
	let cursor = $state<string | null>(null);
	let loading = $state(false);
	let error = $state('');
	let expired = $state(false);
	let notice = $state('');

	let menu = $state<{ anchorX: number; anchorY: number; x: number; y: number; asset: AssetCard } | null>(null);
	let menuEl = $state<HTMLDivElement | null>(null);
	let openGroup = $state<GroupCard | null>(null);
	let members = $state<AssetCard[]>([]);
	let memberCursor = $state<string | null>(null);
	let membersLoading = $state(false);
	let moveTarget = $state<AssetCard | null>(null);
	let groups = $state<GroupCard[]>([]);
	let newGroupName = $state('');
	let renaming = $state<string | null>(null);
	let renameValue = $state('');
	let confirmFinish = $state(false);

	let feedToken = 0;

	function noteFrom(summaryValue: SessionSummary | null) {
		if (!summaryValue?.error) return '';
		return summaryValue.status === 'failed' ? summaryValue.error : summaryValue.error;
	}

	function timedOut(reason: unknown, signal?: AbortSignal) {
		return signal?.aborted || (reason instanceof DOMException && reason.name === 'AbortError');
	}

	function isTerminal(status: string | undefined) {
		return status === 'ready' || status === 'failed' || status === 'expired';
	}

	async function loadSummary(signal?: AbortSignal) {
		try {
			summary = await getSession(sessionId, signal);
			notice = noteFrom(summary);
			expired = false;
			if (error.startsWith('Loading the session timed out')) error = '';
		} catch (reason) {
			if (timedOut(reason, signal)) {
				if (signal?.reason instanceof DOMException && signal.reason.name === 'TimeoutError') {
					error = 'Loading the session timed out.';
				}
				return;
			}
			if (reason instanceof ApiError && (reason.status === 404 || reason.status === 410)) {
				expired = true;
				localStorage.removeItem('yami-session');
			} else {
				error = reason instanceof Error ? reason.message : 'Could not load the session';
			}
		}
	}

	async function reloadFeed(signal?: AbortSignal) {
		const token = ++feedToken;
		cursor = null;
		items = [];
		loading = false;
		await appendFeed(token, signal);
	}

	async function appendFeed(token = feedToken, signal?: AbortSignal) {
		if (loading || !sessionId) return;
		loading = true;
		try {
			const pageData = await getFeed(sessionId, tab, cursor, signal);
			if (token !== feedToken) return;
			items = cursor ? [...items, ...pageData.items] : pageData.items;
			cursor = pageData.next_cursor;
		} catch (reason) {
			if (token !== feedToken) return;
			if (timedOut(reason, signal)) {
				if (signal?.reason instanceof DOMException && signal.reason.name === 'TimeoutError') {
					error = 'Loading the session timed out.';
				}
				return;
			}
			if (reason instanceof ApiError && (reason.status === 404 || reason.status === 410)) expired = true;
			else error = reason instanceof Error ? reason.message : 'Could not load results';
		} finally {
			if (token === feedToken) loading = false;
		}
	}

	async function refreshAfterEdit() {
		menu = null;
		await loadSummary();
		await reloadFeed();
		if (openGroup) await loadMembers(true);
	}

	async function loadMembers(reset: boolean) {
		if (!openGroup) return;
		if (reset) {
			members = [];
			memberCursor = null;
		}
		membersLoading = true;
		try {
			const pageData = await getGroupAssets(sessionId, openGroup.id, memberCursor);
			members = reset ? pageData.items : [...members, ...pageData.items];
			memberCursor = pageData.next_cursor;
			const known = groups.find((group) => group.id === openGroup?.id);
			if (known) openGroup = { ...openGroup, asset_count: known.asset_count, name: known.name };
		} catch (reason) {
			error = reason instanceof Error ? reason.message : 'Could not load the group';
		} finally {
			membersLoading = false;
		}
	}

	async function ensureGroups() {
		const pageData = await listGroups(sessionId);
		groups = pageData.items;
	}

	$effect(() => {
		const fitted = readMenuFit(menuEl, menu);
		if (!fitted || !menu) return;
		menu.x = fitted.x;
		menu.y = fitted.y;
	});

	function openMenu(event: MouseEvent, asset: AssetCard) {
		event.preventDefault();
		menu = { ...placeAtCursor(event, 208, 160), asset };
	}

	async function onRemove(asset: AssetCard) {
		await removeFromGroup(sessionId, asset.id);
		await refreshAfterEdit();
	}

	async function onIrrelevant(asset: AssetCard) {
		await markIrrelevant(sessionId, asset.id);
		await refreshAfterEdit();
	}

	async function onRestore(asset: AssetCard) {
		await restoreAsset(sessionId, asset.id);
		await refreshAfterEdit();
	}

	async function onMove(asset: AssetCard, groupId: string) {
		await moveAsset(sessionId, asset.id, { group_id: groupId });
		moveTarget = null;
		await refreshAfterEdit();
	}

	async function onCreateAndMove(asset: AssetCard) {
		const name = newGroupName.trim();
		if (!name) return;
		await moveAsset(sessionId, asset.id, { new_group_name: name });
		newGroupName = '';
		moveTarget = null;
		await refreshAfterEdit();
	}

	async function onRename(group: GroupCard) {
		const name = renameValue.trim();
		renaming = null;
		if (!name || name === group.name) return;
		await renameGroup(sessionId, group.id, name);
		await refreshAfterEdit();
	}

	async function onNewGroup() {
		const name = newGroupName.trim();
		if (!name) return;
		await createGroup(sessionId, name);
		newGroupName = '';
		await ensureGroups();
		await refreshAfterEdit();
	}

	function onDragStart(event: DragEvent, assetId: string) {
		event.dataTransfer?.setData('text/plain', assetId);
		if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
	}

	async function onDropGroup(event: DragEvent, groupId: string) {
		event.preventDefault();
		const assetId = event.dataTransfer?.getData('text/plain');
		if (!assetId) return;
		await moveAsset(sessionId, assetId, { group_id: groupId });
		await refreshAfterEdit();
	}

	async function exportFile(format: 'xlsx' | 'json') {
		error = '';
		try {
			await downloadExport(sessionId, format);
		} catch (reason) {
			error = reason instanceof Error ? reason.message : 'Export failed';
		}
	}

	async function finish() {
		confirmFinish = false;
		await finishSession(sessionId);
		localStorage.removeItem('yami-session');
		await goto('/');
	}

	async function runRegroup() {
		error = '';
		try {
			summary = await regroup(sessionId);
			await reloadFeed();
		} catch (reason) {
			error = reason instanceof Error ? reason.message : 'Regroup failed';
		}
	}

	function retryLoad() {
		error = '';
		void loadSummary();
		void reloadFeed();
	}

	function abandon(id: string) {
		localStorage.removeItem('yami-session');
		const url = `/api/sessions/${id}/finish`;
		if (navigator.sendBeacon?.(url)) return;
		void fetch(url, { method: 'POST', keepalive: true });
	}

	$effect(() => {
		const id = sessionId;
		if (!id) return;
		const controller = new AbortController();
		let stopped = false;
		const waits = new Set<ReturnType<typeof setTimeout>>();
		const pause = (ms: number) =>
			new Promise<void>((resolve) => {
				const handle = setTimeout(() => {
					waits.delete(handle);
					resolve();
				}, ms);
				waits.add(handle);
			});
		const leave = () => abandon(id);
		window.addEventListener('pagehide', leave);
		const watchProgress = async () => {
			while (!stopped) {
				try {
					const next = await getSession(id, AbortSignal.timeout(LOAD_TIMEOUT_MS));
					if (stopped) return;
					const becameReady = untrack(() => summary?.status) !== 'ready' && next.status === 'ready';
					summary = next;
					notice = noteFrom(next);
					if (error.startsWith('Loading the session timed out')) error = '';
					if (becameReady) {
						void reloadFeed();
						void ensureGroups();
					}
				} catch (reason) {
					if (stopped) return;
					if (reason instanceof ApiError && (reason.status === 404 || reason.status === 410)) {
						expired = true;
						localStorage.removeItem('yami-session');
						return;
					}
					if (!(reason instanceof DOMException && (reason.name === 'TimeoutError' || reason.name === 'AbortError'))) {
						error = reason instanceof Error ? reason.message : 'Could not refresh progress';
					}
				}
				await pause(1500);
			}
		};
		untrack(() => {
			void (async () => {
				await Promise.all([loadSummary(controller.signal), reloadFeed(controller.signal)]);
				if (stopped || controller.signal.aborted) return;
				void watchProgress();
			})();
		});
		const closeMenu = () => (menu = null);
		window.addEventListener('click', closeMenu);
		const onKey = (event: KeyboardEvent) => {
			if (event.key === 'Escape') {
				menu = null;
				moveTarget = null;
				openGroup = null;
				confirmFinish = false;
			}
		};
		window.addEventListener('keydown', onKey);
		return () => {
			stopped = true;
			for (const handle of waits) clearTimeout(handle);
			controller.abort();
			window.removeEventListener('pagehide', leave);
			window.removeEventListener('click', closeMenu);
			window.removeEventListener('keydown', onKey);
			leave();
		};
	});

	function selectTab(next: TabName) {
		tab = next;
		void reloadFeed();
	}

	const totals = $derived.by(() => {
		if (!summary) return { done: 0, total: 0, unavailable: 0 };
		const terminal = new Set(['OK', 'BLOCKED', 'NOT_FOUND', 'TIMEOUT', 'UNSUPPORTED', 'FAILED']);
		let liveTotal = 0;
		let liveDone = 0;
		let liveFailed = 0;
		for (const [status, count] of Object.entries(summary.counts_by_status ?? {})) {
			liveTotal += count;
			if (!terminal.has(status)) continue;
			liveDone += count;
			if (status !== 'OK') liveFailed += count;
		}
		return {
			done: Math.max(summary.processed_count, liveDone),
			total: Math.max(summary.asset_count, liveTotal),
			unavailable: Math.max(summary.failed_count, liveFailed)
		};
	});
	const progress = $derived(
		totals.total > 0 ? Math.min(100, Math.round((totals.done / totals.total) * 100)) : summary?.status === 'ready' ? 100 : 0
	);
</script>

{#if expired}
	<section class="pixel-panel p-8">
		<h1 class="text-xl font-bold uppercase">This session is gone</h1>
		<p class="mt-2 text-sm text-[#5c5346]">Reloading or leaving this page stops the session and deletes its files. Upload the spreadsheet again to start over. Shared downloads stay in the temporary cache.</p>
		<a class="mt-4 inline-block text-sm underline" href="/">Upload another file</a>
	</section>
{:else}
	<section class="flex flex-wrap items-end justify-between gap-3">
		<div>
			<p class="text-xs font-bold uppercase tracking-wide text-[#c8d4e4]">{summary?.filename ?? 'Session'}</p>
			{#if summary?.url_column || summary?.brand_column}
				<p class="text-xs text-[#c8d4e4]">
					{summary?.url_column ? `URL ${summary.url_column}` : 'URL auto'}
					{#if summary?.brand_column}
						· brand {summary.brand_column}
					{:else}
						· all brands together
					{/if}
				</p>
			{/if}
			<h1 class="text-xl font-bold uppercase">{summary?.status ?? (error ? 'Unavailable' : 'Loading')}</h1>
		</div>
		<div class="flex flex-wrap gap-2">
			<button class="pixel-button" type="button" onclick={() => void exportFile('xlsx')} disabled={!summary || summary.asset_count < 1}>Export XLSX</button>
			<button class="pixel-button" type="button" onclick={() => void exportFile('json')} disabled={!summary || summary.asset_count < 1}>Export JSON</button>
			<button class="pixel-button" type="button" onclick={() => void runRegroup()} disabled={summary?.status !== 'ready'}>Regroup</button>
			<button class="pixel-button pixel-button-danger" type="button" onclick={() => (confirmFinish = true)}>Finish & Delete Session</button>
		</div>
	</section>

	{#if summary}
		<div class="mt-4">
			<div class="pixel-meter">
				<div style:width="{progress}%"></div>
			</div>
			<p class="mt-2 text-xs text-[#c8d4e4]">
				{totals.done} / {totals.total} processed · {summary.ok_count} ready · {totals.unavailable} unavailable · {summary.grouped_count} groups · {summary.pending_count + summary.processing_count} remaining
			</p>
		</div>
	{/if}

	{#if notice}
		<p class="mt-3 text-sm text-[#f0d060]">{notice}</p>
	{/if}
	{#if error}
		<p class="mt-3 text-sm text-[#ffb4b4]">
			{error}
			<button class="ml-2 underline" type="button" onclick={retryLoad}>Retry</button>
		</p>
	{/if}

	{#if summary?.status === 'ready'}
		<BrandDesk {sessionId} urlColumn={summary.url_column} />
	{:else}
	<div class="mt-5 flex flex-wrap items-center gap-2">
		{#each tabs as name}
			<button
				class="pixel-button {tab === name ? 'pixel-button-on' : ''}"
				type="button"
				onclick={() => selectTab(name)}
			>
				{name[0].toUpperCase() + name.slice(1)}
			</button>
		{/each}
		<form
			class="ml-auto flex gap-2"
			onsubmit={(event) => {
				event.preventDefault();
				void onNewGroup();
			}}
		>
			<input bind:value={newGroupName} class="pixel-field" placeholder="New group name" />
			<button class="pixel-button" type="submit">Add group</button>
		</form>
	</div>

	<div class="mt-4">
		{#if items.length === 0}
			<div class="pixel-panel p-10 text-center text-sm">
				{#if error}
					{error}
				{:else if loading || !summary}
					Loading session…
				{:else if summary.status === 'ready'}
					Nothing in this tab.
				{:else}
					Results will show up as retrieval finishes.
				{/if}
			</div>
		{:else}
			<VirtualGrid {items} onNearEnd={() => cursor && !loading && void appendFeed()}>
				{#snippet children(item)}
					{#if item.kind === 'group' && item.group}
						<article
							class="pixel-panel overflow-hidden"
							ondragover={(event) => event.preventDefault()}
							ondrop={(event) => void onDropGroup(event, item.group?.id ?? '')}
						>
							<button class="block w-full text-left" type="button" onclick={() => { openGroup = item.group; void ensureGroups(); void loadMembers(true); }}>
								<Thumb url={item.group.thumbnail_url} missing="Empty" faulty={false} />
							</button>
							<div class="flex items-center justify-between gap-2 px-3 py-2">
								{#if renaming === item.group.id}
									<input
										class="pixel-field w-full"
										bind:value={renameValue}
										onblur={() => item.group && void onRename(item.group)}
										onkeydown={(event) => {
											if (event.key === 'Enter' && item.group) void onRename(item.group);
										}}
									/>
								{:else}
									<button
										class="truncate text-left text-sm font-medium"
										type="button"
										onclick={() => {
											renaming = item.group?.id ?? null;
											renameValue = item.group?.name ?? '';
										}}
									>
										{item.group.name}
									</button>
								{/if}
								<span class="shrink-0 text-xs text-[#7b8794]">{item.group.asset_count}</span>
							</div>
						</article>
					{:else if item.asset}
						<article
							class="pixel-panel overflow-hidden"
							draggable="true"
							ondragstart={(event) => item.asset && onDragStart(event, item.asset.id)}
							oncontextmenu={(event) => item.asset && openMenu(event, item.asset)}
						>
							<Thumb url={item.asset.thumbnail_url} missing={item.asset.retrieval_status === 'OK' ? 'Empty' : '?'} faulty={item.asset.faulty} />
							<div class="space-y-1 px-3 py-2">
								<p class="truncate text-xs text-[#5c6b7a]" title={item.asset.source_url}>{item.asset.source_url}</p>
								<p class="text-xs">
									<span class="uppercase">{item.asset.platform}</span>
									· {item.asset.retrieval_status}
									{#if item.asset.irrelevant} · irrelevant{/if}
									{#if item.asset.group_name} · {item.asset.group_name}{/if}
								</p>
							</div>
						</article>
					{/if}
				{/snippet}
			</VirtualGrid>
		{/if}
		{#if loading}
			<p class="mt-2 text-xs text-[#7b8794]">Loading…</p>
		{/if}
	</div>
	{/if}
{/if}

{#if confirmFinish}
	<div class="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4">
		<div class="pixel-panel relative z-10 w-full max-w-sm p-5" role="dialog" tabindex="-1" aria-label="Finish session">
			<h2 class="text-base font-semibold">Delete this session?</h2>
			<p class="mt-2 text-sm text-[#5c6b7a]">Temporary files and grouping data are removed. This cannot be undone.</p>
			<div class="mt-4 flex justify-end gap-2">
				<button class="pixel-button" type="button" onclick={() => (confirmFinish = false)}>Cancel</button>
				<button class="pixel-button pixel-button-danger" type="button" onclick={() => void finish()}>Delete session</button>
			</div>
		</div>
	</div>
{/if}

{#if menu}
	<div bind:this={menuEl} class="pixel-menu fixed z-30 w-52 text-sm" style:left="{menu.x}px" style:top="{menu.y}px" role="menu" tabindex="-1" onclick={(event) => event.stopPropagation()} onkeydown={(event) => event.stopPropagation()}>
		{#if menu.asset.group_id}
			<button type="button" onclick={() => menu && void onRemove(menu.asset)}>Remove from group</button>
		{/if}
		<button type="button" onclick={() => { moveTarget = menu?.asset ?? null; menu = null; void ensureGroups(); }}>Move to group</button>
		{#if menu.asset.irrelevant}
			<button type="button" onclick={() => menu && void onRestore(menu.asset)}>Restore</button>
		{:else}
			<button type="button" onclick={() => menu && void onIrrelevant(menu.asset)}>Mark irrelevant</button>
		{/if}
	</div>
{/if}

{#if moveTarget}
	<div class="fixed inset-0 z-40 grid place-items-center bg-black/50 p-4">
		<button class="absolute inset-0" type="button" aria-label="Close" onclick={() => (moveTarget = null)}></button>
		<div class="pixel-panel relative z-10 max-h-[70vh] w-full max-w-md overflow-auto p-4" role="dialog" tabindex="-1" aria-label="Move to group">
			<h2 class="text-base font-semibold">Move to group</h2>
			<div class="mt-3 space-y-1">
				{#each groups as group}
					<button class="block w-full px-3 py-2 text-left text-sm hover:bg-[#e7d7a4]" type="button" onclick={() => moveTarget && void onMove(moveTarget, group.id)}>
						{group.name} <span class="text-[#7b8794]">({group.asset_count})</span>
					</button>
				{/each}
			</div>
			<form
				class="mt-3 flex gap-2"
				onsubmit={(event) => {
					event.preventDefault();
					if (moveTarget) void onCreateAndMove(moveTarget);
				}}
			>
				<input bind:value={newGroupName} class="pixel-field flex-1" placeholder="New group name" />
				<button class="pixel-button pixel-button-primary" type="submit">Move</button>
			</form>
		</div>
	</div>
{/if}

{#if openGroup}
	<div class="fixed inset-0 z-20 flex justify-end bg-black/50">
		<button class="absolute inset-0" type="button" aria-label="Close group" onclick={() => (openGroup = null)}></button>
		<div class="pixel-panel relative z-10 h-full w-full max-w-3xl overflow-auto p-4 shadow-none" role="dialog" tabindex="-1" aria-label={openGroup.name}>
			<div class="flex items-center justify-between gap-3">
				<h2 class="text-lg font-semibold">{openGroup.name}</h2>
				<button class="text-sm text-[#5c6b7a]" type="button" onclick={() => (openGroup = null)}>Close</button>
			</div>
			<p class="mt-1 text-xs text-[#7b8794]">Drag a card onto a group chip, or right-click for more actions.</p>
			<div class="mt-3 flex gap-2 overflow-auto pb-2">
				{#each groups as group}
					<button
						class="pixel-button shrink-0"
						type="button"
						ondragover={(event) => event.preventDefault()}
						ondrop={(event) => void onDropGroup(event, group.id)}
					>
						{group.name}
					</button>
				{/each}
			</div>
			<div class="mt-3">
				<VirtualGrid items={members} onNearEnd={() => memberCursor && !membersLoading && void loadMembers(false)}>
					{#snippet children(asset)}
						<article
							class="pixel-panel overflow-hidden"
							draggable="true"
							ondragstart={(event) => onDragStart(event, asset.id)}
							oncontextmenu={(event) => openMenu(event, asset)}
						>
							<Thumb url={asset.thumbnail_url} missing={asset.retrieval_status === 'OK' ? 'Empty' : '?'} faulty={asset.faulty} />
							<p class="truncate px-2 py-2 text-xs" title={asset.source_url}>{asset.source_url}</p>
						</article>
					{/snippet}
				</VirtualGrid>
			</div>
		</div>
	</div>
{/if}
