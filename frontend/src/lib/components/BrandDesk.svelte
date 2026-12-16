<script lang="ts">
	import { onMount } from 'svelte';
	import { applyMoves, getAsset, getBrandBox, mergeGroups, moveAsset, setFaulty } from '$lib/api';
	import { classifyInspectMedia } from '$lib/inspectMedia';
	import { placeAtCursor, positionFlyout, readMenuFit } from '$lib/menuPlace';
	import type { AssetCard, AssetDetail, BrandChip, MoveOp, StackCard } from '$lib/types';
	import Thumb from './Thumb.svelte';
	import VirtualGrid from './VirtualGrid.svelte';

	type MenuAnchor = { anchorX: number; anchorY: number; x: number; y: number };

	type DeskMenu =
		| ({ kind: 'loose'; asset: AssetCard } & MenuAnchor)
		| ({ kind: 'member'; asset: AssetCard; stackId: string } & MenuAnchor)
		| ({ kind: 'stack'; stack: StackCard } & MenuAnchor);

	type DeskLayout = 'grid' | 'onet';

	type DragToken = { kind: 'asset'; assetId: string } | { kind: 'stack'; stackId: string };

	type PointerDrag = {
		id: number;
		token: DragToken;
		x: number;
		y: number;
		moved: boolean;
	};

	const LEAD_COLUMNS = [
		'creative_landingpage_url',
		'advertiser_name',
		'brand',
		'creative_campaign_name',
		'platform',
		'social_headline_text',
		'social_description',
		'social_campaign_text',
		'creative_video_title',
		'social_page_name',
		'creative_url_supplier'
	];

	let { sessionId, urlColumn = null }: { sessionId: string; urlColumn?: string | null } = $props();

	let brand = $state('');
	let brands = $state<BrandChip[]>([]);
	let stacks = $state<StackCard[]>([]);
	let loose = $state<AssetCard[]>([]);
	let expandedId = $state<string | null>(null);
	let loading = $state(true);
	let error = $state('');
	let notice = $state('');
	let drag = $state<DragToken | null>(null);
	let hover = $state<string | null>(null);
	let menu = $state<DeskMenu | null>(null);
	let menuEl = $state<HTMLDivElement | null>(null);
	let groupFilter = $state('');
	let inspect = $state<AssetDetail | null>(null);
	let inspectError = $state('');
	let width = $state(960);
	let root = $state<HTMLDivElement | null>(null);
	let ghostEl = $state<HTMLDivElement | null>(null);
	let layout = $state<DeskLayout>('grid');

	let suppressClick = false;
	let openTimer: ReturnType<typeof setTimeout> | undefined;
	let pendingStack = '';
	let pending: MoveOp[] = [];
	let flushTimer: ReturnType<typeof setTimeout> | undefined;
	let loadToken = 0;
	let pointer: PointerDrag | null = null;
	let point = { x: 0, y: 0 };
	let frame = 0;

	const sideBySide = $derived(width >= 900);
	const areaWidth = $derived(layout === 'grid' && sideBySide ? Math.max(0, width - 320) : width);
	const columns = $derived.by(() => {
		if (areaWidth >= 900) return 5;
		if (areaWidth >= 640) return 3;
		if (areaWidth >= 420) return 2;
		return 1;
	});
	const onetColumns = $derived(Math.max(4, Math.floor(Math.max(width, 320) / 84)));
	const brandIndex = $derived(Math.max(0, brands.findIndex((item) => item.name === brand)));
	const imageCount = $derived(stacks.reduce((sum, stack) => sum + stack.members.length, 0) + loose.length);
	const rows = $derived.by(() => {
		const grouped: StackCard[][] = [];
		for (let index = 0; index < stacks.length; index += columns) grouped.push(stacks.slice(index, index + columns));
		return grouped;
	});
	const otherBrands = $derived(brands.filter((item) => item.name !== brand));
	const groupChoices = $derived.by(() => {
		if (!menu) return [];
		const current = menu.kind === 'member' ? menu.stackId : menu.kind === 'stack' ? menu.stack.id : '';
		const query = groupFilter.trim().toLowerCase();
		return stacks.filter((stack) => stack.id !== current && (!query || stack.name.toLowerCase().includes(query)));
	});
	const urlFieldLabel = $derived(urlColumn?.trim() || 'URL');
	const inspectRows = $derived(
		inspect
			? orderedColumns(inspect.source_columns).filter(([name]) => !urlColumn || columnKey(name) !== columnKey(urlColumn))
			: []
	);
	const inspectPreview = $derived(inspect ? classifyInspectMedia(inspect.source_url) : null);
	const tiktokEmbedKey = $derived(inspectPreview?.kind === 'tiktok' ? `${inspectPreview.id}:${inspectPreview.cite}` : '');
	const openStack = $derived(stacks.find((stack) => stack.id === expandedId) ?? null);
	const ghostLabel = $derived.by(() => {
		if (!drag) return '';
		if (drag.kind === 'stack') return stacks.find((stack) => stack.id === drag.stackId)?.name ?? 'Group';
		return 'Image';
	});

	onMount(() => {
		const storedLayout = sessionStorage.getItem(`yami-layout:${sessionId}`);
		if (storedLayout === 'grid' || storedLayout === 'onet') layout = storedLayout;
		const stored = sessionStorage.getItem(`yami-brand:${sessionId}`);
		void load(stored);
		const closeMenu = () => (menu = null);
		window.addEventListener('click', closeMenu);
		return () => {
			window.removeEventListener('click', closeMenu);
			if (flushTimer) clearTimeout(flushTimer);
			if (openTimer) clearTimeout(openTimer);
			cancelPointer();
			void flush();
		};
	});

	$effect(() => {
		const element = root;
		if (!element) return;
		const observer = new ResizeObserver(() => {
			width = element.clientWidth;
		});
		observer.observe(element);
		width = element.clientWidth;
		return () => observer.disconnect();
	});

	$effect(() => {
		const fitted = readMenuFit(menuEl, menu);
		if (!fitted || !menu) return;
		menu.x = fitted.x;
		menu.y = fitted.y;
	});

	$effect(() => {
		if (!tiktokEmbedKey) return;
		document.querySelectorAll('script[src="https://www.tiktok.com/embed.js"]').forEach((node) => node.remove());
		const script = document.createElement('script');
		script.async = true;
		script.src = 'https://www.tiktok.com/embed.js';
		script.onerror = () => {
			const fallback = document.createElement('script');
			fallback.src = 'https://iframely.net/files/tiktok-embed.js';
			document.body.appendChild(fallback);
		};
		document.body.appendChild(script);
		return () => script.remove();
	});

	function columnKey(name: string) {
		return name.trim().toLowerCase().replace(/[\s-]+/g, '_');
	}

	function orderedColumns(columns: Record<string, string>): [string, string][] {
		const entries = Object.entries(columns);
		const used = new Set<string>();
		const lead: [string, string][] = [];
		for (const key of LEAD_COLUMNS) {
			const found = entries.find(([name]) => columnKey(name) === key);
			if (!found) continue;
			lead.push(found);
			used.add(found[0]);
		}
		const rest = entries.filter(([name]) => !used.has(name)).sort((left, right) => left[0].localeCompare(right[0]));
		return [...lead, ...rest];
	}

	function isLink(value: string) {
		return /^https?:\/\//i.test(value);
	}

	function chooseLayout(next: DeskLayout) {
		if (next === layout) return;
		cancelPointer();
		layout = next;
		sessionStorage.setItem(`yami-layout:${sessionId}`, next);
	}

	async function load(nextBrand: string | null) {
		const token = ++loadToken;
		loading = true;
		error = '';
		try {
			const box = await getBrandBox(sessionId, nextBrand);
			if (token !== loadToken) return;
			brand = box.brand;
			brands = box.brands;
			stacks = box.stacks;
			loose = box.loose;
			sessionStorage.setItem(`yami-brand:${sessionId}`, box.brand);
			if (expandedId && !box.stacks.some((stack) => stack.id === expandedId)) expandedId = null;
		} catch (reason) {
			if (token !== loadToken) return;
			error = reason instanceof Error ? reason.message : 'Could not load this brand';
		} finally {
			if (token === loadToken) loading = false;
		}
	}

	function queue(op: MoveOp) {
		pending = [...pending.filter((item) => item.asset_id !== op.asset_id), op];
		notice = 'Saving…';
		if (flushTimer) clearTimeout(flushTimer);
		flushTimer = setTimeout(() => void flush(), 1000);
	}

	async function flush(): Promise<boolean> {
		if (flushTimer) clearTimeout(flushTimer);
		flushTimer = undefined;
		if (pending.length === 0) return true;
		const batch = pending;
		pending = [];
		try {
			for (let start = 0; start < batch.length; start += 500) {
				await applyMoves(sessionId, batch.slice(start, start + 500));
			}
			notice = '';
			return true;
		} catch (reason) {
			notice = '';
			error = reason instanceof Error ? reason.message : 'Could not save the move';
			await load(brand);
			return false;
		}
	}

	function take(assetId: string): AssetCard | null {
		for (const stack of stacks) {
			const asset = stack.members.find((item) => item.id === assetId);
			if (!asset) continue;
			const members = stack.members.filter((item) => item.id !== assetId);
			stacks = stacks
				.map((item) =>
					item.id === stack.id
						? {
								...item,
								members,
								asset_count: members.length,
								representative_asset_id: members[0]?.id ?? null,
								thumbnail_url: members[0]?.thumbnail_url ?? null
							}
						: item
				)
				.filter((item) => item.members.length > 0);
			if (expandedId === stack.id && members.length === 0) expandedId = null;
			return asset;
		}
		const asset = loose.find((item) => item.id === assetId);
		if (!asset) return null;
		loose = loose.filter((item) => item.id !== assetId);
		return asset;
	}

	function moveAssetLocal(assetId: string, targetId: string) {
		if (stacks.some((stack) => stack.id === targetId && stack.members.some((item) => item.id === assetId))) return;
		const asset = take(assetId);
		if (!asset) return;
		stacks = stacks.map((stack) => {
			if (stack.id !== targetId) return stack;
			const members = [...stack.members, asset];
			return {
				...stack,
				members,
				asset_count: members.length,
				representative_asset_id: stack.representative_asset_id ?? asset.id,
				thumbnail_url: stack.thumbnail_url ?? asset.thumbnail_url
			};
		});
		queue({ asset_id: assetId, group_id: targetId });
	}

	function releaseAsset(assetId: string) {
		if (loose.some((item) => item.id === assetId)) return;
		const asset = take(assetId);
		if (!asset) return;
		loose = [...loose, asset];
		queue({ asset_id: assetId });
	}

	function shiftBrandCounts(from: string, to: string, assets: number, groups: number) {
		brands = brands.map((chip) => {
			if (chip.name === from) {
				return {
					...chip,
					asset_count: Math.max(0, chip.asset_count - assets),
					group_count: Math.max(0, chip.group_count - groups)
				};
			}
			if (chip.name === to) {
				return { ...chip, asset_count: chip.asset_count + assets, group_count: chip.group_count + groups };
			}
			return chip;
		});
	}

	function moveToBrand(asset: AssetCard, nextBrand: string) {
		menu = null;
		if (nextBrand === brand) return;
		if (!take(asset.id)) return;
		shiftBrandCounts(brand, nextBrand, 1, 0);
		queue({ asset_id: asset.id, brand: nextBrand });
	}

	function moveStackToBrand(stack: StackCard, nextBrand: string) {
		menu = null;
		if (nextBrand === brand) return;
		const members = [...stack.members];
		stacks = stacks.filter((item) => item.id !== stack.id);
		if (expandedId === stack.id) expandedId = null;
		shiftBrandCounts(brand, nextBrand, members.length, 1);
		for (const member of members) queue({ asset_id: member.id, brand: nextBrand, group_id: stack.id });
	}

	function chooseBrand(nextBrand: string) {
		if (!menu) return;
		if (menu.kind === 'stack') moveStackToBrand(menu.stack, nextBrand);
		else moveToBrand(menu.asset, nextBrand);
	}

	function paintFaulty(assetId: string, faulty: boolean) {
		const paint = (asset: AssetCard) => (asset.id === assetId ? { ...asset, faulty } : asset);
		stacks = stacks.map((stack) => ({ ...stack, members: stack.members.map(paint) }));
		loose = loose.map(paint);
		if (inspect?.id === assetId) inspect = { ...inspect, faulty };
	}

	async function markFault(asset: AssetCard) {
		const next = !asset.faulty;
		menu = null;
		paintFaulty(asset.id, next);
		try {
			await setFaulty(sessionId, asset.id, next);
		} catch (reason) {
			paintFaulty(asset.id, asset.faulty);
			error = reason instanceof Error ? reason.message : 'Could not update the faulty mark';
		}
	}

	function nextStackName() {
		const label = brand.trim();
		const branded = label !== '' && label !== 'All' && label !== 'No brand';
		if (branded) {
			const prefix = `${label} · `;
			let highest = 0;
			for (const stack of stacks) {
				if (!stack.name.startsWith(prefix)) continue;
				const suffix = stack.name.slice(prefix.length).trim();
				if (/^\d+$/.test(suffix)) highest = Math.max(highest, Number(suffix));
			}
			const suffix = ` · ${highest + 1}`;
			return `${label.slice(0, Math.max(1, 120 - suffix.length))}${suffix}`;
		}
		let highest = 0;
		for (const stack of stacks) {
			const match = /^Group (\d+)$/.exec(stack.name);
			if (match) highest = Math.max(highest, Number(match[1]));
		}
		return `Group ${highest + 1}`;
	}

	function shiftGroupCount(delta: number) {
		brands = brands.map((chip) =>
			chip.name === brand ? { ...chip, group_count: Math.max(0, chip.group_count + delta) } : chip
		);
	}

	async function createGroupFromAsset(assetId: string) {
		const host = stacks.find((stack) => stack.members.some((asset) => asset.id === assetId));
		if (host && host.members.length === 1) return;
		pending = pending.filter((item) => item.asset_id !== assetId);
		const empties = Boolean(host && host.members.length === 1);
		const asset = take(assetId);
		if (!asset) return;
		const name = nextStackName();
		const tempId = `new:${asset.id}`;
		stacks = [
			...stacks,
			{
				id: tempId,
				name,
				asset_count: 1,
				representative_asset_id: asset.id,
				thumbnail_url: asset.thumbnail_url,
				created_by: 'user',
				members: [{ ...asset, group_id: tempId, group_name: name }]
			}
		];
		shiftGroupCount(1 - (empties ? 1 : 0));
		try {
			const saved = await moveAsset(sessionId, asset.id, { new_group_name: name });
			if (!saved.group_id) throw new Error('Could not create a group');
			const groupId = saved.group_id;
			const groupName = saved.group_name ?? name;
			stacks = stacks.map((stack) =>
				stack.id === tempId
					? {
							...stack,
							id: groupId,
							name: groupName,
							members: [{ ...asset, group_id: groupId, group_name: groupName }]
						}
					: stack
			);
			if (expandedId === tempId) expandedId = groupId;
		} catch (reason) {
			stacks = stacks.filter((stack) => stack.id !== tempId);
			if (host) {
				const current = stacks.find((stack) => stack.id === host.id);
				stacks = current
					? stacks.map((stack) =>
							stack.id === host.id
								? { ...stack, members: [...stack.members, asset], asset_count: stack.asset_count + 1 }
								: stack
						)
					: [...stacks, host];
			} else {
				loose = [...loose, asset];
			}
			shiftGroupCount(-1 + (empties ? 1 : 0));
			error = reason instanceof Error ? reason.message : 'Could not create a group';
		}
	}

	async function pairLoose(sourceId: string, targetId: string) {
		if (sourceId === targetId) return;
		if (!loose.some((item) => item.id === targetId)) return;
		await createGroupFromAsset(targetId);
		const stack = stacks.find((item) => item.members.some((asset) => asset.id === targetId));
		if (!stack || stack.id.startsWith('new:')) return;
		moveAssetLocal(sourceId, stack.id);
	}

	async function mergeStack(sourceId: string, targetId: string) {
		if (!sourceId || sourceId === targetId) return;
		if (sourceId.startsWith('new:') || targetId.startsWith('new:')) {
			const source = stacks.find((stack) => stack.id === sourceId);
			if (!source) return;
			for (const member of [...source.members]) moveAssetLocal(member.id, targetId);
			return;
		}
		const saved = await flush();
		if (!saved) return;
		const source = stacks.find((stack) => stack.id === sourceId);
		const target = stacks.find((stack) => stack.id === targetId);
		if (!source || !target) return;
		const members = source.members.map((asset) => ({ ...asset, group_id: targetId, group_name: target.name }));
		stacks = stacks
			.filter((stack) => stack.id !== sourceId)
			.map((stack) =>
				stack.id === targetId
					? {
							...stack,
							members: [...stack.members, ...members],
							asset_count: stack.asset_count + members.length,
							representative_asset_id: stack.representative_asset_id ?? members[0]?.id ?? null,
							thumbnail_url: stack.thumbnail_url ?? members[0]?.thumbnail_url ?? null
						}
					: stack
			);
		if (expandedId === sourceId) expandedId = targetId;
		shiftGroupCount(-1);
		notice = 'Saving…';
		try {
			await mergeGroups(sessionId, sourceId, targetId);
			notice = '';
		} catch (reason) {
			notice = '';
			error = reason instanceof Error ? reason.message : 'Could not merge groups';
			await load(brand);
		}
	}

	async function openInspect(asset: AssetCard) {
		menu = null;
		inspectError = '';
		inspect = {
			id: asset.id,
			source_url: asset.source_url,
			thumbnail_url: asset.thumbnail_url,
			row_index: asset.row_index,
			faulty: asset.faulty,
			source_columns: {}
		};
		try {
			inspect = await getAsset(sessionId, asset.id);
		} catch (reason) {
			inspectError = reason instanceof Error ? reason.message : 'Could not load this creative';
		}
	}

	function stackHot(id: string) {
		if (!drag || hover !== `stack:${id}`) return false;
		return !(drag.kind === 'stack' && drag.stackId === id);
	}

	function islandHot(id: string) {
		return hover === `island:${id}` && drag?.kind === 'asset';
	}

	function beginPointer(event: PointerEvent, token: DragToken) {
		if (event.button !== 0) return;
		cancelPointer();
		pointer = { id: event.pointerId, token, x: event.clientX, y: event.clientY, moved: false };
		window.addEventListener('pointermove', movePointer);
		window.addEventListener('pointerup', endPointer);
		window.addEventListener('pointercancel', endPointer);
	}

	function movePointer(event: PointerEvent) {
		if (!pointer || event.pointerId !== pointer.id) return;
		const dx = event.clientX - pointer.x;
		const dy = event.clientY - pointer.y;
		if (!pointer.moved && dx * dx + dy * dy < 25) return;
		if (!pointer.moved && pointer.token.kind === 'stack') suppressClick = true;
		pointer.moved = true;
		event.preventDefault();
		point = { x: event.clientX, y: event.clientY };
		if (frame) return;
		frame = requestAnimationFrame(paintDrag);
	}

	function paintDrag() {
		frame = 0;
		if (!pointer?.moved) return;
		if (!drag) drag = pointer.token;
		const hit = document.elementFromPoint(point.x, point.y);
		const next = hit instanceof Element ? (hit.closest('[data-drop]')?.getAttribute('data-drop') ?? null) : null;
		if (next !== hover) hover = next;
		if (ghostEl) {
			ghostEl.style.left = `${point.x + 12}px`;
			ghostEl.style.top = `${point.y + 12}px`;
		}
	}

	function clearPointer() {
		window.removeEventListener('pointermove', movePointer);
		window.removeEventListener('pointerup', endPointer);
		window.removeEventListener('pointercancel', endPointer);
		if (frame) cancelAnimationFrame(frame);
		frame = 0;
		pointer = null;
		drag = null;
		hover = null;
	}

	function cancelPointer() {
		clearPointer();
	}

	function endPointer(event: PointerEvent) {
		if (!pointer || event.pointerId !== pointer.id) return;
		const token = pointer.token;
		const moved = pointer.moved;
		const target = hover;
		clearPointer();
		if (!moved) return;
		setTimeout(() => {
			suppressClick = false;
		}, 0);
		if (target) void dropOn(token, target);
	}

	async function dropOn(token: DragToken, target: string) {
		if (token.kind === 'stack') {
			if (!target.startsWith('stack:')) return;
			const targetId = target.slice('stack:'.length);
			if (targetId !== token.stackId) await mergeStack(token.stackId, targetId);
			return;
		}
		if (target.startsWith('stack:')) {
			moveAssetLocal(token.assetId, target.slice('stack:'.length));
			return;
		}
		if (target === 'loose') {
			releaseAsset(token.assetId);
			return;
		}
		if (target === 'new') {
			void createGroupFromAsset(token.assetId);
			return;
		}
		if (target.startsWith('island:')) {
			const other = target.slice('island:'.length);
			if (other !== token.assetId) await pairLoose(token.assetId, other);
		}
	}

	async function step(delta: number) {
		if (brands.length === 0) return;
		await flush();
		const next = brands[(brandIndex + delta + brands.length) % brands.length];
		expandedId = null;
		await load(next.name);
	}

	function place(event: MouseEvent) {
		return placeAtCursor(event, 240, 200);
	}

	function openLooseMenu(event: MouseEvent, asset: AssetCard) {
		event.preventDefault();
		event.stopPropagation();
		groupFilter = '';
		menu = { kind: 'loose', ...place(event), asset };
	}

	function openMemberMenu(event: MouseEvent, asset: AssetCard, stackId: string) {
		event.preventDefault();
		event.stopPropagation();
		groupFilter = '';
		menu = { kind: 'member', ...place(event), asset, stackId };
	}

	function openStackMenu(event: MouseEvent, stack: StackCard) {
		event.preventDefault();
		event.stopPropagation();
		suppressClick = true;
		groupFilter = '';
		menu = { kind: 'stack', ...place(event), stack };
	}

	function toggle(stackId: string) {
		if (suppressClick) {
			suppressClick = false;
			return;
		}
		if (openTimer && pendingStack === stackId) return;
		if (openTimer) clearTimeout(openTimer);
		pendingStack = stackId;
		openTimer = setTimeout(() => {
			openTimer = undefined;
			pendingStack = '';
			expandedId = expandedId === stackId ? null : stackId;
		}, 400);
	}

	async function faultStack(stack: StackCard) {
		if (openTimer) {
			clearTimeout(openTimer);
			openTimer = undefined;
			pendingStack = '';
		}
		if (expandedId === stack.id) expandedId = null;
		const members = stack.members;
		if (members.length === 0) return;
		const next = !members.every((asset) => asset.faulty);
		const previous = members.map((asset) => ({ id: asset.id, faulty: asset.faulty }));
		for (const asset of members) paintFaulty(asset.id, next);
		const results = await Promise.allSettled(members.map((asset) => setFaulty(sessionId, asset.id, next)));
		let failed = false;
		results.forEach((result, index) => {
			const prior = previous[index];
			if (!prior || result.status === 'fulfilled') return;
			failed = true;
			paintFaulty(prior.id, prior.faulty);
		});
		if (failed) error = 'Could not update every faulty mark in this group';
	}
</script>

{#snippet memberPanel(open: StackCard)}
	<section class="pixel-panel p-3" data-drop={'stack:' + open.id}>
		<div class="flex items-center justify-between gap-3">
			<h2 class="text-sm font-bold uppercase">{open.name}</h2>
			<button class="pixel-button" type="button" onclick={() => (expandedId = null)}>Close</button>
		</div>
		<p class="mt-1 text-xs text-[#5c5346]">Drag an image onto another group, or onto the open area to start a new group. Double-click a box to mark every image in it.</p>
		<div class="mt-3">
			<VirtualGrid items={open.members} estimate={150} heightClass="h-[420px]">
				{#snippet children(asset)}
					<article
						class="cursor-grab overflow-hidden border-[3px] border-[#1a1c2c] bg-white"
						onpointerdown={(event) => beginPointer(event, { kind: 'asset', assetId: asset.id })}
						oncontextmenu={(event) => openMemberMenu(event, asset, open.id)}
						ondblclick={() => void markFault(asset)}
					>
						<Thumb url={asset.thumbnail_url} missing="Empty" faulty={asset.faulty} />
					</article>
				{/snippet}
			</VirtualGrid>
		</div>
	</section>
{/snippet}

<div bind:this={root} class="mt-5 {drag ? 'select-none' : ''}">
	<div class="flex flex-wrap items-center gap-3">
		<button class="pixel-button" type="button" onclick={() => void step(-1)} disabled={brands.length < 2}>Prev</button>
		<label class="text-sm">
			<span class="sr-only">Brand</span>
			<select
				class="pixel-field"
				value={brand}
				onchange={(event) => {
					const target = event.currentTarget;
					if (!(target instanceof HTMLSelectElement)) return;
					expandedId = null;
					void flush().then(() => load(target.value));
				}}
			>
				{#each brands as chip}
					<option value={chip.name}>{chip.name} ({chip.asset_count})</option>
				{/each}
			</select>
		</label>
		<button class="pixel-button" type="button" onclick={() => void step(1)} disabled={brands.length < 2}>Next</button>
		<p class="text-sm text-[#f3e6c4]">
			Box {brandIndex + 1} / {Math.max(brands.length, 1)}
			· {imageCount} images
			· {stacks.length} groups
			{#if notice}<span class="text-[#f0d060]"> · {notice}</span>{/if}
		</p>
		<div class="ml-auto flex gap-2">
			<button class="pixel-button {layout === 'grid' ? 'pixel-button-on' : ''}" type="button" onclick={() => chooseLayout('grid')}>Grid</button>
			<button class="pixel-button {layout === 'onet' ? 'pixel-button-on' : ''}" type="button" onclick={() => chooseLayout('onet')}>Onet</button>
		</div>
	</div>

	{#if error}
		<p class="mt-3 text-sm text-[#ffb4b4]">{error}</p>
	{/if}

	{#if loading && stacks.length === 0 && loose.length === 0}
		<p class="mt-6 text-sm text-[#f3e6c4]">Loading {brand || 'brand'}…</p>
	{:else if layout === 'grid'}
		<div class="mt-4 {sideBySide ? 'flex items-start gap-4' : ''}">
			<div
				class="min-w-0 flex-1 space-y-4 {sideBySide ? 'min-h-[calc(100vh-8rem)]' : 'min-h-[50vh]'} {hover === 'new' && drag?.kind === 'asset' ? 'bg-[#3d6ea8]/30' : ''}"
				data-drop="new"
			>
				{#each rows as row (row.map((stack) => stack.id).join())}
					<div class="grid gap-4" style:grid-template-columns="repeat({columns}, minmax(0, 1fr))">
						{#each row as stack (stack.id)}
							<button
								class="pixel-box cursor-grab p-2 text-left {stackHot(stack.id) ? 'pixel-box-hot' : ''}"
								type="button"
								data-drop={'stack:' + stack.id}
								onclick={() => toggle(stack.id)}
								ondblclick={() => faultStack(stack)}
								oncontextmenu={(event) => openStackMenu(event, stack)}
								onpointerdown={(event) => beginPointer(event, { kind: 'stack', stackId: stack.id })}
							>
								<div class="relative border-[3px] border-[#1a1c2c] bg-[#1a1c2c]">
									<Thumb url={stack.members[0]?.thumbnail_url ?? stack.thumbnail_url} missing="Empty" faulty={stack.members[0]?.faulty ?? false} />
									<span class="absolute right-1 top-1 z-20 grid h-6 min-w-6 place-items-center border-2 border-[#1a1c2c] bg-[#f3e6c4] px-1 text-xs font-bold text-[#1a1c2c]">{stack.asset_count}</span>
								</div>
								<p class="mt-2 truncate px-1 text-xs font-bold uppercase">{stack.name}</p>
							</button>
						{/each}
					</div>
					{#if row.some((stack) => stack.id === expandedId) && openStack}
						{@render memberPanel(openStack)}
					{/if}
				{/each}
				{#if drag?.kind === 'asset'}
					<p data-drop="new" class="border-4 border-dashed border-[#f0d060] px-3 py-4 text-center text-xs font-bold uppercase text-[#f3e6c4] {hover === 'new' ? 'bg-[#3d6ea8]' : ''}">
						Drop here to make a new group
					</p>
				{/if}
			</div>

			<aside
				class="flex flex-col border-4 border-[#1a1c2c] {sideBySide ? 'sticky top-4 h-[calc(100vh-6rem)] w-72 shrink-0' : 'mt-4 h-80'} {hover === 'loose' ? 'bg-[#3d6ea8]' : 'bg-[#1b2838]'}"
				data-drop="loose"
			>
				<h2 class="shrink-0 px-2 py-2 text-xs font-bold uppercase text-[#f3e6c4]">Not in a group ({loose.length})</h2>
				{#if loose.length === 0}
					<p class="px-3 py-6 text-center text-xs uppercase text-[#f3e6c4]">Drop an image here to take it out of its group</p>
				{:else}
					<div class="min-h-0 flex-1 px-2 pb-2">
						<VirtualGrid items={loose} estimate={110} columns={2} heightClass="h-full">
							{#snippet children(asset)}
								<article
									class="cursor-grab overflow-hidden border-[3px] border-[#1a1c2c] bg-[#f3e6c4]"
									onpointerdown={(event) => beginPointer(event, { kind: 'asset', assetId: asset.id })}
									oncontextmenu={(event) => openLooseMenu(event, asset)}
									ondblclick={() => void markFault(asset)}
								>
									<Thumb url={asset.thumbnail_url} missing="Empty" faulty={asset.faulty} compact />
								</article>
							{/snippet}
						</VirtualGrid>
					</div>
				{/if}
			</aside>
		</div>
	{:else}
		<div class="mt-4 space-y-4">
			<p class="text-xs text-[#f3e6c4]">Drag a group onto another group. Ungrouped images are their own island — drag two together to start a group.</p>
			<section class="min-h-[8rem] {hover === 'new' && drag?.kind === 'asset' ? 'bg-[#3d6ea8]/30' : ''}" data-drop="new">
				{#if stacks.length === 0}
					<p class="text-sm text-[#f3e6c4]">No groups in this brand yet.</p>
				{:else}
					<VirtualGrid items={stacks} estimate={96} columns={onetColumns} heightClass="h-[46vh]">
						{#snippet children(stack)}
							<button
								class="pixel-box w-full cursor-grab p-1 text-left {stackHot(stack.id) ? 'pixel-box-hot' : ''}"
								type="button"
								data-drop={'stack:' + stack.id}
								onclick={() => toggle(stack.id)}
								ondblclick={() => faultStack(stack)}
								oncontextmenu={(event) => openStackMenu(event, stack)}
								onpointerdown={(event) => beginPointer(event, { kind: 'stack', stackId: stack.id })}
							>
								<div class="relative border-[3px] border-[#1a1c2c] bg-[#1a1c2c]">
									<Thumb url={stack.members[0]?.thumbnail_url ?? stack.thumbnail_url} missing="Empty" faulty={stack.members[0]?.faulty ?? false} compact square />
									<span class="absolute right-0.5 top-0.5 z-20 grid h-5 min-w-5 place-items-center border-2 border-[#1a1c2c] bg-[#f3e6c4] px-1 text-[10px] font-bold text-[#1a1c2c]">{stack.asset_count}</span>
								</div>
								<p class="mt-1 truncate text-[10px] font-bold uppercase">{stack.name}</p>
							</button>
						{/snippet}
					</VirtualGrid>
				{/if}
				{#if drag?.kind === 'asset'}
					<p data-drop="new" class="mt-3 border-4 border-dashed border-[#f0d060] px-3 py-3 text-center text-xs font-bold uppercase text-[#f3e6c4] {hover === 'new' ? 'bg-[#3d6ea8]' : ''}">
						Drop here to make a new group
					</p>
				{/if}
			</section>
			{#if openStack}
				{@render memberPanel(openStack)}
			{/if}
			<section
				class="border-4 border-[#1a1c2c] p-2 {hover === 'loose' ? 'bg-[#3d6ea8]' : 'bg-[#1b2838]'}"
				data-drop="loose"
			>
				<h2 class="px-1 py-1 text-xs font-bold uppercase text-[#f3e6c4]">Not in a group ({loose.length})</h2>
				{#if loose.length === 0}
					<p class="px-3 py-8 text-center text-xs uppercase text-[#f3e6c4]">Each image left out of a group shows up here as its own island</p>
				{:else}
					<VirtualGrid items={loose} estimate={84} columns={onetColumns} heightClass="h-[28vh]">
						{#snippet children(asset)}
							<article
								class="cursor-grab border-[3px] border-[#1a1c2c] bg-[#f3e6c4] {islandHot(asset.id) ? 'outline outline-4 outline-[#f0d060]' : ''}"
								data-drop={'island:' + asset.id}
								onpointerdown={(event) => beginPointer(event, { kind: 'asset', assetId: asset.id })}
								oncontextmenu={(event) => openLooseMenu(event, asset)}
								ondblclick={() => void markFault(asset)}
							>
								<Thumb url={asset.thumbnail_url} missing="Empty" faulty={asset.faulty} compact square />
							</article>
						{/snippet}
					</VirtualGrid>
				{/if}
			</section>
		</div>
	{/if}
</div>

<div
	bind:this={ghostEl}
	class="pointer-events-none fixed z-50 border-4 border-[#1a1c2c] bg-[#f0d060] px-2 py-1 text-xs font-bold uppercase text-[#1a1c2c] {drag ? '' : 'hidden'}"
>
	{ghostLabel}
</div>

{#if menu}
	<div
		bind:this={menuEl}
		class="pixel-menu fixed z-40 w-56 text-sm"
		style:left="{menu.x}px"
		style:top="{menu.y}px"
		role="menu"
		tabindex="-1"
		onclick={(event) => event.stopPropagation()}
		onkeydown={(event) => event.stopPropagation()}
	>
		{#if menu.kind !== 'stack'}
			<div class="menu-flyout" onmouseenter={positionFlyout} onfocusin={positionFlyout}>
				<button type="button">Move to group</button>
				<div class="menu-panel">
					<input class="pixel-field m-2 w-[calc(100%-1rem)] shrink-0" placeholder="Filter groups" bind:value={groupFilter} />
					<div class="menu-panel-list">
						{#each groupChoices as stack (stack.id)}
							<button
								type="button"
								onclick={() => {
									if (!menu || menu.kind === 'stack') return;
									moveAssetLocal(menu.asset.id, stack.id);
									menu = null;
								}}
							>
								{stack.name}
								<span class="text-[#5c5346]">({stack.asset_count})</span>
							</button>
						{:else}
							<p class="px-3 py-2 text-[#5c5346]">No other group in this brand.</p>
						{/each}
					</div>
				</div>
			</div>
			<button type="button" onclick={() => menu && menu.kind !== 'stack' && void markFault(menu.asset)}>
				{menu.asset.faulty ? 'Clear faulty' : 'Mark faulty'}
			</button>
			<button type="button" onclick={() => menu && menu.kind !== 'stack' && void openInspect(menu.asset)}>Inspect media</button>
		{/if}
		{#if menu.kind === 'stack'}
			<button
				type="button"
				onclick={() => {
					if (!menu || menu.kind !== 'stack') return;
					const stack = menu.stack;
					menu = null;
					void faultStack(stack);
				}}
			>
				{menu.stack.members.every((asset) => asset.faulty) ? 'Clear faulty' : 'Mark faulty'}
			</button>
			<div class="menu-flyout" onmouseenter={positionFlyout} onfocusin={positionFlyout}>
				<button type="button">Merge into group</button>
				<div class="menu-panel">
					<input class="pixel-field m-2 w-[calc(100%-1rem)] shrink-0" placeholder="Filter groups" bind:value={groupFilter} />
					<div class="menu-panel-list">
						{#each groupChoices as stack (stack.id)}
							<button
								type="button"
								onclick={() => {
									if (!menu || menu.kind !== 'stack') return;
									const sourceId = menu.stack.id;
									menu = null;
									void mergeStack(sourceId, stack.id);
								}}
							>
								{stack.name}
								<span class="text-[#5c5346]">({stack.asset_count})</span>
							</button>
						{:else}
							<p class="px-3 py-2 text-[#5c5346]">No other group in this brand.</p>
						{/each}
					</div>
				</div>
			</div>
		{/if}
		<div class="menu-flyout" onmouseenter={positionFlyout} onfocusin={positionFlyout}>
			<button type="button">Move to brand</button>
			<div class="menu-panel">
				<div class="menu-panel-list">
					{#each otherBrands as chip}
						<button type="button" onclick={() => chooseBrand(chip.name)}>
							{chip.name}
							<span class="text-[#5c5346]">({chip.asset_count})</span>
						</button>
					{:else}
						<p class="px-3 py-2 text-[#5c5346]">No other brand in this file.</p>
					{/each}
				</div>
			</div>
		</div>
	</div>
{/if}

{#if inspect}
	<div class="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4">
		<div class="pixel-panel max-h-[85vh] w-full max-w-3xl overflow-auto p-4" role="dialog" aria-label="Inspect media">
			<div class="flex items-center justify-between gap-3">
				<h2 class="text-sm font-bold uppercase">Inspect media</h2>
				<button class="pixel-button" type="button" onclick={() => (inspect = null)}>Close</button>
			</div>
			<div class="mt-3 border-[3px] border-[#1a1c2c] {inspectPreview?.kind === 'tiktok' ? 'bg-[#fff8e8]' : 'bg-[#1a1c2c]'}">
				{#if inspectPreview?.kind === 'youtube'}
					<iframe
						class="mx-auto aspect-video w-full max-w-[calc(60vh*16/9)] border-0"
						src="https://www.youtube.com/embed/{inspectPreview.id}"
						title="YouTube video"
						allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
						allowfullscreen
						referrerpolicy="strict-origin-when-cross-origin"
					></iframe>
				{:else if inspectPreview?.kind === 'tiktok'}
					{#key tiktokEmbedKey}
						<blockquote
							class="tiktok-embed mx-auto block min-h-[480px]"
							cite={inspectPreview.cite}
							data-video-id={inspectPreview.id}
							data-embed-from="oembed"
							style="max-width:605px; min-width:325px;"
						>
							<section>
								<iframe
									class="mx-auto block aspect-[9/16] w-[min(325px,100%)] border-0"
									src="https://www.tiktok.com/player/v1/{inspectPreview.id}?music_info=1&description=1"
									title="TikTok video"
									allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
									allowfullscreen
								></iframe>
								{#if inspectPreview.username}
									<a
										target="_blank"
										title="@{inspectPreview.username}"
										href="https://www.tiktok.com/@{encodeURIComponent(inspectPreview.username)}?refer=embed"
									>@{inspectPreview.username}</a>
								{/if}
							</section>
						</blockquote>
					{/key}
				{:else if inspectPreview?.kind === 'video'}
					<video
						class="mx-auto block aspect-[3/4] max-h-[70vh] w-full bg-black"
						src={inspect.source_url}
						autoplay
						muted
						controls
						playsinline
						preload="auto"
						referrerpolicy="no-referrer"
					></video>
				{:else}
					<Thumb url={inspect.thumbnail_url} missing="Empty" faulty={inspect.faulty} fit="contain" />
				{/if}
			</div>
			<p class="mt-2 text-xs uppercase">Faulty: {inspect.faulty ? 'yes' : 'no'}</p>
			{#if inspectError}
				<p class="mt-2 text-sm text-[#9b2c2c]">{inspectError}</p>
			{/if}
			<dl class="mt-3 space-y-2 text-xs">
				<div>
					<dt class="text-[10px] font-bold uppercase">{urlFieldLabel}</dt>
					<dd class="break-all">
						{#if isLink(inspect.source_url)}
							<a class="underline" href={inspect.source_url} target="_blank" rel="noopener noreferrer">{inspect.source_url}</a>
						{:else}
							{inspect.source_url || '—'}
						{/if}
					</dd>
				</div>
				{#each inspectRows as [key, value] (key)}
					<div>
						<dt class="text-[10px] font-bold uppercase">{key}</dt>
						<dd class="break-all">
							{#if isLink(value)}
								<a class="underline" href={value} target="_blank" rel="noopener noreferrer">{value}</a>
							{:else}
								{value || '—'}
							{/if}
						</dd>
					</div>
				{/each}
			</dl>
		</div>
	</div>
{/if}
