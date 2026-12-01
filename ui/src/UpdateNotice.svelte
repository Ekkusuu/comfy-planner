<script>
  // The small notice at the bottom right. It offers a newer version found by the opt-in check at start (when
  // `check_updates_at_start` is on, ask once after the app has loaded; nothing is asked when it is off, the default), and
  // while an update runs or after it failed it follows it on every page but Settings, which shows the same under About.
  import { live, route, changeUpdate, toastError } from './store.svelte.js'
  import { api } from './api.js'
  import Icon from './Icon.svelte'
  import UpdateState from './UpdateState.svelte'
  import { pop } from './motion.js'

  let asked = false

  // A version you dismissed is not shown again; the next newer one is.
  const dismissedVersion = () => {
    try { return localStorage.getItem('dismissedUpdate') } catch { return null }
  }

  const state = $derived(live.update?.state ?? 'idle')
  const shown = $derived(route.name !== 'settings' && (state !== 'idle' || !!live.offer))

  /** Put away the offer, or a failure. A running update has no ×: it has Cancel. */
  function dismiss() {
    if (state === 'failed') changeUpdate(api.cancelUpdate()).catch(toastError)
    else try { localStorage.setItem('dismissedUpdate', live.offer.latest) } catch {}
    live.offer = null
  }

  $effect(() => {
    if (!live.ready || asked || !live.config.check_updates_at_start) return
    asked = true
    api.updateCheck().then((r) => {
      if (r.newer && r.latest !== dismissedVersion()) live.offer = { latest: r.latest, url: r.url, notes: r.notes }
    }).catch(() => {}) // a failed check at start is not worth a message; the Settings button shows errors
  })
</script>

{#if shown}
  <div class="update" class:failed={state === 'failed'} transition:pop={{ y: 8, scale: 0.96 }}>
    <UpdateState offer={live.offer} icon />
    {#if state === 'idle' || state === 'failed'}
      <button class="icon-btn sm" onclick={dismiss} aria-label="Dismiss" title="Dismiss"><Icon name="x" /></button>
    {/if}
  </div>
{/if}

<style>
  /* bottom right, clear of the rail; below the overlays (z 60 and up), and above a page's save bar when there is one */
  .update { position: fixed; right: 16px; bottom: 24px; z-index: 50; display: flex; align-items: flex-start; gap: 10px; width: 380px; max-width: calc(100vw - 32px); padding: 12px 10px 12px 14px; border-radius: var(--r-xl); background: var(--float); border: 1px solid var(--line2); box-shadow: var(--shadow-pop); font-size: var(--fs-md); }
  .update.failed { border-color: var(--red-line); }
  :global(body:has(.page > .savebar)) .update { bottom: 92px; }
  .update > .icon-btn { margin: -4px -2px 0 0; }
</style>
