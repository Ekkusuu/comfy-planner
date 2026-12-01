<script>
  // The bar that stays in view while a form holds unsaved changes: Settings and the card editors. `asking`: the form is being
  // closed with changes in it, so the bar asks what to do with them instead. Its look is .savebar in app.css.
  import Icon from './Icon.svelte'
  import { takeFocus } from './motion.js'

  // message: what waits. error: said in its place when a save was refused. busy: a request is running. saving: that request is
  // the save. blocked: nothing can be saved yet. keys: the key that saves, for the tooltip.
  // save: bindable, the Save button (the focus returns to it). onsave, ondiscard; while asking: onkeep, onleave.
  let { message = 'You have unsaved changes', error = '', busy = false, saving = false, blocked = false, keys = '', asking = false,
    save = $bindable(), onsave, ondiscard, onkeep, onleave } = $props()
</script>

<div class="savebar" role="region" aria-label="Unsaved changes">
  {#if asking}
    <span class="msg" role="alert">Discard your changes?</span>
    <span class="spacer"></span>
    <button class="btn" use:takeFocus onclick={onkeep}>Keep editing</button>
    <button class="btn danger armed" onclick={onleave}>Discard</button>
  {:else}
    {#if error}
      <span class="msg err"><Icon name="alert" />{error}</span>
    {:else}
      <span class="msg">{message}</span>
    {/if}
    <span class="spacer"></span>
    <button class="btn" onclick={ondiscard} disabled={busy}>Discard</button>
    <button class="btn primary" bind:this={save} onclick={onsave} disabled={busy || blocked} title={keys ? `Save (${keys})` : undefined}>
      {#if saving}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}Save changes
    </button>
  {/if}
</div>
