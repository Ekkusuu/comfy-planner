<script>
  import Icon from './Icon.svelte'
  import { live, comfyUp, startComfy, ui } from './store.svelte.js'

  let { start = true } = $props() // false while the page itself offers "Start ComfyUI": said once is enough
  const known = $derived(live.health !== null)
</script>

{#if !live.offline}
  <span class="status">
    {#if !known}
      <span class="dot wait"></span>Checking ComfyUI
    {:else if comfyUp() && live.health.comfy.busy}
      <span class="dot wait"></span>ComfyUI busy
    {:else if comfyUp()}
      <span class="dot"></span>ComfyUI ready
    {:else}
      <span class="dot off"></span>ComfyUI offline
      {#if start}
        <button class="btn" onclick={startComfy} disabled={ui.starting}>
          {#if ui.starting}<span class="spin" style="display:grid"><Icon name="loader" /></span>Starting{:else}<Icon name="play" />Start ComfyUI{/if}
        </button>
      {/if}
    {/if}
  </span>
{/if}
