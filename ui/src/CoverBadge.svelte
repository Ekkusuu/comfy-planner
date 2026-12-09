<script>
  // A short label that sits on a cover picture: a card's status, a workflow's kind, a folder's image count, a favourite mark.
  // The picture around it must be positioned. A parent may fade it on hover through its class, .cover-badge.
  import Icon from './Icon.svelte'

  // at: the corner (tl, tr, bl). tone: ok | draft. busy: a spinner before the text. round: a bare icon in a circle.
  // quiet: nothing on the picture, the words only for a screen reader (a state that needs no attention, such as an approved card).
  let { at = 'tl', tone = '', busy = false, round = false, quiet = false, children } = $props()
</script>

{#if quiet}
  <span class="sr">{@render children()}</span>
{:else}
  <span class="cover-badge {at} {tone}" class:round>
    {#if busy}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}{@render children()}
  </span>
{/if}

<style>
  .cover-badge { position: absolute; z-index: 1; height: 22px; padding: 0 8px; border-radius: var(--r-sm); background: var(--overlay); border: 1px solid var(--line2); color: var(--text-soft); font-size: var(--fs-xs); font-weight: 500; display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; transition: opacity 0.2s var(--ease); }
  .tl { top: 8px; left: 8px; }
  .tr { top: 8px; right: 8px; }
  .bl { bottom: 8px; left: 8px; }
  .ok { color: var(--mint); }
  .draft { color: var(--amber); }
  .round { width: 22px; padding: 0; border-radius: 50%; justify-content: center; }
  .cover-badge :global(svg.i) { width: 12px; height: 12px; }
</style>
