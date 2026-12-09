<script>
  // The API key of a profile. A saved key is never shown back: the app says "Saved" and offers Remove. Until one is saved
  // there is a field; once it is sent the field is emptied, so the key is not kept in the page, in storage or in an address.
  // For a profile that does not exist yet (`profile` null) the parent sends the key after the profile is made.
  import Icon from './Icon.svelte'
  import { api } from './api.js'
  import { refreshLlm } from './llm.svelte.js'
  import { toast, toastError } from './store.svelte.js'

  let { profile = null, value = $bindable(''), id = 'key' } = $props()
  const stored = $derived(!!profile?.key?.stored)
  let busy = $state(false)
  let error = $state('')

  async function save() {
    if (!value.trim() || busy) return
    busy = true
    error = ''
    try {
      await api.setKey(profile.id, value)
      value = ''
      await refreshLlm()
      toast('Key saved')
    } catch (e) {
      if (e.fields?.api_key) error = e.fields.api_key
      else toastError(e)
    } finally {
      busy = false
    }
  }
  async function remove() {
    busy = true
    try {
      await api.deleteKey(profile.id)
      await refreshLlm()
      toast('Key removed')
    } catch (e) {
      toastError(e)
    } finally {
      busy = false
    }
  }
</script>

{#if stored}
  <div class="line">
    <span class="state" id={id}><span class="dot"></span>Saved</span>
    <button type="button" class="btn sm" onclick={remove} disabled={busy}>Remove</button>
  </div>
{:else}
  <div class="line">
    <input class="field mono" {id} type="password" autocomplete="new-password" spellcheck="false" placeholder="Paste the key" aria-label="API key" aria-invalid={error ? 'true' : undefined}
      bind:value oninput={() => (error = '')} onkeydown={(e) => profile && e.key === 'Enter' && save()} />
    {#if profile}
      <button type="button" class="btn sm" onclick={save} disabled={busy || !value.trim()}>{#if busy}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}Save key</button>
    {/if}
  </div>
  {#if error}<p class="err" role="alert">{error}</p>{/if}
{/if}

<style>
  .line { display: flex; align-items: center; gap: 8px; width: 100%; min-height: 32px; }
  .line .field { flex: 1; max-width: 360px; }
  .err { color: var(--red); font-size: var(--fs-sm); line-height: 1.45; }
</style>
