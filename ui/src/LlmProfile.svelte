<script>
  // One language model profile: a row (name, where it runs, its state, the next step) that opens into its settings. With no
  // `profile` it is the form for a new one. Profiles are saved on their own, apart from the page's Save changes bar: they live
  // in the app, and every change here is applied at once.
  import { tick, untrack } from 'svelte'
  import Icon from './Icon.svelte'
  import SettingRow from './SettingRow.svelte'
  import LlmKey from './LlmKey.svelte'
  import LlmLogin from './LlmLogin.svelte'
  import LlmTestResult from './LlmTestResult.svelte'
  import { api } from './api.js'
  import { llm, refreshLlm, stateOf, switchProfile, destination, providerName, LEVELS, levelLabel, nearest } from './llm.svelte.js'
  import { toast, toastError, toastLoadError } from './store.svelte.js'
  import { takeFocus } from './motion.js'

  // start: open when shown (the profile that was just made). onclose(id): the new-profile form is done (id of the profile made).
  let { profile = null, start = false, onclose } = $props()

  const first = untrack(() => ({ profile, start })) // what it was shown with; the row follows `profile` after that
  const isNew = $derived(!profile)
  const uid = `p-${first.profile?.id ?? 'new'}`
  const KEYS = ['name', 'provider', 'model', 'thinking', 'temperature', 'max_tokens', 'base_url', 'api_key_env']
  const fromProfile = (p) => Object.fromEntries(KEYS.map((k) => [k, p[k] ?? (k === 'thinking' ? 'off' : '')]))
  const same = (a, b) => KEYS.every((k) => (a[k] ?? '') === (b[k] ?? ''))

  let open = $state(!first.profile || first.start)
  let mounted = $state(!first.profile || first.start) // the form is made on first opening, and kept
  let base = $state(first.profile ? fromProfile(first.profile) : { name: '', provider: '', model: '', thinking: 'off', temperature: null, max_tokens: null, base_url: '', api_key_env: '' })
  let d = $state({ ...untrack(() => base) })
  let errs = $state({}) // field -> { msg, at }: shown until that field is edited
  let saving = $state(false)
  let advanced = $state(false)
  let keyText = $state('') // a key typed for a profile that is not made yet
  let asking = $state(false) // "Delete this profile?"
  let testing = $state(false)
  let result = $state(null)
  let using = $state(false)
  let modelInput = $state()
  let login = $state() // the sign-in block, so the row can start it

  // the profile just added opens to finish its setup (it is shown a moment before the page says which one it is)
  $effect(() => {
    if (start) mounted = open = true
  })
  // A refreshed profile brings its saved values in, unless there are edits waiting.
  $effect(() => {
    if (!profile) return
    const next = fromProfile(profile)
    untrack(() => {
      if (same(d, base)) d = { ...next }
      base = next
    })
  })

  const dirty = $derived(isNew ? [] : KEYS.filter((k) => (d[k] ?? '') !== (base[k] ?? '')))
  const err = (k) => (errs[k] && errs[k].at === JSON.stringify(d[k]) ? errs[k].msg : '')
  const spec = $derived(llm.providers.find((p) => p.id === d.provider))
  const kind = $derived(profile?.kind ?? spec?.kind ?? '')
  const custom = $derived(d.provider === 'custom')
  const providerChanged = $derived(!isNew && d.provider !== base.provider)
  const groups = $derived([
    ['With an API key', llm.providers.filter((p) => p.kind === 'api_key' && p.id !== 'custom')],
    ['With a subscription', llm.providers.filter((p) => p.kind === 'login')],
    ['Your own server', llm.providers.filter((p) => p.id === 'custom')],
  ])

  // ----- models -----
  let models = $state({ list: [], message: '', loading: false, error: '' })
  const canList = $derived(!!profile && !providerChanged && (profile.kind === 'login' ? !!profile.login?.signed_in : profile.provider === 'custom' || profile.key?.source !== 'none'))
  const listKey = $derived(profile ? [profile.provider, profile.base_url, canList, profile.key?.source, profile.login?.signed_in].join('|') : '')
  async function loadModels(refresh = false) {
    if (!profile) return
    models.loading = true
    models.error = ''
    try {
      const r = await api.profileModels(profile.id, refresh)
      models = { list: r.models, message: r.message, loading: false, error: '' }
    } catch (e) {
      models = { list: [], message: '', loading: false, error: e.offline ? '' : e.message }
      if (e.offline) toastLoadError(e)
    }
  }
  let listedFor = ''
  $effect(() => {
    if (mounted && canList && listKey !== listedFor) {
      listedFor = listKey
      untrack(() => loadModels())
    }
  })
  const options = $derived(isNew || providerChanged ? (spec?.known_models ?? []).map((id) => ({ id, name: id })) : models.list)
  const modelHint = $derived.by(() => {
    if (isNew) return spec?.known_models?.length ? 'Pick a name, or type any model the provider offers.' : 'Type the model name. The provider’s own list loads once the profile is added.'
    if (providerChanged) return 'Save the new provider to load its models. You can type a name now.'
    if (models.loading) return 'Loading the model list…'
    if (models.error) return `Couldn’t load the list. ${models.error} Type the model name instead.`
    if (!canList) return `${kind === 'login' ? 'Sign in' : 'Add a key'} to load the list. You can also type a model name.`
    if (models.message) return models.message
    if (models.list.length) return `${models.list.length} ${models.list.length === 1 ? 'model' : 'models'} from ${destination(profile)}. You can also type another name.`
    return 'Type the model name.'
  })

  // ----- thinking: only the levels this model can do -----
  const levels = $derived.by(() => {
    const hit = !isNew && !providerChanged && models.list.find((m) => m.id === d.model)
    if (hit?.thinking?.length) return hit.thinking
    if (profile && !providerChanged && d.model === base.model && profile.thinking_levels?.length) return profile.thinking_levels
    return LEVELS
  })
  const level = $derived(nearest(levels, d.thinking))

  // ----- saving -----
  function showFields(fields) {
    const shown = Object.entries(fields).filter(([k]) => KEYS.includes(k) || k === 'api_key')
    errs = Object.fromEntries(shown.map(([k, msg]) => [k, { msg, at: JSON.stringify(d[k]) }]))
    if (shown.some(([k]) => k === 'temperature' || k === 'max_tokens')) advanced = true
    for (const [k, msg] of Object.entries(fields)) if (!shown.some(([s]) => s === k)) toastError(new Error(msg))
  }
  const body = (keys) => Object.fromEntries(keys.map((k) => [k, k === 'thinking' ? level : d[k] === '' ? (k === 'temperature' || k === 'max_tokens' ? null : '') : d[k]]))

  async function save() {
    saving = true
    errs = {}
    try {
      const { key_removed, ...saved } = await api.updateProfile(profile.id, body(dirty))
      base = fromProfile(saved)
      d = { ...base }
      await refreshLlm()
      toast(key_removed ? 'Profile saved. Its saved key was removed' : 'Profile saved')
    } catch (e) {
      if (e.fields) showFields(e.fields)
      else toastError(e)
    } finally {
      saving = false
    }
  }
  const canCreate = $derived(!!d.name.trim() && !!d.provider && (!custom || !!d.base_url.trim()))
  async function create() {
    saving = true
    errs = {}
    try {
      const keys = KEYS.filter((k) => !['temperature', 'max_tokens'].includes(k) || d[k] !== null).filter((k) => (k === 'base_url' ? custom : true))
      const made = await api.createProfile(Object.fromEntries(Object.entries(body(keys)).filter(([, v]) => v !== '' && v !== null)))
      const typed = keyText.trim()
      keyText = ''
      if (typed) {
        try {
          await api.setKey(made.id, typed)
        } catch (e) {
          toastError(new Error(`The profile was added, but the key wasn’t saved. ${e.fields?.api_key ?? e.message}`))
        }
      }
      await refreshLlm()
      toast('Profile added')
      onclose?.(made.id)
    } catch (e) {
      if (e.fields) showFields(e.fields)
      else toastError(e)
    } finally {
      saving = false
    }
  }
  function discard() {
    d = { ...base }
    errs = {}
  }
  async function remove() {
    try {
      await api.deleteProfile(profile.id)
      await refreshLlm()
      toast('Profile deleted')
    } catch (e) {
      asking = false
      toastError(e)
    }
  }

  // ----- the row -----
  const look = $derived(profile ? stateOf(profile) : null)
  const needsLogin = $derived(profile?.kind === 'login' && !profile.login?.signed_in)
  const needsKey = $derived(profile?.kind === 'api_key' && profile.provider !== 'custom' && profile.key?.source === 'none')
  const meta = $derived(
    profile
      ? [providerName(profile) !== profile.name && providerName(profile), profile.kind === 'local' ? profile.model : profile.model || 'No model chosen', profile.thinking_levels?.length > 1 && profile.model ? `Thinking ${profile.thinking}` : ''].filter(Boolean).join(' · ')
      : '',
  )
  async function show(then) {
    mounted = open = true
    await tick()
    then?.()
  }
  async function use() {
    using = true
    await switchProfile(profile.id)
    using = false
  }
  const signIn = () => show(() => login?.start())
  const addKey = () => show(() => document.getElementById(`${uid}-key`)?.focus())
  const chooseModel = () => show(() => modelInput?.focus())

  async function test() {
    testing = true
    result = null
    try {
      result = await api.testProfile(profile.id)
    } catch (e) {
      if (e.offline) toastLoadError(e)
      else result = { ok: false, kind: 'server', message: e.message }
    } finally {
      testing = false
    }
  }
  const sharing = $derived(profile?.kind === 'login' ? llm.profiles.filter((p) => p.provider === profile.provider).length : 0)
</script>

{#snippet testBlock()}
  <div class="test">
    <div class="tline">
      <button type="button" class="btn" onclick={test} disabled={testing || dirty.length > 0}>
        {#if testing}<span class="spin" style="display:grid"><Icon name="loader" /></span>Testing{:else}Test connection{/if}
      </button>
      {#if dirty.length}<span class="note">Save your changes to test them.</span>{/if}
    </div>
    {#if result}<LlmTestResult {result} {profile} onsignin={signIn} onmodel={chooseModel} onretry={test} />{/if}
  </div>
{/snippet}

{#snippet form()}
  {#if profile?.kind === 'local'}
    <div class="localp">
      <p class="note">The built-in model. It runs on this PC with llama.cpp, only while planning, then makes room for ComfyUI. Choose the model and change its settings under Local model, below.</p>
      {@render testBlock()}
    </div>
  {:else}
    <SettingRow label="Provider" id="{uid}-provider" changed={dirty.includes('provider')} error={err('provider')}
      hint={providerChanged && profile.key?.stored ? 'Changing the provider removes the saved key: a key is only sent to the provider it was entered for.' : custom ? '' : spec?.note ?? ''}>
      <select class="select" id="{uid}-provider" bind:value={d.provider} style="max-width:360px">
        {#if !d.provider}<option value="" disabled>Choose a provider</option>{/if}
        {#each groups as [label, list]}
          {#if list.length}<optgroup {label}>{#each list as p}<option value={p.id}>{p.label}</option>{/each}</optgroup>{/if}
        {/each}
      </select>
    </SettingRow>
    <SettingRow label="Name" id="{uid}-name" changed={dirty.includes('name')} error={err('name')} hint="Shown in the list and in the switcher on Plan.">
      <input class="field" id="{uid}-name" bind:value={d.name} maxlength="60" spellcheck="false" style="max-width:360px" />
    </SettingRow>
    {#if custom}
      <SettingRow label="Address" id="{uid}-url" changed={dirty.includes('base_url')} error={err('base_url')}
        hint="A server that speaks the OpenAI Chat Completions format. https:// only, or http:// for a server on this PC.">
        <input class="field mono" id="{uid}-url" bind:value={d.base_url} placeholder="http://127.0.0.1:1234/v1" spellcheck="false" autocomplete="off" />
      </SettingRow>
    {/if}
    {#if kind === 'api_key'}
      <SettingRow label="API key" id="{uid}-key" error={err('api_key')}
        hint={custom ? 'Optional. A server on this PC may need none.' : 'Stored encrypted on this PC and never shown again.'}>
        <LlmKey {profile} bind:value={keyText} id="{uid}-key" />
      </SettingRow>
      <SettingRow label="Environment variable" id="{uid}-env" changed={dirty.includes('api_key_env')} error={err('api_key_env')}
        hint="Or read the key from a Windows user environment variable. A saved key is used first.">
        <div class="envline">
          <input class="field mono" id="{uid}-env" bind:value={d.api_key_env} placeholder={spec?.env_hint || 'MY_API_KEY'} spellcheck="false" autocomplete="off" />
          {#if profile?.api_key_env && !dirty.includes('api_key_env')}
            <span class="state"><span class="dot" class:wait={!profile.key?.env_found}></span>{profile.key?.env_found ? 'Found' : 'Not found'}</span>
          {/if}
        </div>
      </SettingRow>
    {:else if kind === 'login'}
      <SettingRow label="Account" id="{uid}-account">
        {#if profile}
          <LlmLogin bind:this={login} provider={profile.provider} label={destination(profile)} shared={sharing} />
        {:else}
          <p class="note">You sign in once the profile is added.</p>
        {/if}
      </SettingRow>
    {/if}
    {#if d.provider}
      <SettingRow label="Model" id="{uid}-model" changed={dirty.includes('model')} error={err('model')} hint={modelHint}>
        <div class="envline">
          <input class="field" id="{uid}-model" bind:this={modelInput} bind:value={d.model} list="{uid}-models" spellcheck="false" autocomplete="off" placeholder="Model name" />
          <button type="button" class="icon-btn" onclick={() => loadModels(true)} disabled={!canList || models.loading} aria-label="Refresh the model list" title="Refresh the model list">
            {#if models.loading}<span class="spin" style="display:grid"><Icon name="loader" /></span>{:else}<Icon name="retry" />{/if}
          </button>
          <datalist id="{uid}-models">{#each options as m}<option value={m.id}>{m.name !== m.id ? m.name : ''}</option>{/each}</datalist>
        </div>
      </SettingRow>
      <SettingRow label="Thinking" id="{uid}-think" changed={dirty.includes('thinking')} error={err('thinking')}
        tip="How much the model reasons before it answers. More is slower and uses more of your allowance. Planning is usually fine with Off or Low."
        hint={levels.length < 2 ? 'This model has no thinking setting.' : isNew ? 'A level the model can’t do is replaced by the nearest one it can.' : ''}>
        {#if levels.length > 1}
          <div class="seg" role="group" aria-label="Thinking" id="{uid}-think">
            {#each levels as l}<button type="button" aria-pressed={level === l} onclick={() => (d.thinking = l)}>{levelLabel(l)}</button>{/each}
          </div>
        {/if}
      </SettingRow>
      <div class="adv">
        <button type="button" class="disclose" aria-expanded={advanced} onclick={() => (advanced = !advanced)}><Icon name="chevright" />Advanced</button>
        <div class="details" class:open={advanced}>
          <div>
            <SettingRow label="Temperature" id="{uid}-temp" changed={dirty.includes('temperature')} error={err('temperature')} hint="From 0 to 2. Leave it empty to use the provider’s own setting.">
              <input class="field num" id="{uid}-temp" type="number" min="0" max="2" step="0.05" bind:value={d.temperature} />
            </SettingRow>
            <SettingRow label="Longest reply" id="{uid}-tokens" changed={dirty.includes('max_tokens')} error={err('max_tokens')} hint="Tokens. Leave it empty to use the provider’s own limit.">
              <input class="field num" id="{uid}-tokens" type="number" min="16" step="100" bind:value={d.max_tokens} />
            </SettingRow>
          </div>
        </div>
      </div>
    {/if}
    <div class="pfoot">
      {#if profile}{@render testBlock()}{/if}
      <span class="spacer"></span>
      {#if isNew}
        <button type="button" class="btn" onclick={() => onclose?.()}>Cancel</button>
        <button type="button" class="btn" onclick={create} disabled={!canCreate || saving}>{#if saving}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}Add profile</button>
      {:else if asking}
        <span class="ask" role="alert">Delete this profile?</span>
        <button type="button" class="btn" use:takeFocus onclick={() => (asking = false)} onkeydown={(e) => e.key === 'Escape' && (e.stopPropagation(), (asking = false))}>Cancel</button>
        <button type="button" class="btn danger armed" onclick={remove}>Delete</button>
      {:else}
        <button type="button" class="btn danger" onclick={() => (asking = true)} disabled={profile.active} title={profile.active ? 'This profile is in use. Switch to another one first.' : undefined}>Delete</button>
        {#if dirty.length}<button type="button" class="btn" onclick={discard} disabled={saving}>Discard</button>{/if}
        <button type="button" class="btn" onclick={save} disabled={!dirty.length || saving}>{#if saving}<span class="spin" style="display:grid"><Icon name="loader" /></span>{/if}Save changes</button>
      {/if}
    </div>
  {/if}
{/snippet}

{#if isNew}
  <section class="card" aria-label="New profile">
    <h3 class="newhead">New profile</h3>
    {@render form()}
  </section>
{:else}
  <div class="prof" class:active={profile.active}>
    <div class="prow">
      <button type="button" class="toggle" aria-expanded={open} aria-controls="{uid}-panel" onclick={() => (mounted = open = !open)}>
        <span class="turn" class:open><Icon name="chevright" /></span>
        <span class="ptext">
          <span class="pname">{profile.name}{#if profile.active}<span class="badge ok">In use</span>{/if}</span>
          <span class="pmeta">{meta}</span>
        </span>
      </button>
      <span class="state" class:warn={look.warn}><span class="dot" class:off={look.warn}></span>{look.word}</span>
      <span class="pact">
        {#if profile.active}
          <span class="pact-fill" aria-hidden="true"></span>
        {:else if profile.ready}
          <button type="button" class="btn sm" onclick={use} disabled={using}>Use</button>
        {:else if needsLogin}
          <button type="button" class="btn sm" onclick={signIn}>Sign in</button>
        {:else if needsKey}
          <button type="button" class="btn sm" onclick={addKey}>Add key</button>
        {:else if profile.kind !== 'local' && !profile.model}
          <button type="button" class="btn sm" onclick={chooseModel}>Choose model</button>
        {/if}
      </span>
    </div>
    <div class="details" class:open id="{uid}-panel">
      <div>{#if mounted}<div class="pbody">{@render form()}</div>{/if}</div>
    </div>
  </div>
{/if}

<style>
  .prof { border-top: 1px solid var(--line); }
  .prof:first-child { border-top: 0; }
  .prow { display: grid; grid-template-columns: minmax(0, 1fr) auto 104px; align-items: center; gap: 8px 16px; padding: 10px 16px 10px 8px; }
  .toggle { display: flex; align-items: center; gap: 4px; min-width: 0; padding: 4px 8px 4px 4px; border-radius: var(--r-lg); text-align: left; color: var(--muted); transition: background 0.2s var(--ease), color 0.2s var(--ease); }
  .toggle:hover { background: var(--raised); color: var(--text); }
  .toggle:focus-visible { outline-offset: -2px; }
  .turn { padding: 0 4px; }
  .ptext { display: grid; gap: 1px; min-width: 0; }
  .pname { display: flex; align-items: center; gap: 8px; color: var(--text); font-weight: 500; }
  .pmeta { color: var(--muted); font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pact { display: flex; justify-content: flex-end; }
  .pact .btn { width: 100%; }
  .adv { border-top: 1px solid var(--line); padding: 2px 16px 0; }
  .adv .details :global(.row) { margin: 0 -16px; }
  .pbody { border-top: 1px solid var(--line); background: var(--bg); border-radius: 0 0 var(--r-2xl) var(--r-2xl); }
  .prof:last-child .pbody { border-radius: 0 0 calc(var(--r-2xl) - 1px) calc(var(--r-2xl) - 1px); }
  .localp { display: grid; gap: 12px; padding: 14px 16px 16px; }
  .note { color: var(--muted); font-size: var(--fs-sm); line-height: 1.45; max-width: 64ch; }
  .newhead { padding: 14px 16px 12px; font-size: var(--fs-lg); font-weight: 600; }
  .envline { display: flex; align-items: center; gap: 8px; width: 100%; }
  .envline .field { flex: 1; max-width: 360px; }
  .pfoot { display: flex; align-items: flex-start; flex-wrap: wrap; gap: 8px; padding: 12px 16px 14px; border-top: 1px solid var(--line); }
  .pfoot > .btn, .pfoot > .ask { margin-top: 0; }
  .ask { align-self: center; color: var(--text-soft); }
  .test { display: grid; gap: 10px; min-width: 0; flex: 1 1 360px; }
  .tline { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .card { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-2xl); }
  @media (max-width: 700px) {
    .prow { grid-template-columns: minmax(0, 1fr) auto; }
    .pact { grid-column: 1 / -1; justify-content: flex-start; padding-left: 40px; }
    .pact .btn { width: auto; }
  }
</style>
