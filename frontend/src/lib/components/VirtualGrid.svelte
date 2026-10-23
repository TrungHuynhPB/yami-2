<script lang="ts" generics="T">
	import { createVirtualizer } from '@tanstack/svelte-virtual';
	import { get } from 'svelte/store';
	import type { Snippet } from 'svelte';

	let {
		items,
		estimate = 236,
		columns: fixedColumns,
		onNearEnd,
		children,
		heightClass = 'h-[68vh]'
	}: {
		items: T[];
		estimate?: number;
		columns?: number;
		onNearEnd?: () => void;
		children: Snippet<[T]>;
		heightClass?: string;
	} = $props();

	let scrollEl = $state<HTMLDivElement | null>(null);
	let width = $state(960);
	const columns = $derived(
		fixedColumns && fixedColumns > 0
			? fixedColumns
			: width >= 1200
				? 5
				: width >= 960
					? 4
					: width >= 680
						? 3
						: width >= 460
							? 2
							: 1
	);
	const rowCount = $derived(Math.ceil(items.length / columns));

	const virtualizer = createVirtualizer<HTMLDivElement, HTMLDivElement>({
		count: 0,
		getScrollElement: () => scrollEl,
		estimateSize: () => estimate,
		overscan: 4
	});

	$effect(() => {
		if (!scrollEl) return;
		const observer = new ResizeObserver(() => {
			width = scrollEl?.clientWidth ?? width;
		});
		observer.observe(scrollEl);
		width = scrollEl.clientWidth;
		return () => observer.disconnect();
	});

	$effect(() => {
		const rows = rowCount;
		const element = scrollEl;
		const size = estimate;
		get(virtualizer).setOptions({
			count: rows,
			getScrollElement: () => element,
			estimateSize: () => size,
			overscan: 4
		});
	});

	$effect(() => {
		const rows = rowCount;
		const notify = onNearEnd;
		const unsubscribe = virtualizer.subscribe((instance) => {
			const visible = instance.getVirtualItems();
			const last = visible[visible.length - 1];
			if (last && rows > 0 && last.index >= rows - 2) notify?.();
		});
		return unsubscribe;
	});
</script>

<div bind:this={scrollEl} class="{heightClass} overflow-auto pr-1">
	<div class="relative w-full" style:height="{$virtualizer.getTotalSize()}px">
		{#each $virtualizer.getVirtualItems() as row (row.index)}
			<div
				class="absolute left-0 top-0 grid w-full gap-3"
				style:height="{row.size}px"
				style:transform="translateY({row.start}px)"
				style:grid-template-columns="repeat({columns}, minmax(0, 1fr))"
			>
				{#each Array.from({ length: columns }) as _, column (column)}
					{@const item = items[row.index * columns + column]}
					{#if item}
						<div>
							{@render children(item)}
						</div>
					{/if}
				{/each}
			</div>
		{/each}
	</div>
</div>
