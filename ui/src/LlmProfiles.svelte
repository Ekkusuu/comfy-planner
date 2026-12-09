<script>
  // The language model profiles under Settings: the list (Local first), and the form that adds one.
  import { onMount } from 'svelte'
  import Icon from './Icon.svelte'
  import LlmProfile from './LlmProfile.svelte'
  import LlmNotice from './LlmNotice.svelte'
  import { llm, refreshLlm, loadProviders } from './llm.svelte.js'

  let adding = $state(false)
  let made = $state('') // the profile just added: it opens to finish its setup
  onMount(() => {
    refreshLlm()
    loadProviders()
  })
  function done(id) {
    adding = false
    if (id) made = id
  }
</script>

<div class="stack">
  {#if !llm.loaded}
    {#if llm.failed}
      <div class="banner err" role="alert">
        <Icon name="alert" />
        <div class="tx"><b>Couldn’t load the profiles</b><span>The app didn’t answer. Try again in a moment.</span></div>
        <button type="button" class="btn" onclick={refreshLlm}><Icon name="retry" />Retry</button>
      </div>
    {:else}
      <div class="skeleton" aria-hidden="true"></div>
    {/if}
  {:else}
    <div class="card" role="list" aria-label="Language model profiles">
      {#each llm.profiles as p (p.id)}
        <div role="listitem"><LlmProfile profile={p} start={p.id === made} /></div>
      {/each}
    </div>
    {#if adding}
      <LlmProfile profile={null} onclose={done} />
    {:else}
      <div><button type="button" class="btn" onclick={() => (adding = true)}><Icon name="plus" />Add a profile</button></div>
    {/if}
    <LlmNotice more />
  {/if}
</div>

<style>
  .card { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-2xl); }
</style>
