<script>
  // In the Gallery viewer: choose an image tool to run on this picture. The picture goes to ComfyUI as the tool's input, and the
  // result becomes its own folder in the Gallery.
  import Icon from './Icon.svelte'
  import { api } from './api.js'
  import { imageTools, upsertJob, toast, toastError, go } from './store.svelte.js'
  import { displayName } from './names.js'

  let { imageId, ondone } = $props()

  const tools = $derived(imageTools())
  let busy = $state(false)

  async function run(w) {
    busy = true
    try {
      upsertJob(await api.runImageTool(w.id, imageId))
      toast(`${displayName(w.title).label} is queued`, { action: { label: 'Queue', run: () => go('queue') } })
      ondone()
    } catch (e) {
      toastError(e)
    } finally {
      busy = false
    }
  }
</script>

<div class="tp" role="group" aria-label="Choose an image tool">
  {#if !tools.length}
    <p class="muted tp-empty">No image tools yet. Import a workflow that takes one picture and approve its card in the Library.</p>
  {:else}
    <h4 class="tp-h">Run on this picture</h4>
    <ul class="tp-list">
      {#each tools as w (w.id)}
        {@const nm = displayName(w.title)}
        <li>
          <button type="button" class="tp-row" disabled={busy} onclick={() => run(w)} title={w.purpose || w.title}>
            <span class="tp-icon"><Icon name="wand" /></span>
            <span class="tp-text">
              <span class="tp-name">{nm.name}{#if nm.variant} <span class="muted">{nm.variant}</span>{/if}</span>
              {#if w.best_for}<span class="tp-use muted">{w.best_for}</span>{/if}
            </span>
          </button>
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .tp { display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; } /* the popover around it is the box */
  .tp-h { margin: 2px 2px 0; font-size: var(--fs-sm); font-weight: 500; color: var(--muted); }
  .tp-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; max-height: 240px; overflow-y: auto; }
  .tp-row { width: 100%; display: flex; align-items: center; gap: 10px; padding: 6px; border-radius: var(--r-md); text-align: left; }
  .tp-row:hover:not(:disabled) { background: var(--raised); }
  .tp-row:focus-visible { outline-offset: -2px; }
  .tp-row:disabled { opacity: 0.5; }
  .tp-icon { flex: none; display: grid; place-items: center; width: 28px; height: 28px; border-radius: var(--r-sm); background: var(--raised); color: var(--text-soft); }
  .tp-text { min-width: 0; display: grid; gap: 1px; }
  .tp-name { font-size: var(--fs-md); overflow-wrap: anywhere; }
  .tp-use { font-size: var(--fs-xs); overflow-wrap: anywhere; }
  .tp-empty { font-size: var(--fs-sm); padding: 2px; }
</style>
