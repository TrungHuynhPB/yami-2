<script lang="ts">
	import { goto } from '$app/navigation';
	import { ApiError, createSession, previewHeaders } from '$lib/api';

	let dragging = $state(false);
	let busy = $state(false);
	let reading = $state(false);
	let error = $state('');
	let fileInput = $state<HTMLInputElement | null>(null);
	let chosen = $state<File | null>(null);
	let headers = $state<string[]>([]);
	let urlColumn = $state('');
	let brandColumn = $state('');

	let resumes = $state(false);

	function accepted(file: File) {
		const name = file.name.toLowerCase();
		return name.endsWith('.csv') || name.endsWith('.xlsx') || name.endsWith('.xlsm') || name.endsWith('.json');
	}

	async function choose(file: File | undefined) {
		if (!file || busy || reading) return;
		if (!accepted(file)) {
			error = 'Upload a .csv, .xlsx, or .json file.';
			return;
		}
		reading = true;
		error = '';
		chosen = file;
		headers = [];
		resumes = false;
		try {
			const preview = await previewHeaders(file);
			headers = preview.headers;
			resumes = preview.resumes;
			urlColumn = preview.url_column ?? preview.headers[0] ?? '';
			brandColumn = preview.brand_column ?? '';
			if (preview.headers.length === 0) await start(file);
		} catch (reason) {
			chosen = null;
			error = reason instanceof ApiError ? reason.message : 'Could not read the spreadsheet';
		} finally {
			reading = false;
		}
	}

	async function start(file = chosen) {
		if (!file || busy) return;
		if (headers.length > 0 && !urlColumn) {
			error = 'Choose the URL column.';
			return;
		}
		if (brandColumn && brandColumn === urlColumn) {
			error = 'Choose different URL and brand columns.';
			return;
		}
		busy = true;
		error = '';
		try {
			const session = await createSession(file, {
				urlColumn: headers.length ? urlColumn : undefined,
				brandColumn: headers.length ? brandColumn : undefined
			});
			await goto(`/session/${session.id}`);
		} catch (reason) {
			error = reason instanceof ApiError ? reason.message : 'Upload failed';
		} finally {
			busy = false;
		}
	}

	function onDrop(event: DragEvent) {
		event.preventDefault();
		dragging = false;
		void choose(event.dataTransfer?.files[0]);
	}
</script>

<section class="mx-auto max-w-2xl">
	<img src="/whitelogo.png" alt="YAMI" width="1024" height="1024" class="mx-auto w-56" />
	<h1 class="mt-4 text-2xl font-bold uppercase tracking-wide">Review media creatives</h1>
	<p class="mt-2 text-sm leading-6 text-[#c8d4e4]">
		Upload a spreadsheet of public media URLs. Yami fetches a thumbnail and groups lookalikes while this page stays open. Reloading or leaving stops that session and deletes its files. A temporary cache can reuse the same URL later.
	</p>

	<div
		class="pixel-panel mt-6 border-dashed px-6 py-16 text-center {dragging ? 'bg-[#e7d7a4]' : ''}"
		role="region"
		aria-label="Upload spreadsheet"
		ondragover={(event) => {
			event.preventDefault();
			dragging = true;
		}}
		ondragleave={() => (dragging = false)}
		ondrop={onDrop}
	>
		<p class="text-sm font-bold uppercase">Drop a CSV, XLSX, or JSON here</p>
		<p class="mt-1 text-xs text-[#5c5346]">Up to 30,000 URLs. Defaults: CREATIVE_URL_SUPPLIER and BRAND.</p>
		<button
			class="pixel-button pixel-button-primary mt-5"
			type="button"
			disabled={busy || reading}
			onclick={() => fileInput?.click()}
		>
			{reading ? 'Reading columns…' : busy ? 'Uploading…' : 'Choose file'}
		</button>
		<input
			bind:this={fileInput}
			class="hidden"
			type="file"
			accept=".csv,.xlsx,.xlsm,.json,text/csv,application/json,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
			onchange={(event) => {
				void choose(event.currentTarget.files?.[0]);
				event.currentTarget.value = '';
			}}
		/>
	</div>

	{#if chosen && headers.length > 0}
		<form
			class="pixel-panel mt-4 p-4"
			onsubmit={(event) => {
				event.preventDefault();
				void start();
			}}
		>
			<p class="text-sm font-medium">{chosen.name}</p>
			<label class="mt-4 block text-xs font-bold uppercase tracking-wide" for="url-column">URL column</label>
			<select id="url-column" bind:value={urlColumn} class="pixel-field mt-1 w-full">
				{#each headers as header}
					<option value={header}>{header}</option>
				{/each}
			</select>
			<label class="mt-4 block text-xs font-bold uppercase tracking-wide" for="brand-column">Brand column</label>
			<select id="brand-column" bind:value={brandColumn} class="pixel-field mt-1 w-full">
				<option value="">All brands together</option>
				{#each headers as header}
					<option value={header}>{header}</option>
				{/each}
			</select>
			<p class="mt-2 text-xs text-[#5c5346]">pHash and dHash only group creatives that share the selected brand.</p>
			{#if resumes}
				<p class="mt-2 text-xs font-bold uppercase text-[#3d6b2f]">Saved groups in this file will be restored.</p>
			{/if}
			<button class="pixel-button pixel-button-primary mt-4" type="submit" disabled={busy}>
				{busy ? 'Uploading…' : 'Start review'}
			</button>
		</form>
	{/if}

	{#if error}
		<p class="mt-4 text-sm text-[#ffb4b4]">{error}</p>
	{/if}

</section>
