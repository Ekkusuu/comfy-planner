<script>
  // The list behind a job's "+ LoRA": the Library's LoRAs (known with ComfyUI off too). First the ones the planner would use on
  // this workflow (an approved card of its family), then the others in folded groups. The search looks through all of them;
  // the arrow keys move the choice from the search field too.
  import { onMount, tick } from 'svelte'
  import Icon from './Icon.svelte'
  import LoraRow from './LoraRow.svelte'
  import { live, refreshLoras, cardUsable } from './store.svelte.js'
  import { matchesQuery, searchText } from './loraCatalogue.js'
  import { displayName } from './names.js'

  // family: the workflow's model family (null: not known). taken: LoRAs the job has. value: the chosen file name.
  let { family = null, taken = [], value = $bindable('') } = $props()

  let q = $state('')
  let unfolded = $state({}) // group id -> opened by hand
  let root
  onMount(() => {
    if (!live.loras.length) refreshLoras()
  })

  // The app names LoRA files with forward slashes, ComfyUI on Windows with backslashes: the same file either way.
  const slashed = (name) => name.replaceAll('\\', '/')
  // every file there is to add: the Library's, and any ComfyUI lists that the Library has not seen yet
  const all = $derived.by(() => {
    const seen = new Set(live.loras.map((l) => l.key))
    const unseen = live.options.loras.map(slashed).filter((n) => !seen.has(n)).map((key) => ({ key }))
    const used = new Set(taken.map(slashed))
    return [...live.loras.filter((l) => l.state !== 'removed'), ...unseen]
      .filter((l) => !used.has(l.key))
      .sort((a, b) => displayName(a.key).name.localeCompare(displayName(b.key).name, undefined, { sensitivity: 'base', numeric: true }))
  })
  const otherFamily = (l) => !!l.card && !!family && l.card.family !== family
  const fits = (l) => !!l.card && !otherFamily(l) && cardUsable(l.status)
  const matches = $derived(all.filter((l) => matchesQuery(l.card ? searchText(l) : l.key.toLowerCase(), q)))
  const groups = $derived(
    [
      { id: 'fits', rows: matches.filter(fits), note: (l) => l.card.kind },
      { id: 'unapproved', label: 'Without an approved card', rows: matches.filter((l) => !fits(l) && !otherFamily(l)), note: (l) => (l.card ? 'draft' : 'no card') },
      { id: 'other', label: 'Other families', rows: matches.filter(otherFamily), note: (l) => l.card.family },
    ].map((g) => ({ ...g, open: !g.label || !!q.trim() || !!unfolded[g.id] })),
  )
  const visible = $derived(groups.flatMap((g) => (g.open ? g.rows : [])))
  // the choice is always one of the rows on screen
  $effect(() => {
    if (!visible.some((l) => l.key === value)) value = visible[0]?.key ?? ''
  })

  async function arrows(e) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
    e.preventDefault()
    if (!visible.length) return
    const at = visible.findIndex((l) => l.key === value)
    value = visible[(at + (e.key === 'ArrowDown' ? 1 : visible.length - 1)) % visible.length].key
    await tick()
    root.querySelector('input[type=radio]:checked')?.closest('label').scrollIntoView({ block: 'nearest' })
  }
</script>

<div class="lc" bind:this={root}>
  {#if !all.length}
    <p class="none">{taken.length ? 'No other LoRA to add.' : 'No LoRAs found. Add files to a ComfyUI loras folder, then Rescan in the Library.'}</p>
  {:else}
    <div class="find">
      <Icon name="search" />
      <input class="field" type="search" aria-label="Find a LoRA" placeholder="Find a LoRA" bind:value={q} onkeydown={arrows} autocomplete="off" spellcheck="false" />
    </div>
    <fieldset>
      <legend class="sr">LoRA</legend>
      <div class="list">
        {#if !matches.length}
          <p class="none">No LoRA matches.</p>
        {:else if !groups[0].rows.length && !q.trim()}
          <p class="none">None with an approved card fits this workflow.</p>
        {/if}
        {#each groups as g (g.id)}
          {#if g.rows.length}
            {#if g.label}
              <button type="button" class="group" class:open={g.open} aria-expanded={g.open} disabled={!!q.trim()} onclick={() => (unfolded[g.id] = !unfolded[g.id])}>
                <Icon name="chevron" />{g.label}<span class="n">{g.rows.length}</span>
              </button>
            {/if}
            {#if g.open}
              {#each g.rows as l (l.key)}
                <label class="lora-row" class:on={value === l.key} title={l.key}>
                  <input class="sr" type="radio" name="lora-pick" value={l.key} bind:group={value} />
                  <LoraRow entry={l} note={g.note(l)} />
                </label>
              {/each}
            {/if}
          {/if}
        {/each}
      </div>
    </fieldset>
  {/if}
</div>

<style>
  .lc { display: grid; gap: 8px; min-width: 0; }
  .find { position: relative; display: flex; align-items: center; }
  .find :global(svg.i) { position: absolute; left: 10px; color: var(--muted); pointer-events: none; }
  .find .field { width: 100%; padding-left: 32px; }
  fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
  .list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 2px; max-height: 240px; overflow-y: auto; overscroll-behavior: contain; margin: 0 -4px; padding: 2px 4px; }
  .group { display: flex; align-items: center; gap: 6px; height: 30px; padding: 0 6px; border-radius: var(--r-md); color: var(--muted); font-size: 12.5px; font-weight: 500; text-align: left; transition: color 0.2s var(--ease), background 0.2s var(--ease); }
  .group:hover:not(:disabled) { color: var(--text); background: var(--raised); }
  .group:disabled { cursor: default; }
  .group :global(svg.i) { width: 14px; height: 14px; transform: rotate(-90deg); transition: transform 0.3s var(--ease); }
  .group.open :global(svg.i) { transform: none; }
  .group .n { margin-left: auto; font-weight: 400; color: var(--faint); }
  .none { color: var(--muted); font-size: 12.5px; line-height: 1.45; padding: 2px 6px; }
</style>
