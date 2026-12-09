<script>
  // Connecting with a browser sign-in (a ChatGPT or a Google account). The app opens the provider's page in the browser and waits;
  // this polls its state once a second. When it is done the provider is connected. A browser on another PC can hand the address it ended
  // on back in the fold. Closing this while it waits cancels the sign-in.
  import { onDestroy, onMount, tick } from 'svelte'
  import Icon from './Icon.svelte'
  import { api } from './api.js'
  import { copyText } from './clipboard.js'
  import { toast, toastLoadError } from './store.svelte.js'

  let { provider, method, onconnected } = $props() // provider: an entry of llm.providers; method: its "login" way (method.provider is the sign-in)
  const login = $derived(method.provider)
  let s = $state(null) // GET /api/llm/login/{sign-in}
  let error = $state('') // a sign-in the app refused to start (the port is busy), or a connection the provider refused
  let starting = $state(false)
  let connecting = $state(false)
  let pasted = $state('')
  let pasteError = $state('')
  let finishing = $state(false)
  let copied = $state(false)
  let root = $state()

  const state = $derived(s?.state ?? 'idle')
  const busy = $derived(state === 'waiting' || state === 'exchanging')

  async function load() {
    try {
      s = await api.loginStatus(login)
      await tick()
      root?.querySelector('.primary')?.focus()
    } catch (e) {
      toastLoadError(e)
    }
  }
  onMount(load)
  onDestroy(() => {
    if (busy) api.loginCancel(login).catch(() => {}) // closing the dialog ends a sign-in that still waits
  })
  $effect(() => {
    if (!busy) return
    const timer = setInterval(async () => {
      try {
        const was = s.state
        s = await api.loginStatus(login)
        if (s.state !== was && s.state === 'done') connect()
      } catch {}
    }, 1000)
    return () => clearInterval(timer)
  })

  async function start() {
    starting = true
    error = ''
    pasted = ''
    pasteError = ''
    try {
      s = await api.loginStart(login)
    } catch (e) {
      error = e.message
    } finally {
      starting = false
    }
  }
  /** The sign-in is done: connect the provider with it. */
  async function connect() {
    connecting = true
    error = ''
    try {
      onconnected(await api.connect({ vendor: provider.id, method: 'login' }))
    } catch (e) {
      error = e.message
    } finally {
      connecting = false
    }
  }
  async function cancel() {
    try {
      s = await api.loginCancel(login)
    } catch (e) {
      error = e.message
    }
  }
  async function finish() {
    if (!pasted.trim()) return
    finishing = true
    pasteError = ''
    try {
      s = await api.loginPaste(login, pasted)
      pasted = ''
    } catch (e) {
      pasteError = e.message // a wrong address: the sign-in keeps waiting
    } finally {
      finishing = false
    }
  }
  async function copyAddress() {
    if (!(await copyText(s.authorize_url))) return toast("Couldn't copy. Open the page with the button instead.", { kind: 'err' })
    copied = true
    setTimeout(() => (copied = false), 1600)
  }
</script>

<div class="login" bind:this={root}>
  {#if busy}
    <div class="line">
      <span class="state"><span class="spin" style="display:grid"><Icon name="loader" /></span>{state === 'exchanging' ? 'Finishing the sign-in' : 'Waiting for the sign-in in your browser'}</span>
      {#if state === 'waiting'}<button type="button" class="btn sm" onclick={cancel}>Stop waiting</button>{/if}
    </div>
    {#if state === 'waiting'}
      {#if !s.opened_browser}
        <div class="line">
          <span class="note">The browser didn’t open.</span>
          <a class="btn sm" href={s.authorize_url} target="_blank" rel="noopener noreferrer"><Icon name="external" />Open the sign-in page</a>
          <button type="button" class="btn sm" onclick={copyAddress}><Icon name={copied ? 'check' : 'copy'} />{copied ? 'Copied' : 'Copy address'}</button>
        </div>
      {/if}
      <details class="fold">
        <summary class="disclose">Signing in from another PC?</summary>
        <div class="paste">
          <p class="note">After you sign in, the browser ends on a page that doesn’t load. Copy that page’s whole address from the address bar and paste it here.</p>
          <div class="line">
            <input class="field mono" aria-label="Address the browser ended on" placeholder="http://localhost:…/auth/callback?code=…" spellcheck="false" autocomplete="off"
              bind:value={pasted} oninput={() => (pasteError = '')} onkeydown={(e) => e.key === 'Enter' && finish()} />
            <button type="button" class="btn sm" onclick={finish} disabled={finishing || !pasted.trim()}>Finish sign-in</button>
          </div>
          {#if pasteError}<p class="err" role="alert">{pasteError}</p>{/if}
        </div>
      </details>
    {/if}
  {:else if state === 'done' || (s?.signed_in && state === 'idle')}
    <div class="line">
      <span class="state"><span class="dot"></span>{s.email ? `Signed in as ${s.email}` : 'Signed in'}</span>
    </div>
    {#if error}<p class="err" role="alert"><Icon name="alert" />{error}</p>{/if}
    <button type="button" class="btn primary" onclick={connect} disabled={connecting}>
      {#if connecting}<span class="spin" style="display:grid"><Icon name="loader" /></span>Connecting{:else}Connect{/if}
    </button>
  {:else if s}
    {#if error}
      <p class="err" role="alert"><Icon name="alert" />{error}</p>
    {:else if state === 'error' || state === 'timeout'}
      <p class="err" role="alert"><Icon name="alert" />{s.message}</p>
    {:else if state === 'cancelled'}
      <p class="note">The sign-in was cancelled.</p>
    {:else}
      <p class="note">Opens {provider.label}’s sign-in page in your browser. The app never sees your password.</p>
    {/if}
    <button type="button" class="btn primary" onclick={start} disabled={starting}>
      {#if starting}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}Sign in
    </button>
  {/if}
</div>

<style>
  .login { display: grid; gap: 12px; width: 100%; justify-items: start; }
  .line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; min-height: 32px; width: 100%; }
  .line .field { flex: 1 1 260px; }
  .note { color: var(--muted); font-size: var(--fs-sm); line-height: 1.45; max-width: 60ch; }
  .err { display: flex; gap: 8px; align-items: flex-start; color: var(--red); font-size: var(--fs-sm); line-height: 1.45; max-width: 60ch; }
  .err :global(svg.i) { flex: none; margin-top: 2px; }
  .fold { width: 100%; }
  .paste { display: grid; gap: 8px; padding: 2px 0 6px; }
</style>
