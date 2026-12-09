<script>
  // The one calm line that says where requests go while the active profile is not the local model. Nothing is shown for Local.
  import Icon from './Icon.svelte'
  import { llm, activeProfile, destination } from './llm.svelte.js'

  let { more = false } = $props() // more: add how to keep it on this PC (Settings)
  const profile = $derived(activeProfile())
</script>

{#if llm.sendsOff && profile}
  <p class="notice"><Icon name="cloud" /><span>Requests, workflow notes and card text are sent to {destination(profile)}.{more ? ' Switch to Local to keep them on this PC.' : ''}</span></p>
{/if}

<style>
  .notice { display: flex; align-items: flex-start; gap: 8px; color: var(--muted); font-size: var(--fs-sm); line-height: 1.45; max-width: 64ch; }
  .notice :global(svg.i) { margin-top: 2px; color: var(--faint); }
</style>
