<script>
  // The round check mark on a cover picture, always in its top left corner. In a Select mode every picture carries one, empty until chosen; with `only` it
  // appears just on the chosen one (the workflow picker). It only shows the state: the picture's button holds it.
  import Icon from './Icon.svelte'

  let { on = false, at = 'tl', only = false } = $props() // at: the corner (tl, tr). It is the top left everywhere: badges and tile actions take the right
</script>

<span class="select-mark {at}" class:on class:only aria-hidden="true"><Icon name="check" /></span>

<style>
  .select-mark { position: absolute; top: 8px; z-index: 3; width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; background: var(--overlay); box-shadow: inset 0 0 0 1.5px var(--ring); color: transparent; pointer-events: none; transition: background 0.2s var(--ease), box-shadow 0.2s var(--ease), color 0.2s var(--ease), opacity 0.2s var(--ease), transform 0.3s var(--ease); }
  .tl { left: 8px; }
  .tr { right: 8px; }
  .on { background: var(--mint); box-shadow: none; color: var(--mint-ink); }
  .only:not(.on) { opacity: 0; transform: scale(0.6); }
  .select-mark :global(svg.i) { width: 13px; height: 13px; stroke-width: 2.4; }
</style>
