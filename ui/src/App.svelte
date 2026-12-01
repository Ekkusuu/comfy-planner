<script>
  import { onMount } from 'svelte'
  import Icon from './Icon.svelte'
  import Logo from './Logo.svelte'
  import UpdateNotice from './UpdateNotice.svelte'
  import Plan from './pages/Plan.svelte'
  import Queue from './pages/Queue.svelte'
  import Gallery from './pages/Gallery.svelte'
  import Library from './pages/Library.svelte'
  import Settings from './pages/Settings.svelte'
  import Guide from './pages/Guide.svelte'
  import Setup from './pages/Setup.svelte'
  import { live, route, boot, refreshHealth, activeCount, toasts, dismiss, holdToast, releaseToast, unsaved } from './store.svelte.js'
  import { pop } from './motion.js'

  const nav = [
    ['plan', 'Plan', 'plan'],
    ['queue', 'Queue', 'queue'],
    ['gallery', 'Gallery', 'gallery'],
    ['library', 'Library', 'library'],
  ]

  onMount(boot)
  // The wheel over a focused number field would change its value; let it scroll the page instead.
  const wheel = (e) => {
    if (e.target instanceof HTMLInputElement && e.target.type === 'number' && e.target === document.activeElement) e.target.blur()
  }
  const editing = $derived(Object.keys(unsaved.settings).length > 0) // settings changed and not saved
  const pages = { plan: Plan, queue: Queue, gallery: Gallery, library: Library, how: Guide, settings: Settings, setup: Setup }
  const Page = $derived(pages[route.name])

  let bannerHeight = $state(0) // of the "can't reach" banner: what sticks to the top of a page goes under it (--stick-top)
  let retrying = $state(false)
  async function retry() {
    retrying = true
    await refreshHealth() // any answer clears live.offline, and everything loads again
    retrying = false
  }
</script>

<svelte:window onwheel={wheel} />

<div class="shell">
  <nav class="rail" aria-label="Main">
    <a class="logo" href="#/plan" aria-label="Comfy Planner"><Logo /><span class="word">Comfy Planner</span></a>
    {#each nav as [key, label, icon]}
      <a class="nav" class:on={route.name === key} href="#/{key}" aria-label={label} aria-current={route.name === key ? 'page' : undefined}>
        <Icon name={icon} /><span class="lbl">{label}</span>
        {#if key === 'queue' && activeCount() > 0}<span class="qcount" title="{activeCount()} in the queue"><span class="dot"></span><span class="num">{activeCount()}</span></span>{/if}
      </a>
    {/each}
    <span class="grow"></span>
    <a class="nav" class:on={route.name === 'how'} href="#/how" aria-label="How it works" aria-current={route.name === 'how' ? 'page' : undefined}>
      <Icon name="help" /><span class="lbl">How it works</span>
    </a>
    <a class="nav" class:on={route.name === 'settings'} href="#/settings" aria-label={editing ? 'Settings, unsaved changes' : 'Settings'} aria-current={route.name === 'settings' ? 'page' : undefined}>
      <Icon name="settings" /><span class="lbl">Settings</span>
      {#if editing}<span class="unsaved" title="Unsaved changes"><span class="dot"></span></span>{/if}
    </a>
  </nav>

  <div class="content" style:--stick-top="{live.offline ? bannerHeight : 0}px">
    {#if live.offline}
      <div class="offline" bind:offsetHeight={bannerHeight}>
        <div class="banner err" role="alert">
          <Icon name="alert" />
          <div class="tx"><b>Can’t reach Comfy Planner.</b><span>Check that the app is still running. This page reconnects by itself.</span></div>
          <button class="btn" onclick={retry} aria-disabled={retrying}>
            {#if retrying}<span class="spin" style="display:grid"><Icon name="loader" /></span>Retrying{:else}<Icon name="retry" />Retry{/if}
          </button>
        </div>
      </div>
    {/if}
    <Page />
  </div>
</div>

<UpdateNotice />

<div class="toasts" role="status" aria-live="polite" data-modal-keep>
  {#each toasts as t (t.id)}
    <div class="toast" class:err={t.kind === 'err'} data-toast={t.id} transition:pop={{ y: 8, scale: 0.96 }} role="presentation"
      onpointerenter={() => holdToast(t.id)} onpointerleave={(e) => !e.currentTarget.matches(':focus-within') && releaseToast(t.id)}
      onfocusin={() => holdToast(t.id)} onfocusout={(e) => !e.currentTarget.contains(e.relatedTarget) && !e.currentTarget.matches(':hover') && releaseToast(t.id)}>
      <Icon name={t.kind === 'err' ? 'alert' : 'check'} />
      <span>{t.text}</span>
      {#if t.action}<button class="act" onclick={() => { t.action.run(); dismiss(t.id, true) }}>{t.action.label}</button>{/if}
      {#if t.kind === 'err'}<button class="icon-btn sm close" aria-label="Dismiss" title="Dismiss" onclick={() => dismiss(t.id)}><Icon name="x" /></button>{/if}
    </div>
  {/each}
</div>
