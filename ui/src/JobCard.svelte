<script>
  import { untrack } from 'svelte'
  import Icon from './Icon.svelte'
  import FieldChip from './FieldChip.svelte'
  import DropZone from './DropZone.svelte'
  import InfoTip from './InfoTip.svelte'
  import PromptList from './PromptList.svelte'
  import WhyLine from './WhyLine.svelte'
  import Menu from './Menu.svelte'
  import CancelQuestion from './CancelQuestion.svelte'
  import { api } from './api.js'
  import { live, toast, toastError, workflowTitle, workflowLabel, blockingIssues, qualityPrefix, isUnwritten } from './store.svelte.js'
  import { displayName, sentence } from './names.js'
  import { autogrow } from './motion.js'

  // onrun(job) queues this job, onreplan(job) plans it again around its locks (both return a promise).
  // onremove(job, byKeyboard) removes a card with a way back; onabort(job) removes one that is being planned, at once.
  // batchRequest: the request of the batch card this card is open in, which already shows it.
  let { job, wf, delay = 0, batchRequest = '', onupdate, onrefresh, onremove, onabort, onduplicate, onrun, onreplan } = $props()
  const enterAfter = untrack(() => delay) // the entrance happens once: a later change of `delay` must not hide the card again

  const F = $derived(job.fields ?? {})
  const val = (name) => F[name]?.value
  const isLocked = (name) => F[name]?.source === 'locked'
  const slots = $derived(wf?.slots ?? {})
  const hasHires = $derived(!!slots.hires)
  const opt = $derived(live.options)
  const maxImages = $derived(live.config.max_images_per_job)
  const meta = $derived(job.meta ?? {})

  const busy = $derived(job.status === 'planning') // the planner is working on it (a re-plan keeps showing the old values)
  const fresh = $derived(busy && !Object.keys(F).length) // brand new card: nothing planned yet
  const planned = $derived(!!job.plan_id)
  const canReplan = $derived(!!job.description)
  const issues = $derived(job.issues ?? [])
  const blocking = $derived(blockingIssues(job))
  const promptIssues = $derived(issues.filter((i) => i.field === 'prompts'))
  const otherIssues = $derived(issues.filter((i) => i.field !== 'prompts'))
  const issuesFor = (...names) => issues.filter((i) => names.includes(i.field))
  const LABELS = { workflow: 'Workflow', loras: 'LoRAs', width: 'Size', height: 'Size', cfg: 'CFG', steps: 'Steps', sampler: 'Sampler', scheduler: 'Scheduler',
    seed: 'Seed', seed_strategy: 'Seed', hires: 'Hires', hires_steps: 'Hires', hires_denoise: 'Hires', negative: 'Negative', input_images: 'Input image', count: 'Images', prompts: 'Prompts', job: 'Job' }

  let detailsOpen = $state(false)

  // ----- the head: what the job is of leads; the workflow and the image count sit under it -----
  // Remove asks only while the planner is at work on the card, since that stops it
  let asking = $state(false)
  let menu = $state()
  const removal = { label: 'Remove', icon: 'x', danger: true, moves: true, run: (byKeyboard) => (busy ? (asking = true) : onremove(job, byKeyboard)) }
  const actions = $derived(busy ? [removal] : [{ label: 'Duplicate', icon: 'copy', run: () => onduplicate(job) }, removal])
  function keepPlanning() {
    asking = false
    menu?.focus()
  }
  $effect(() => {
    if (!busy) asking = false // planning ended while the question was open
  })
  const words = (s) => (s ?? '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')
  // the request is shown when it says more than the title above it, or than the batch around it
  const asked = $derived([job.description, batchRequest].some((s) => words(s) === words(meta.request)) ? '' : (meta.request ?? ''))

  // ----- saving: one request at a time per card; the backend keeps the fields a request doesn't mention -----
  let chain = Promise.resolve()
  function enqueue(call) {
    chain = chain.then(async () => {
      try {
        const result = await call()
        onupdate(result)
        const n = result?.removed_trigger_words?.prompts // a removed LoRA took its trigger words out of the prompts
        if (n) toast(`Removed its trigger words from ${n} prompt${n === 1 ? '' : 's'}`)
      } catch (e) {
        toastError(e)
        onrefresh()
      }
    })
    return chain
  }
  function save(changes, count) {
    const patch = {}
    for (const [k, c] of Object.entries(changes)) {
      patch[k] = c.raw ?? { value: c.value, source: c.locked ? 'locked' : 'auto', reason: c.locked ? 'set by hand' : (F[k]?.reason ?? '') }
    }
    if (count != null) patch.count = count
    return enqueue(() => api.patchJob(job.id, patch))
  }
  const setField = (name, value, locked = true) => save({ [name]: { value, locked } })
  /** Lock or unlock fields (names the job doesn't have are skipped). */
  function setLock(names, locked) {
    const have = names.filter((n) => n in F)
    if (have.length) enqueue(() => api.setLocks(job.id, { fields: have, locked }))
  }
  const lockedAll = (names) => {
    const have = names.filter((n) => n in F)
    return have.length > 0 && have.every(isLocked)
  }
  const toggle = (names) => setLock(names, !lockedAll(names))

  // ----- chips -----
  const tipFor = (names, auto) => {
    const f = F[names[0]]
    const bad = issuesFor(...names)[0]
    if (bad) return ['Check this', bad.message]
    if (f?.note) return ['Adjusted', f.note]
    if (f?.source === 'locked') return ['Locked by you', f.reason && f.reason !== 'set by hand' ? f.reason : 'Kept when you re-plan']
    return [planned ? 'Chosen by the LLM' : 'Workflow default', sentence(f?.reason) || auto]
  }
  const flagged = (...names) => issuesFor(...names).length > 0 || names.some((n) => F[n]?.note)
  const num = (v) => (v == null ? null : String(v)) // an unset value shows as a muted dash
  const loraName = (n) => displayName(n).name
  const loras = $derived(val('loras') ?? [])
  const loraEntries = $derived(new Map(live.loras.map((l) => [l.key, l]))) // covers for the chips
  const entryOf = (name) => loraEntries.get(name)
  const family = $derived(live.workflowCards.find((c) => c.key === job.workflow_id)?.family ?? null) // which LoRAs fit
  const w = $derived(val('width'))
  const h = $derived(val('height'))

  function saveLora(i, v, lock) {
    setField('loras', loras.map((l, j) => (j === i ? { ...l, weight: v.weight } : l)), lock)
  }
  const removeLora = (i) => setField('loras', loras.filter((_, j) => j !== i), isLocked('loras'))

  // ----- prompts: locked one by one (field.locks); every prompt locked = the whole field is locked -----
  const prompts = $derived(val('prompts') ?? [])
  const plocks = $derived(prompts.map((_, i) => F.prompts?.source === 'locked' || !!F.prompts?.locks?.[i]))
  const blank = $derived(prompts.flatMap((p, i) => (isUnwritten(p, qualityPrefix(job.workflow_id)) ? [i] : []))) // still to be written
  const blankImages = $derived(prompts.length === 1 && blank.length ? job.count : blank.length) // one prompt can serve every image
  const scene = $derived(meta.scene ?? null)
  const sceneLine = $derived(scene ? [scene.subjects, scene.outfit, scene.pose, scene.setting, scene.lighting].filter(Boolean).join(' · ') : '')
  const sceneRating = $derived(scene?.rating && scene.rating !== 'general' ? scene.rating : '')
  const ratingInPrompts = $derived(!!sceneRating && prompts.some((p) => p.split(',').map((t) => t.trim().toLowerCase()).includes(sceneRating)))
  const gaps = $derived(meta.wildcard_gaps ?? [])
  const sceneTitle = $derived('The concrete scene the prompts were written from. The rating is the tag written into the prompt; edit a prompt to remove it.')
  // why the prompts read as they do (their reasons, the scene, the wildcards): one toggle for all of it
  let showWhy = $state(false)
  const explained = $derived(!!scene || gaps.length > 0 || (F.prompts?.items ?? []).some((it) => it?.reason || it?.tagcheck?.length || it?.ideas?.used?.length))
  const promptsChange = (value, locks) => ({ raw: { value, locks, source: 'auto', reason: F.prompts?.reason ?? '' } })
  const savePrompts = (value, locks) => save({ prompts: promptsChange(value, locks) })
  const lockPrompt = (i, locked) => enqueue(() => api.setLocks(job.id, { prompts: [i], locked }))
  function setCount(n) {
    const np = [...prompts], nl = [...plocks]
    while (np.length < n) { np.push(np[np.length - 1] ?? ''); nl.push(false) }
    np.length = nl.length = n
    save({ prompts: promptsChange(np, nl) }, n)
  }

  // ----- workflow -----
  // the workflow is always the user's choice: a job made by Plan says so, and changing it here is another choice of yours
  const wfField = $derived(meta.workflow?.source === 'locked' ? { source: 'locked', reason: meta.workflow.reason ?? '' } : null)
  const choices = $derived(live.workflows.filter((x) => (x.runnable && x.kind !== 'tool') || x.id === job.workflow_id))
  async function chooseWorkflow(id) {
    if (!id || id === job.workflow_id) return
    try {
      const updated = await api.patchJob(job.id, { workflow_id: id }) // the re-plan below plans everything else for it
      onupdate(updated)
      await onreplan(updated)
    } catch (e) {
      toastError(e)
      onrefresh()
    }
  }

  // ----- details -----
  const strategy = $derived(val('seed_strategy') ?? 'random')
  let negDraft = $state(null)
  function commitNegative() {
    if (negDraft !== null && negDraft !== (val('negative') ?? '')) setField('negative', negDraft)
    negDraft = null
  }
  const clampNum = (v, lo, hi) => Math.min(Math.max(Number(v), lo), hi)
  function inlineNum(name, e, lo, hi, int) {
    const raw = e.currentTarget.value
    if (raw === '') return (e.currentTarget.value = val(name) ?? '')
    const v = clampNum(raw, lo, hi)
    setField(name, int ? Math.round(v) : v)
  }

  const imagesNeeded = $derived(slots.input_images ?? [])
  const inputImages = $derived(val('input_images') ?? [])
  function setImage(i, name) {
    const next = imagesNeeded.map((_, j) => (j === i ? name : inputImages[j] ?? ''))
    setField('input_images', next, true)
  }

  // What keeps the card from running, one line each and every line starts with the kind of thing it is about. Blocking ones come
  // first; only the first line is amber when you must act, the rest are quiet.
  const needs = $derived([
    ...(blank.length ? [{ field: 'prompts', blocking: true, message: blankImages === 1 ? `Image ${blank[0] + 1} has no prompt yet. This job is skipped until it does.` : `${blankImages} images have no prompt yet. This job is skipped until they do.` }] : []),
    ...otherIssues.map((i) => ({ field: i.field, blocking: i.severity === 'blocking', message: i.message, code: i.code })),
    ...promptIssues.map((i) => ({ field: 'prompts', blocking: i.severity === 'blocking', message: i.message })),
  ].sort((a, b) => b.blocking - a.blocking))
  const hasError = $derived(!!job.error && job.status === 'draft')
  const canRun = $derived(job.status === 'ready' && !blocking.length && !blank.length && prompts.length > 0)
  const loraText = $derived(loras.length ? loras.map((l) => `${loraName(l.name)} ${l.weight}`).join(', ') : 'None')
  const lockedPrompts = $derived(plocks.filter(Boolean).length)
</script>

{#snippet lockBtn(names, label)}
  <button class="lock-mini" class:on={lockedAll(names)} aria-pressed={lockedAll(names)} aria-label="{lockedAll(names) ? 'Unlock' : 'Lock'} {label}"
    title={lockedAll(names) ? 'Locked: a re-plan keeps it. Click to unlock.' : 'Lock it so a re-plan keeps it.'} onclick={() => toggle(names)}><Icon name={lockedAll(names) ? 'lock' : 'unlock'} /></button>
{/snippet}

{#snippet why(names, fallback = '')}
  <div class="whys"><WhyLine field={F[names[0]]} {fallback} issues={issuesFor(...names)} /></div>
{/snippet}

<section class="job arrive" class:busy style="animation-delay:{enterAfter}ms" data-job={job.id}>
  {#if busy}<span class="prog indet topbar" aria-hidden="true"><i></i></span>{/if}
  <div class="jh">
    <div class="jt">
      <h3 title={job.description ? undefined : workflowTitle(job.workflow_id)}>{job.description || workflowLabel(job.workflow_id)}</h3>
      <div class="jm">
        {#if job.description}<span class="jwf" title={workflowTitle(job.workflow_id)}>{workflowLabel(job.workflow_id)}</span>{/if}
        {#if fresh}
          <span class="chip ghost static">{job.count} {job.count === 1 ? 'image' : 'images'}</span>
        {:else}
          <FieldChip type="count" ghost lockable={false} display="{job.count} {job.count === 1 ? 'image' : 'images'}" value={job.count} min={1} max={maxImages} step={1} onsave={(v) => setCount(v)} />
          
        {/if}
      </div>
    </div>
    <div class="ja">
      {#if busy}
        <span class="working">{fresh ? 'Planning' : 'Re-planning around your locks'}</span>
      {:else}
        {#if blocking.length}<span class="badge draft"><Icon name="alert" />Needs attention</span>{/if}
        {#if canReplan}
          <button class="btn sm" onclick={() => onreplan(job)} title="Plan this job again. Everything you locked stays as it is."><Icon name="retry" />Re-plan</button>
        {/if}
        <button class="btn sm" onclick={() => onrun(job)} disabled={!canRun}><Icon name="play" />Run</button>
      {/if}
      <Menu bind:this={menu} label="Job actions" items={actions} buttonClass="icon-btn sm" />
    </div>
  </div>

  {#if asking && busy}
    <CancelQuestion question="Stop planning and remove this job?" keep="Keep planning" yes="Remove" icon="x" onkeep={keepPlanning} onyes={() => { asking = false; onabort(job) }} />
  {/if}

  {#if asked}<p class="asked"><span class="asked-label">You asked</span><span class="asked-text">{asked}</span></p>{/if}
  {#if job.error && job.status === 'draft'}
    <div class="need"><span class="msg"><Icon name="alert" /><b>Planning</b>{job.error}</span></div>
  {/if}

  {#if fresh}
    <div class="sk" aria-hidden="true"><i></i><i></i><i></i></div>
  {:else}
    <div class="cardbody" inert={busy}>
      {#if wf}
        <div class="chips">
          {#each loras as l, i (l.name)}
            <FieldChip type="lora" wide display={loraName(l.name)} value={l} {entryOf} locked={isLocked('loras')} flag={flagged('loras')} tip={l.named ? ['Named by you', 'You named this LoRA in the request'] : tipFor(['loras'], 'Suggested by the workflow')}
              onsave={(v, lock) => saveLora(i, v, lock)} onunlock={() => setLock(['loras'], false)} onremove={() => removeLora(i)} />
          {/each}
          {#if loras.length < live.config.max_loras}
            <FieldChip type="lora-add" {family} taken={loras.map((l) => l.name)} lockable={false} onsave={(v) => setField('loras', [...loras, v], true)} />
          {/if}
        </div>

        <div class="chips">
          {#if slots.width && slots.height}
            <FieldChip type="size" label="Size" display={w && h ? `${w}×${h}` : null} value={{ width: w, height: h }} locked={isLocked('width')} flag={flagged('width', 'height')} tip={tipFor(['width', 'height'], 'The workflow’s size')}
              onsave={(v, lock) => save({ width: { value: v.width, locked: lock }, height: { value: v.height, locked: lock } })} onunlock={() => setLock(['width', 'height'], false)} />
          {/if}
          {#if slots.size_follows_image}
            <span class="size-follows" title="This workflow edits your image and keeps its size (rounded to 32), so there is no size to set.">Size follows your image</span>
          {/if}
          {#if slots.cfg}
            <FieldChip type="number" label="CFG" display={num(val('cfg'))} value={val('cfg')} min={0} max={30} step={0.1} locked={isLocked('cfg')} flag={flagged('cfg')} tip={tipFor(['cfg'], 'The workflow’s CFG')}
              onsave={(v, lock) => setField('cfg', v, lock)} onunlock={() => setLock(['cfg'], false)} />
          {/if}
          {#if slots.steps}
            <FieldChip type="number" label="Steps" display={num(val('steps'))} value={val('steps')} min={1} max={200} step={1} locked={isLocked('steps')} flag={flagged('steps')} tip={tipFor(['steps'], 'The workflow’s step count')}
              onsave={(v, lock) => setField('steps', v, lock)} onunlock={() => setLock(['steps'], false)} />
          {/if}
          {#if slots.sampler}
            <FieldChip type="select" label="Sampler" display={num(val('sampler'))} value={val('sampler')} options={opt.samplers} locked={isLocked('sampler')} flag={flagged('sampler')} tip={tipFor(['sampler'], 'The workflow’s sampler')}
              onsave={(v, lock) => setField('sampler', v, lock)} onunlock={() => setLock(['sampler'], false)} />
          {/if}
        </div>
      {/if}

      {#if imagesNeeded.length}
        <div class="drops">
          {#each imagesNeeded as slot, i}
            <DropZone label={slot.label || `Input image ${i + 1}`} name={inputImages[i] || null} onchange={(n) => setImage(i, n)} />
          {/each}
        </div>
      {/if}

      {#each needs as need, i}
        <div class="need">
          <span class="msg" class:soft={hasError || i > 0 || !need.blocking}><Icon name="alert" /><b>{LABELS[need.field] ?? need.field}</b>{need.message}</span>
          {#if need.code === 'no_card'}<a class="pick" href="#/library">Open Library</a><a class="pick" href="#/settings">Open Settings</a>{/if}
        </div>
      {/each}

      {#if explained}
        <button class="disclose why-toggle" aria-expanded={showWhy} onclick={() => (showWhy = !showWhy)}><Icon name="chevright" />Why {prompts.length === 1 ? 'this prompt' : 'these prompts'}</button>
      {/if}
      {#if showWhy && scene}
        <div class="job-scene" title={sceneTitle}>
          {#if sceneRating}<span class="job-scene-rating">{sceneRating}</span>{/if}
          <span class="job-scene-text"><b>Scene</b> {sceneLine}</span>
          {#if sceneRating}<span class="job-scene-hint">{ratingInPrompts ? 'rating tag in the prompt' : 'rating not in the prompt'}</span>{/if}
        </div>
      {/if}
      {#if showWhy && gaps.length}
        <div class="job-scene" title="None of your enabled wildcard lists has entries for this part of the picture, so the model wrote it. Import or switch on a list that has some to draw from your own.">
          <span class="job-scene-hint">No wildcard list covers {new Intl.ListFormat('en').format(gaps)}; the model wrote {gaps.length === 1 ? 'it' : 'them'}.</span>
        </div>
      {/if}
      {#if prompts.length}
        <PromptList {prompts} why={showWhy} locks={plocks} items={F.prompts?.items ?? []} prefix={qualityPrefix(job.workflow_id)} onchange={savePrompts} onlock={lockPrompt} />
      {/if}

      {#if wf}
        <button class="disclose" aria-expanded={detailsOpen} onclick={() => (detailsOpen = !detailsOpen)}><Icon name="chevright" />Settings and reasons</button>
        <div class="details" class:open={detailsOpen}>
          <div>
            <dl class="dl">
              <dt>Workflow</dt>
              <dd>
                <div class="row">
                  {#if canReplan}
                    <span class="pick-wf">
                      <select class="select" aria-label="Workflow" value={job.workflow_id ?? ''} onchange={(e) => chooseWorkflow(e.currentTarget.value)}>
                        {#each choices as x}<option value={x.id} title={x.title}>{displayName(x.title).label}</option>{/each}
                      </select>
                    </span>
                  {:else}
                    <span title={workflowTitle(job.workflow_id)}>{workflowLabel(job.workflow_id)}</span>
                  {/if}
                </div>
                {#if wfField}<div class="whys"><WhyLine field={wfField} /></div>{/if}
              </dd>

              <dt>LoRAs</dt>
              <dd><div class="row"><span>{loraText}</span>{@render lockBtn(['loras'], 'LoRAs')}</div>{@render why(['loras'], 'Suggested by the workflow')}</dd>

              {#if slots.width && slots.height}
                <dt>Size</dt>
                <dd><div class="row"><span class="mono">{w && h ? `${w}×${h}` : '—'}</span>{@render lockBtn(['width', 'height'], 'size')}</div>{@render why(['width', 'height'], 'The workflow’s size')}</dd>
              {/if}
              {#if slots.cfg}
                <dt>CFG</dt>
                <dd><div class="row"><span class="mono">{num(val('cfg')) ?? '—'}</span>{@render lockBtn(['cfg'], 'CFG')}</div>{@render why(['cfg'], 'The workflow’s CFG')}</dd>
              {/if}
              {#if slots.steps}
                <dt>Steps</dt>
                <dd><div class="row"><span class="mono">{num(val('steps')) ?? '—'}</span>{@render lockBtn(['steps'], 'steps')}</div>{@render why(['steps'], 'The workflow’s step count')}</dd>
              {/if}
              {#if slots.sampler}
                <dt>Sampler</dt>
                <dd><div class="row"><span class="mono">{num(val('sampler')) ?? '—'}</span>{@render lockBtn(['sampler'], 'sampler')}</div>{@render why(['sampler'], 'The workflow’s sampler')}</dd>
              {/if}
              {#if slots.scheduler}
                <dt>Scheduler</dt>
                <dd>
                  <div class="row">
                    <span class="pick-sm">
                      {#if opt.schedulers.length}
                        <select class="select" aria-label="Scheduler" value={val('scheduler')} onchange={(e) => setField('scheduler', e.currentTarget.value)}>
                          {#each opt.schedulers.includes(val('scheduler')) ? opt.schedulers : [val('scheduler'), ...opt.schedulers] as o}<option value={o}>{o}</option>{/each}
                        </select>
                      {:else}
                        <span class="mono">{val('scheduler') ?? '—'}</span>
                      {/if}
                    </span>
                    {@render lockBtn(['scheduler'], 'scheduler')}
                  </div>
                  {@render why(['scheduler'], 'The workflow’s scheduler')}
                </dd>
              {/if}

              <dt>Seed<InfoTip text="The seed is the random starting noise. Random gives each image a new one, Fixed reuses one so you can compare changes, Increment adds one per image." /></dt>
              <dd>
                <div class="row">
                  <span class="seg" role="radiogroup" aria-label="Seed strategy">
                    {#each [['random', 'Random'], ['fixed', 'Fixed'], ['increment', 'Increment']] as [k, l]}
                      <button role="radio" aria-checked={strategy === k} onclick={() => k !== strategy && setField('seed_strategy', k)}>{l}</button>
                    {/each}
                  </span>
                  {#if strategy !== 'random'}
                    <input class="field num mini" type="number" min="0" step="1" aria-label="Seed" value={val('seed') ?? 0} onchange={(e) => inlineNum('seed', e, 0, 2 ** 53, true)} />
                  {/if}
                  {@render lockBtn(['seed_strategy', 'seed'], 'seed')}
                </div>
                {@render why(['seed_strategy'], 'New seed per image')}
              </dd>

              {#if hasHires}
                <dt>Hires pass<InfoTip text="Redraws the image larger for more detail, and takes longer. Denoise is how much that second pass may change the image, from 0 to 1." /></dt>
                <dd>
                  <div class="row">
                    <button class="switch" role="switch" aria-checked={!!val('hires')} aria-label="Hires pass" onclick={() => setField('hires', !val('hires'))}></button>
                    {#if val('hires')}
                      <label class="row tight muted">Steps <input class="field num mini" type="number" min="1" max="200" value={val('hires_steps') ?? ''} onchange={(e) => inlineNum('hires_steps', e, 1, 200, true)} /></label>
                      <label class="row tight muted">Denoise <input class="field num mini" type="number" min="0" max="1" step="0.05" value={val('hires_denoise') ?? ''} onchange={(e) => inlineNum('hires_denoise', e, 0, 1, false)} /></label>
                    {:else}
                      <span class="muted">Off</span>
                    {/if}
                    {@render lockBtn(['hires', 'hires_steps', 'hires_denoise'], 'hires settings')}
                  </div>
                  {@render why(['hires'], 'The workflow’s hires setting')}
                </dd>
              {/if}

              <dt>Negative<InfoTip text="What to keep out of the image. It starts from the workflow's own negative, minus any tags you removed in Settings." /></dt>
              <dd>
                <div class="row top">
                  <textarea class="textarea" rows="2" aria-label="Negative prompt" value={negDraft ?? val('negative') ?? ''} use:autogrow oninput={(e) => (negDraft = e.currentTarget.value)} onblur={commitNegative} placeholder="Nothing to avoid"></textarea>
                  {@render lockBtn(['negative'], 'negative prompt')}
                </div>
                {@render why(['negative'], 'The workflow’s own negative')}
              </dd>

              <dt>Prompts</dt>
              <dd>
                <div class="row"><span>{prompts.length} {prompts.length === 1 ? 'prompt' : 'prompts'}{lockedPrompts ? `, ${lockedPrompts} locked` : ''}</span>{@render lockBtn(['prompts'], 'all prompts')}</div>
                {@render why(['prompts'], '')}
              </dd>
            </dl>
          </div>
        </div>
      {/if}
    </div>
  {/if}
</section>
