<script lang="ts">
	let {
		url,
		missing = '?',
		faulty = false,
		compact = false,
		square = false,
		fit = 'cover'
	}: {
		url: string | null;
		missing?: string;
		faulty?: boolean;
		compact?: boolean;
		square?: boolean;
		fit?: 'cover' | 'contain';
	} = $props();

	let failed = $state(false);
	let img = $state<HTMLImageElement | null>(null);

	$effect(() => {
		const current = url;
		const node = img;
		failed = false;
		if (!current || !node) return;
		if (node.complete) failed = node.naturalWidth === 0;
	});

	function loaded(event: Event) {
		const node = event.currentTarget;
		if (!(node instanceof HTMLImageElement)) return;
		failed = node.naturalWidth === 0;
	}
</script>

<div class="relative overflow-hidden bg-[#1a1c2c] {square ? 'aspect-square' : 'aspect-[4/3]'}">
	{#if url}
		<img
			bind:this={img}
			src={url}
			alt=""
			draggable="false"
			class="h-full w-full {fit === 'contain' ? 'object-contain' : 'object-cover'} {failed ? 'invisible' : ''}"
			onload={loaded}
			onerror={() => (failed = true)}
		/>
	{/if}
	{#if !url || failed}
		<div class="absolute inset-0 grid place-items-center text-3xl font-medium text-[#f3e6c4]">{missing}</div>
	{/if}
	{#if faulty}
		<div class="pointer-events-none absolute inset-0 z-10 grid place-items-center bg-black/50">
			<span class="{compact ? 'text-3xl' : 'text-7xl'} font-black leading-none text-[#ff2a2a]">X</span>
		</div>
	{/if}
</div>
