<script>
  // Where an update stands, in words, with the buttons for its next step: the version on offer, the question while work is
  // going on, the download, the wait, the hand-over to Setup and a failure. The notice and Settings (About) both show it.
  // The state itself is the app's (live.update, from GET /api/update and its events).
  import { tick } from 'svelte'
  import { api } from './api.js'
  import { live, changeUpdate, toastError } from './store.svelte.js'
  import Icon from './Icon.svelte'

  // offer: {latest, url} from an update check. mint: its next step is the view's primary button. icon: lead with the state's icon.
  let { offer = null, mint = false, icon = false } = $props()

  const u = $derived(live.update)
  const state = $derived(u?.state ?? 'idle')
  const version = $derived(state === 'idle' ? offer?.latest : u.version)
  const url = $derived((state !== 'idle' && u.url) || offer?.url)
  const icons = { idle: 'info', busy: 'alert', downloading: 'loader', waiting: 'clock', installing: 'loader', failed: 'alert' }
  const mb = (bytes) => (bytes / 1e6).toFixed(1)

  let root = $state()
  let sending = $state(false)
  async function act(request) {
    if (sending) return
    sending = true
    const focused = root.contains(document.activeElement)
    try {
      await changeUpdate(request())
    } catch (e) {
      toastError(e)
    }
    sending = false
    if (!focused) return
    await tick() // the pressed button may be gone: the focus goes to the next step (these words while there is none)
    if (root && !root.contains(document.activeElement)) (root.querySelector('button') ?? root).focus()
  }
  const install = (whenIdle = false) => act(() => api.installUpdate(version, whenIdle))
  const cancel = () => act(api.cancelUpdate)
  function onkey(e) {
    if (state !== 'busy' || e.key !== 'Escape') return // Esc answers the question: nothing changes
    e.stopPropagation()
    cancel()
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions (the key handler only hears its buttons) -->
<div class="us" class:marked={icon} bind:this={root} tabindex="-1" onkeydown={onkey}>
  {#if icon}
    <span class="mark {state}" class:spin={icons[state] === 'loader'}><Icon name={icons[state]} /></span>
  {/if}
  <div class="body">
    <div class="words" role="status">
      {#if state === 'busy'}
        <p>{u.busy}</p>
        <p class="sub">Updating restarts Comfy Planner. It can wait until the work is done.</p>
      {:else if state === 'downloading'}
        <p>Downloading version {version}</p>
      {:else if state === 'waiting'}
        <p>Version {version} installs when the queue is idle.</p>
        {#if u.busy}<p class="sub">{u.busy}</p>{/if}
      {:else if state === 'installing'}
        <p>Installing version {version}</p>
        <p class="sub">Comfy Planner closes and opens again by itself.</p>
      {:else if state === 'failed'}
        <p class="err">{u.error}</p>
      {:else}
        <p>Version {version} is available.</p>
        {#if u && !u.can_update}<p class="sub">{u.why_not}</p>{/if}
      {/if}
    </div>
    {#if state === 'downloading'}
      <!-- outside the live region: the numbers change all the time -->
      <div class="prog" class:indet={!u.total} role="progressbar" aria-label="Download of version {version}" aria-valuemin="0" aria-valuemax="100" aria-valuenow={u.total ? Math.floor((u.received * 100) / u.total) : undefined}>
        <i style:width="{u.total ? (u.received * 100) / u.total : 0}%"></i>
      </div>
      {#if u.total}<p class="sub mono">{mb(u.received)} of {mb(u.total)} MB</p>{/if}
    {/if}
    {#if state !== 'installing'}
      <div class="acts">
        {#if state === 'busy'}
          <button class="btn sm" class:primary={mint} onclick={() => install(true)} aria-disabled={sending}>Update when the queue is idle</button>
          <button class="btn sm" onclick={cancel} aria-disabled={sending}>Cancel</button>
        {:else if state === 'downloading' || state === 'waiting'}
          <button class="btn sm" onclick={cancel} aria-disabled={sending}>Cancel</button>
        {:else}
          {#if u?.can_update}
            <button class="btn sm" class:primary={mint} onclick={() => install()} aria-disabled={sending}>
              {#if state === 'failed'}<Icon name="retry" />Retry{:else}Update now{/if}
            </button>
          {/if}
          {#if url}<a class="page-link" href={url} target="_blank" rel="noopener noreferrer">Open the release page</a>{/if}
        {/if}
      </div>
    {/if}
  </div>
</div>

<style>
  .us { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; width: 100%; min-width: 0; }
  .us:focus { outline: none; } /* it holds the focus only while there is nothing to press */
  .us.marked { grid-template-columns: auto minmax(0, 1fr); }
  .mark { display: grid; place-items: center; height: 20px; width: 16px; color: var(--mint); }
  .mark.busy { color: var(--amber); }
  .mark.waiting { color: var(--muted); }
  .mark.failed { color: var(--red); }
  .body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; min-width: 0; }
  .words { display: grid; gap: 2px; line-height: 20px; overflow-wrap: anywhere; }
  .sub { color: var(--muted); font-size: var(--fs-sm); line-height: 1.45; }
  .err { color: var(--red); }
  .prog { margin: 0; }
  .prog i { transition-duration: 0.3s; }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; }
  .btn[aria-disabled='true'] { opacity: 0.45; }
  .page-link { display: inline-flex; align-items: center; min-height: 28px; border-radius: var(--r-sm); color: var(--text-soft); font-size: var(--fs-sm); text-decoration: underline; text-decoration-color: var(--line2); text-underline-offset: 3px; }
  .page-link:hover { text-decoration-color: var(--text-soft); }
</style>
