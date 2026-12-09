<script>
  // The sign-in of a subscription provider (ChatGPT, ChatGPT Codex, Gemini). The app opens the provider's page in the browser and
  // waits; this polls its state once a second. A browser on another PC can hand the address it ended on back in the fold.
  // The login belongs to the provider: every profile of it shares this one.
  import { onMount } from 'svelte'
  import Icon from './Icon.svelte'
  import { api } from './api.js'
  import { copyText } from './clipboard.js'
  import { refreshLlm } from './llm.svelte.js'
  import { toast, toastError, toastLoadError } from './store.svelte.js'

  let { provider, label, shared = 0 } = $props() // shared: how many profiles use this login
  let s = $state(null) // GET /api/llm/login/{provider}
  let error = $state('') // a sign-in the app refused to start (the port is busy)
  let starting = $state(false)
  let signingOut = $state(false)
  let pasted = $state('')
  let pasteError = $state('')
  let finishing = $state(false)
  let copied = $state(false)

  const state = $derived(s?.state ?? 'idle')
  const busy = $derived(state === 'waiting' || state === 'exchanging')
  const name = $derived(s?.label || label)

  async function load() {
    try {
      s = await api.loginStatus(provider)
    } catch (e) {
      toastLoadError(e)
    }
  }
  onMount(load)
  $effect(() => {
    if (!busy) return
    const timer = setInterval(async () => {
      try {
        const was = s.state
        s = await api.loginStatus(provider)
        if (s.state === was) return
        if (s.state === 'done') toast(`Signed in to ${name}`)
        if (!['waiting', 'exchanging'].includes(s.state)) refreshLlm()
      } catch {}
    }, 1000)
    return () => clearInterval(timer)
  })

  /** Start the sign-in. Also called by the profile's row ("Sign in"). */
  export async function start() {
    starting = true
    error = ''
    pasted = ''
    pasteError = ''
    try {
      s = await api.loginStart(provider)
    } catch (e) {
      error = e.message
    } finally {
      starting = false
    }
  }
  async function cancel() {
    try {
      s = await api.loginCancel(provider)
    } catch (e) {
      toastError(e)
    }
  }
  async function finish() {
    if (!pasted.trim()) return
    finishing = true
    pasteError = ''
    try {
      s = await api.loginPaste(provider, pasted)
      pasted = ''
    } catch (e) {
      pasteError = e.message // a wrong address: the sign-in keeps waiting
    } finally {
      finishing = false
    }
  }
  async function signOut() {
    signingOut = true
    try {
      s = await api.logout(provider)
      await refreshLlm()
      toast(`Signed out of ${name}`)
    } catch (e) {
      toastError(e)
    } finally {
      signingOut = false
    }
  }
  async function copyAddress() {
    if (!(await copyText(s.authorize_url))) return toast("Couldn't copy. Open the page with the button instead.", { kind: 'err' })
    copied = true
    setTimeout(() => (copied = false), 1600)
  }
</script>

<div class="login">
  {#if busy}
    <div class="line">
      <span class="state"><span class="spin" style="display:grid"><Icon name="loader" /></span>{state === 'exchanging' ? 'Finishing the sign-in' : 'Waiting for you to sign in in the browser'}</span>
      {#if state === 'waiting'}<button type="button" class="btn sm" onclick={cancel}>Cancel</button>{/if}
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
  {:else if s?.signed_in}
    <div class="line">
      <span class="state"><span class="dot"></span>{s.email ? `Signed in as ${s.email}` : 'Signed in'}</span>
      <button type="button" class="btn sm" onclick={signOut} disabled={signingOut}>Sign out</button>
    </div>
    {#if shared > 1}<p class="note">{shared} profiles use this sign-in. Signing out affects all of them.</p>{/if}
  {:else if s}
    <div class="line">
      <span class="state warn"><span class="dot off"></span>{s.needs_login ? 'Login expired' : 'Not signed in'}</span>
      <button type="button" class="btn sm" onclick={start} disabled={starting}>{#if starting}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}Sign in</button>
    </div>
    {#if error}
      <p class="err" role="alert">{error}</p>
    {:else if state === 'error' || state === 'timeout'}
      <p class="err" role="alert">{s.message}</p>
    {:else if state === 'cancelled'}
      <p class="note">The sign-in was cancelled.</p>
    {:else if s.needs_login}
      <p class="note">The provider no longer accepts the saved login. Sign in again to use {name}.</p>
    {:else}
      <p class="note">Opens {name}’s sign-in page in your browser. The app never sees your password.</p>
    {/if}
  {/if}
</div>

<style>
  .login { display: grid; gap: 8px; width: 100%; justify-items: start; }
  .line { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; min-height: 32px; width: 100%; }
  .line .field { flex: 1 1 260px; }
  .note { color: var(--muted); font-size: var(--fs-sm); line-height: 1.45; max-width: 60ch; }
  .err { color: var(--red); font-size: var(--fs-sm); line-height: 1.45; max-width: 60ch; }
  .fold { width: 100%; }
  .paste { display: grid; gap: 8px; padding: 2px 0 6px; }
</style>
