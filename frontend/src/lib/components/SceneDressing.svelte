<script lang="ts">
	import { onMount } from 'svelte';

	const backdropFiles = import.meta.glob('../../../assets/background*.{png,jpg,jpeg}', {
		eager: true,
		import: 'default'
	}) as Record<string, string>;

	const backdrops = Object.entries(backdropFiles).map(([path, url]) => ({
		url,
		repeat: /[/\\]background_grass\./i.test(path)
	}));

	let backdrop = $state<(typeof backdrops)[number] | null>(null);

	onMount(() => {
		backdrop = backdrops[Math.floor(Math.random() * backdrops.length)] ?? null;
	});
</script>

{#if backdrop}
	<div
		class="scene-layer"
		style:background-image="url('{backdrop.url}')"
		style:background-repeat={backdrop.repeat ? 'repeat' : 'no-repeat'}
		style:background-size={backdrop.repeat ? 'auto' : '100% 100%'}
	></div>
{/if}
