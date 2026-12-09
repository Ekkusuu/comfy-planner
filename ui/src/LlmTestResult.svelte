<script>
  // The answer of "Test connection": it worked, or what went wrong and the next step. Provider trouble is said the same way
  // everywhere: a title, the provider's own words as the app gives them, then what to do.
  import Icon from './Icon.svelte'

  // result: {ok, kind, seconds, message}. profile: the tested one. onsignin, onmodel, onretry: the buttons of the next step.
  let { result, profile, onsignin, onmodel, onretry } = $props()
  const login = $derived(profile.kind === 'login')

  const TITLES = {
    login: () => (login ? 'Sign-in needed' : 'The key wasn’t accepted'),
    quota: () => 'No credit or allowance left',
    refused: () => 'The provider refused the request',
    model: () => 'Model not found',
    network: () => 'Can’t reach the provider',
    server: () => 'The provider had a problem',
    config: () => 'This profile needs a change',
  }
  const NEXT = {
    login: () => (login ? 'Sign in again, then test again.' : 'Remove the saved key and enter it again, or check the environment variable.'),
    quota: () => 'Wait a moment and test again, check the provider’s plan and credit, or use another profile.',
    refused: () => 'Try another model, or use another profile.',
    model: () => 'Choose another model from the list.',
    network: () => 'Check the internet connection, then test again.',
    server: () => 'Try again in a few minutes, or use another profile.',
    config: () => (profile.kind === 'local' ? 'Fix the paths under Local model, below, then test again.' : 'Fix what the message names in the settings above, then test again.'),
  }
  const title = $derived((TITLES[result.kind] ?? TITLES.server)())
  const next = $derived((NEXT[result.kind] ?? NEXT.server)())
</script>

{#if result.ok}
  <p class="ok" role="status"><span class="state"><span class="dot"></span>It works</span><span class="said">{result.message}</span>{#if result.seconds}<span class="mono time">{result.seconds} s</span>{/if}</p>
{:else}
  <div class="banner err" role="alert">
    <Icon name="alert" />
    <div class="tx">
      <b>{title}</b>
      <span class="said">{result.message}</span>
      <span class="next">{next}</span>
    </div>
    {#if result.kind === 'login' && login}
      <button type="button" class="btn sm" onclick={onsignin}>Sign in</button>
    {:else if result.kind === 'model'}
      <button type="button" class="btn sm" onclick={onmodel}>Choose a model</button>
    {:else if ['quota', 'network', 'server'].includes(result.kind)}
      <button type="button" class="btn sm" onclick={onretry}><Icon name="retry" />Test again</button>
    {/if}
  </div>
{/if}

<style>
  .ok { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 12px; font-size: var(--fs-sm); line-height: 1.45; }
  .said { color: var(--muted); overflow-wrap: anywhere; min-width: 0; }
  .time { color: var(--muted); }
  .banner { width: 100%; }
  .banner .tx { display: grid; gap: 2px; }
  .banner .tx .said { color: var(--text-soft); font-size: var(--fs-sm); }
  .banner .tx .next { color: var(--muted); font-size: var(--fs-sm); }
</style>
