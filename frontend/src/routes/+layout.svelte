<script lang="ts">
	import '../app.css';
	import SceneDressing from '$lib/components/SceneDressing.svelte';

	let { children } = $props();
	let coffee = $state(false);
	let coffeeRegion = $state<'global' | 'vn'>('global');
</script>

<SceneDressing />

<div class="page-shell min-h-screen">
	<header class="border-b-4 border-[#1a1c2c] bg-[#1b2838]">
		<div class="mx-auto flex max-w-7xl items-center justify-between px-4 py-3">
			<a href="/" class="flex items-center gap-2 text-[#f3e6c4] no-underline">
				<img src="/whitelogo_plain.png" alt="" width="1024" height="621" class="h-9 w-auto" />
				<span class="text-sm font-bold uppercase tracking-widest">Yami</span>
			</a>
			<button class="pixel-button" type="button" onclick={() => (coffee = true)}>Buy Me A Coffee</button>
		</div>
	</header>
	<main class="mx-auto max-w-7xl px-4 py-6">
		{@render children()}
	</main>
</div>

{#if coffee}
	<div class="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4">
		<div class="pixel-panel w-full max-w-md p-4" role="dialog" aria-label="Buy Me A Coffee">
			<div class="flex items-center justify-between gap-3">
				<h2 class="text-sm font-bold uppercase">Buy Me A Coffee</h2>
				<button class="pixel-button" type="button" onclick={() => (coffee = false)}>Close</button>
			</div>
			<p class="mt-2 text-xs">Thank you for supporting YAMI.</p>
			<div class="mt-3 flex gap-2">
				<button class="pixel-button {coffeeRegion === 'global' ? 'pixel-button-on' : ''}" type="button" onclick={() => (coffeeRegion = 'global')}>Global</button>
				<button class="pixel-button {coffeeRegion === 'vn' ? 'pixel-button-on' : ''}" type="button" onclick={() => (coffeeRegion = 'vn')}>Vietnam</button>
			</div>
			<img
				class="mx-auto mt-4 w-full max-w-xs border-[3px] border-[#1a1c2c] bg-white"
				src={coffeeRegion === 'global' ? '/qr_global.jpg' : '/qr.jpg'}
				alt={coffeeRegion === 'global' ? 'Global payment QR code' : 'Vietnam payment QR code'}
			/>
		</div>
	</div>
{/if}
