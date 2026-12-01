<script>
  // Why a job failed: two lines of it in the row, with the whole message (and a copy button) one click away.
  import Icon from './Icon.svelte'
  import { copyText } from './clipboard.js'
  import { toast } from './store.svelte.js'

  let { error } = $props()

  let open = $state(false)
  let copied = $state(false)
  let timer
  async function copy() {
    if (!(await copyText(error))) return toast("Couldn't copy. Select the text and copy it by hand.", { kind: 'err' })
    copied = true
    clearTimeout(timer)
    timer = setTimeout(() => (copied = false), 1600)
  }
</script>

<div class="ed">
  {#if !open}<p class="short">{error}</p>{/if}
  <button type="button" class="toggle" class:open aria-expanded={open} onclick={() => (open = !open)}><Icon name="chevron" />{open ? 'Hide the full error' : 'Show the full error'}</button>
  {#if open}
    <div class="box">
      <pre class="mono">{error}</pre>
      <button type="button" class="icon-btn sm" class:copied onclick={copy} aria-label={copied ? 'Copied' : 'Copy the error'} title={copied ? 'Copied' : 'Copy the error'}><Icon name={copied ? 'check' : 'copy'} /></button>
    </div>
  {/if}
</div>

<style>
  .ed { position: relative; z-index: 1; display: grid; grid-template-columns: minmax(0, 1fr); justify-items: start; gap: 2px; margin-top: 3px; min-width: 0; }
  .short { color: var(--text-soft); font-size: 12.5px; line-height: 1.45; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; overflow-wrap: anywhere; }
  .toggle { display: inline-flex; align-items: center; gap: 6px; height: 24px; margin-left: -6px; padding: 0 6px; border-radius: var(--r-sm); color: var(--muted); font-size: 12.5px; transition: color 0.2s var(--ease), background 0.2s var(--ease); }
  .toggle:hover { color: var(--text); background: var(--raised); }
  .toggle :global(svg.i) { width: 14px; height: 14px; transition: transform 0.3s var(--ease); }
  .toggle.open :global(svg.i) { transform: rotate(180deg); }
  .box { justify-self: stretch; display: flex; align-items: flex-start; gap: 6px; padding: 4px 4px 4px 12px; background: var(--bg); border: 1px solid var(--line); border-radius: var(--r-md); }
  pre { flex: 1; min-width: 0; max-height: 240px; overflow: auto; margin: 0; padding: 4px 0; line-height: 20px; color: var(--text-soft); white-space: pre-wrap; overflow-wrap: anywhere; user-select: text; }
  .copied { color: var(--mint); }
</style>
