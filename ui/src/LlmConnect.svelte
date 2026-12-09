<script>
  // The dialog that connects one provider: first the ways it can be connected (a browser sign-in, an API key), then the one chosen.
  // A provider with a single way goes straight to it. Connecting checks it with the provider; when it works the dialog closes and the
  // provider is connected: there is nothing else to fill in.
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import LlmKey from './LlmKey.svelte'
  import LlmLogin from './LlmLogin.svelte'
  import { fade, pop } from './motion.js'
  import { modal } from './modal.js'

  let { provider, onclose, onconnected } = $props() // provider: an entry of llm.providers
  const sole = $derived(provider.methods.length === 1)
  let chosen = $state(null)
  const method = $derived(chosen ?? (sole ? provider.methods[0] : null))
  let body = $state() // the panel of the chosen way
  async function choose(m) {
    chosen = m
    await tick()
    body?.querySelector('input, .primary')?.focus() // the chosen button is gone: the first field takes the focus
  }
  const blurbs = { login: 'Opens the sign-in page in your browser', key: 'Paste a key, or use one from an environment variable' }
</script>

<div class="cd-wrap" use:modal={{ onescape: onclose }} transition:fade={{ duration: 160 }}>
  <button class="cd-scrim" tabindex="-1" aria-label="Close" onclick={onclose}></button>
  <div class="cd" role="dialog" aria-modal="true" aria-labelledby="cd-title" transition:pop={{ duration: 220, y: 8 }}>
    <div class="cd-head">
      <span class="cd-icon"><Icon name="cloud" /></span>
      <h3 id="cd-title">Connect {provider.label}</h3>
    </div>

    {#if !method}
      <p class="muted cd-sub">Choose how to connect.</p>
      <div class="cd-methods">
        {#each provider.methods as m, i (m.kind)}
          <button type="button" class="cd-method" data-focus={i === 0 ? '' : undefined} onclick={() => choose(m)}>
            <span class="cd-what"><span class="cd-name">{m.label}</span><span class="muted cd-note">{blurbs[m.kind]}</span></span>
            <Icon name="chevright" />
          </button>
        {/each}
      </div>
    {:else}
      {#if !sole && method.kind === 'login'}<p class="cd-via"><b>{method.label}</b></p>{/if}
      <div class="cd-body" bind:this={body}>
        {#if method.kind === 'login'}
          <LlmLogin {provider} {method} {onconnected} />
        {:else}
          <LlmKey {provider} {method} {onconnected} />
        {/if}
      </div>
    {/if}

    <div class="cd-foot">
      {#if chosen && !sole}<button type="button" class="btn" onclick={() => (chosen = null)}><Icon name="chevleft" />Back</button>{/if}
      <span class="spacer"></span>
      <button type="button" class="btn" onclick={onclose}>Cancel</button>
    </div>
  </div>
</div>

<style>
  .cd-wrap { position: fixed; inset: 0; z-index: 80; display: grid; place-items: center; padding: 16px; }
  .cd-scrim { position: absolute; inset: 0; background: var(--scrim); cursor: default; }
  .cd { position: relative; width: min(480px, 100%); max-height: 100%; overflow-y: auto; display: grid; gap: 14px; align-content: start; padding: 18px 20px 16px; background: var(--float); border: 1px solid var(--line2); border-radius: var(--r-2xl); box-shadow: var(--shadow-overlay); }
  .cd-head { display: flex; align-items: center; gap: 12px; min-width: 0; }
  .cd-icon { flex: none; width: 32px; height: 32px; border-radius: var(--r-lg); display: grid; place-items: center; background: var(--raised); color: var(--text-soft); border: 1px solid var(--line2); }
  .cd-head h3 { font-size: var(--fs-lg); font-weight: 600; min-width: 0; overflow-wrap: anywhere; }
  .cd-sub { font-size: var(--fs-sm); line-height: 1.5; margin-top: -4px; }
  .cd-via { font-size: var(--fs-sm); color: var(--muted); margin-top: -4px; }
  .cd-via b { font-weight: 500; color: var(--text-soft); }
  .cd-methods { display: grid; border: 1px solid var(--line); border-radius: var(--r-md); background: var(--surface); overflow: hidden; }
  .cd-method { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 52px; padding: 8px 12px; text-align: left; transition: background 0.15s var(--ease); }
  .cd-method + .cd-method { border-top: 1px solid var(--line); }
  .cd-method:hover { background: var(--raised); }
  .cd-method > :global(svg.i) { flex: none; color: var(--muted); }
  .cd-what { flex: 1; min-width: 0; display: grid; gap: 1px; }
  .cd-name { font-size: var(--fs-md); color: var(--text); }
  .cd-note { font-size: var(--fs-sm); line-height: 1.4; }
  .cd-body { display: grid; }
  .cd-foot { display: flex; align-items: center; gap: 10px; padding-top: 2px; }
  .cd button:focus-visible { outline: 2px solid var(--mint); outline-offset: 2px; }
</style>
