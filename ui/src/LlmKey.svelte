<script>
  // Connecting with an API key: paste it (it is saved encrypted on this PC and never shown again), or name the Windows user environment
  // variable that holds it. The app checks it by asking the provider for its models; a refusal is said here and nothing is saved.
  // The field is emptied once the key is sent, so the key is not kept in the page, in storage or in an address.
  // A custom server also has an address and its key is optional.
  import Icon from './Icon.svelte'
  import { api } from './api.js'

  let { provider, method, onconnected } = $props() // provider: an entry of llm.providers; method: its "key" way
  const custom = $derived(method.needs_base_url)
  let key = $state('')
  let env = $state('')
  let address = $state('')
  let busy = $state('') // '' | 'key' | 'env': which Connect is checking
  let error = $state({}) // field -> what is wrong: key, env, address, or '' for the provider's own words

  const ready = $derived(!busy && (!custom || address.trim()) && (custom || key.trim()))
  const readyEnv = $derived(!busy && (!custom || address.trim()) && env.trim())

  async function connect(how) {
    busy = how
    error = {}
    const body = how === 'env' ? { vendor: provider.id, method: 'env', env: env.trim() } : { vendor: provider.id, method: 'key', api_key: key.trim() }
    if (custom) body.base_url = address.trim()
    try {
      const done = await api.connect(body)
      key = '' // the key was sent: nothing of it stays here
      onconnected(done)
    } catch (e) {
      const f = e.fields ?? {}
      error = { key: f.api_key, env: f.env, address: f.base_url, other: Object.keys(f).length ? '' : e.message }
      if (!e.fields && e.offline) error = { other: e.message }
    } finally {
      busy = ''
    }
  }
</script>

<div class="key">
  {#if custom}
    <div class="fld">
      <label for="ck-addr">Address</label>
      <input class="field mono" id="ck-addr" data-focus placeholder="https://example.com/v1" spellcheck="false" autocomplete="off" aria-invalid={error.address ? 'true' : undefined}
        bind:value={address} oninput={() => (error.address = '')} />
      {#if error.address}<p class="err" role="alert">{error.address}</p>{:else}<p class="note">Any server that speaks the OpenAI chat format. https, or http for a server on this PC.</p>{/if}
    </div>
  {/if}
  <div class="fld">
    <label for="ck-key">API key{custom ? ' (optional)' : ''}</label>
    <input class="field mono" id="ck-key" data-focus={custom ? undefined : ''} type="password" autocomplete="new-password" spellcheck="false" placeholder="Paste the key" aria-invalid={error.key ? 'true' : undefined}
      bind:value={key} oninput={() => (error.key = '')} onkeydown={(e) => e.key === 'Enter' && ready && connect('key')} />
    {#if error.key}<p class="err" role="alert">{error.key}</p>{:else}<p class="note">Saved encrypted on this PC. It is never shown again.</p>{/if}
  </div>
  {#if error.other && busy === '' && !error.env}<p class="err" role="alert"><Icon name="alert" />{error.other}</p>{/if}
  <div class="line">
    <button type="button" class="btn primary" onclick={() => connect('key')} disabled={!ready}>
      {#if busy === 'key'}<span class="spin" style="display:grid"><Icon name="loader" /></span>Checking{:else}Connect{/if}
    </button>
  </div>

  <details class="fold">
    <summary class="disclose">Use an environment variable instead</summary>
    <div class="env">
      <p class="note">Name the Windows user environment variable that holds the key. The app reads it when it needs it and saves nothing.</p>
      <div class="fld">
        <label for="ck-env">Variable name</label>
        <div class="line">
          <input class="field mono" id="ck-env" placeholder={method.env_hint || 'MY_API_KEY'} spellcheck="false" autocomplete="off" aria-invalid={error.env ? 'true' : undefined}
            bind:value={env} oninput={() => (error.env = '')} onkeydown={(e) => e.key === 'Enter' && readyEnv && connect('env')} />
          <button type="button" class="btn" onclick={() => connect('env')} disabled={!readyEnv}>
            {#if busy === 'env'}<span class="spin" style="display:grid"><Icon name="loader" /></span>Checking{:else}Connect{/if}
          </button>
        </div>
        {#if error.env}<p class="err" role="alert">{error.env}</p>{/if}
      </div>
    </div>
  </details>
</div>

<style>
  .key { display: grid; gap: 14px; width: 100%; }
  .fld { display: grid; gap: 6px; }
  .fld label { color: var(--text-soft); font-size: var(--fs-md); }
  .fld .field { width: 100%; }
  .line { display: flex; align-items: center; gap: 8px; }
  .line .field { flex: 1; }
  .env { display: grid; gap: 10px; padding: 4px 0 6px; }
  .note { color: var(--muted); font-size: var(--fs-sm); line-height: 1.45; max-width: 60ch; }
  .err { display: flex; gap: 8px; align-items: flex-start; color: var(--red); font-size: var(--fs-sm); line-height: 1.45; max-width: 60ch; }
  .err :global(svg.i) { flex: none; margin-top: 2px; }
</style>
