<script>
  // The language model providers under Settings, like opencode's connect list: the ones that are connected first, each saying how it is
  // connected and with Disconnect; below, the ones that are not, with Connect. Local is built in and always there. Connecting opens a
  // dialog with that provider's ways to connect (LlmConnect). Below the list, the model in use.
  import { onMount, tick } from 'svelte'
  import Icon from './Icon.svelte'
  import SettingRow from './SettingRow.svelte'
  import LlmConnect from './LlmConnect.svelte'
  import LlmModelPicker from './LlmModelPicker.svelte'
  import LlmNotice from './LlmNotice.svelte'
  import LlmThinking from './LlmThinking.svelte'
  import { api } from './api.js'
  import { llm, refreshLlm, refreshAll, loadModels } from './llm.svelte.js'
  import { toast, toastError } from './store.svelte.js'

  onMount(() => {
    refreshLlm()
    loadModels()
  })
  const connected = $derived(llm.providers.filter((p) => p.connected))
  const others = $derived(llm.providers.filter((p) => !p.connected))

  let connecting = $state(null) // the provider the dialog is for
  let asking = $state('') // the provider whose Disconnect asks "Disconnect?"
  let busy = $state('')
  let keep = $state() // the safe answer of the question, focused when it opens

  async function ask(p) {
    asking = p.id
    await tick()
    keep?.focus()
  }
  async function disconnect(p) {
    busy = p.id
    try {
      await api.disconnect(p.id)
      asking = ''
      await refreshAll()
      toast(`${p.label} disconnected`)
    } catch (e) {
      toastError(e) // the model in use is not given up while planning runs
    } finally {
      busy = ''
    }
  }
  async function connectedNow(p) {
    connecting = null
    await refreshAll()
    toast(`${p.label} connected`)
  }
</script>

<div class="stack">
  {#if !llm.loaded}
    {#if llm.failed}
      <div class="banner err" role="alert">
        <Icon name="alert" />
        <div class="tx"><b>Couldn’t load the providers</b><span>The app didn’t answer. Try again in a moment.</span></div>
        <button type="button" class="btn" onclick={refreshLlm}><Icon name="retry" />Retry</button>
      </div>
    {:else}
      <div class="skeleton" aria-hidden="true"></div>
    {/if}
  {:else}
    <div class="card" role="list" aria-label="Language model providers">
      {#each connected as p (p.id)}
        <div class="row" role="listitem">
          <div class="who">
            <span class="nm">{p.label}</span>
            <span class="state" class:warn={!!p.problem}><span class="dot" class:off={!!p.problem}></span>{p.problem || p.detail}</span>
          </div>
          {#if asking === p.id}
            <span class="ask">Disconnect {p.label}?</span>
            <button type="button" class="btn sm" bind:this={keep} onclick={() => (asking = '')} disabled={busy === p.id}>Keep</button>
            <button type="button" class="btn sm danger armed" onclick={() => disconnect(p)} disabled={busy === p.id}>
              {#if busy === p.id}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}Disconnect
            </button>
          {:else if !p.built_in}
            {#if p.problem && p.connection?.method === 'login'}<button type="button" class="btn sm" onclick={() => (connecting = p)}>Sign in</button>{/if}
            <button type="button" class="btn sm" onclick={() => ask(p)}>Disconnect</button>
          {/if}
        </div>
      {/each}
      {#if others.length}
        <div class="grp" role="presentation">Not connected</div>
        {#each others as p (p.id)}
          <div class="row can" role="listitem">
            <div class="who">
              <span class="nm">{p.label}</span>
              <span class="sub">{p.blurb}</span>
            </div>
            <button type="button" class="btn sm" aria-label="Connect {p.label}" onclick={() => (connecting = p)}>Connect</button>
          </div>
        {/each}
      {/if}
    </div>

    <div class="card">
      <SettingRow label="Model in use" id="llm-model" hint={llm.active.sends_off_pc ? '' : 'Runs on this PC.'}>
        <div class="mpick"><LlmModelPicker /><LlmThinking /></div>
      </SettingRow>
    </div>
    <LlmNotice more />
  {/if}
</div>

{#if connecting}
  <LlmConnect provider={connecting} onclose={() => (connecting = null)} onconnected={() => connectedNow(connecting)} />
{/if}

<style>
  .card { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-2xl); }
  .row { display: flex; align-items: center; gap: 8px; min-height: 52px; padding: 8px 16px; border-top: 1px solid var(--line); }
  .row:first-child { border-top: 0; }
  .who { flex: 1; min-width: 0; display: grid; gap: 2px; }
  .nm { color: var(--text); font-size: var(--fs-md); }
  .sub { color: var(--muted); font-size: var(--fs-sm); line-height: 1.4; }
  .ask { color: var(--text-soft); font-size: var(--fs-sm); }
  .grp { padding: 10px 16px 6px; border-top: 1px solid var(--line); color: var(--muted); font-size: var(--fs-xs); font-weight: 500; }
  .state { min-width: 0; overflow-wrap: anywhere; white-space: normal; }
  .mpick { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
</style>
