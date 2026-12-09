<script>
  // The one calm line that says where requests go while the model in use is not the local one. Nothing is shown for Local.
  import Icon from './Icon.svelte'
  import { llm } from './llm.svelte.js'

  let { more = false } = $props() // more: add how to keep it on this PC (Settings)
</script>

{#if llm.active.sends_off_pc}
  <p class="notice"><Icon name="cloud" /><span>Requests, workflow notes and card text are sent to {llm.active.destination}.{more ? ' Choose a Local model to keep them on this PC.' : ''}</span></p>
{/if}

<style>
  .notice { display: flex; align-items: flex-start; gap: 8px; color: var(--muted); font-size: var(--fs-sm); line-height: 1.45; max-width: 64ch; }
  .notice :global(svg.i) { margin-top: 2px; color: var(--faint); }
</style>
