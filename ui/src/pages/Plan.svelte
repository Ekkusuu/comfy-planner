<script>
  import { onMount, tick } from 'svelte'
  import Icon from '../Icon.svelte'
  import InfoTip from '../InfoTip.svelte'
  import ComfyStatus from '../ComfyStatus.svelte'
  import JobCard from '../JobCard.svelte'
  import DropZone from '../DropZone.svelte'
  import WorkflowPicker from '../WorkflowPicker.svelte'
  import QueueRow from '../QueueRow.svelte'
  import BatchRow from '../BatchRow.svelte'
  import BatchCard from '../BatchCard.svelte'
  import RequestBox from '../RequestBox.svelte'
  import PlanStatus from '../PlanStatus.svelte'
  import PlanStart from '../PlanStart.svelte'
  import QueuedPlan from '../QueuedPlan.svelte'
  import RunSummary from '../RunSummary.svelte'
  import LlmSwitcher from '../LlmSwitcher.svelte'
  import LlmNotice from '../LlmNotice.svelte'
  import { api } from '../api.js'
  import { live, go, toast, toastError, toastLoadError, upsertJob, removeWithUndo, removeNow, leaving, getWorkflow, refreshJobs, refreshPlans, prefill, activePlans, isActivePlan, blockingIssues, unwrittenAt, qualityPrefix, planWorkflows, groupJobs, queueEntries, entryState } from '../store.svelte.js'
  import { leave, intoView, arriveAgain } from '../motion.js'
  import { displayName } from '../names.js'

  const drafts = $derived(live.jobs.filter((j) => (j.status === 'ready' || j.status === 'draft' || j.status === 'planning') && !leaving.includes(j.id)))
  const runnable = $derived(live.workflows.filter((w) => w.runnable && w.kind !== 'tool')) // an image tool takes no request
  const cards = $derived(groupJobs(drafts)) // a request that gave several jobs is one batch card
  const sideJobs = $derived(queueEntries().filter((e) => ['running', 'queued'].includes(entryState(e))).slice(0, 6))
  const plannable = $derived(planWorkflows().length > 0) // without one, the page shows the next step instead of the request box
  const maxImages = $derived(live.config.max_images_per_job)

  let wfs = $state({}) // full workflows by id (slots + defaults)
  $effect(() => {
    if (live.offline) return // asked again once the app answers
    for (const id of new Set(drafts.map((j) => j.workflow_id).filter(Boolean))) {
      if (!wfs[id]) getWorkflow(id).then((w) => (wfs[id] = w)).catch(toastLoadError)
    }
  })

  // ----- add job panel -----
  let adding = $state(false)
  let pick = $state(null)
  let count = $state(1)
  let images = $state([])
  let busy = $state(false)
  const notReady = $derived(live.workflows.length - runnable.length)
  const pickedWf = $derived(runnable.find((w) => w.id === pick))
  const pickedFull = $derived(pick ? wfs[pick] : null)
  $effect(() => {
    if (!live.offline && pick && !wfs[pick]) getWorkflow(pick).then((w) => (wfs[pick] = w)).catch(toastLoadError)
  })
  const neededImages = $derived(pickedFull?.slots?.input_images ?? [])
  const canCreate = $derived(!!pickedWf && !busy && (!pickedWf.kind || pickedWf.kind !== 'edit' || (neededImages.length > 0 && !!images[0])))

  function openPanel() {
    adding = true
    if (!pick || !runnable.some((w) => w.id === pick)) pick = runnable[0]?.id ?? null
  }
  /** Esc inside the panel closes it and returns to the Add job button. */
  async function panelKey(e) {
    if (e.key === 'Escape') {
      adding = false
      await tick() // the header's button is gone while there are no jobs; the empty state has one too
      ;(document.getElementById('add-job') ?? document.querySelector('.empty .btn'))?.focus()
    } else if (e.key === 'Enter' && e.target.matches('.stepper input')) create()
  }
  const auto = (value, reason = 'workflow default') => ({ value, source: 'auto', reason })

  /** Starting fields of a new job: the workflow's own defaults, all "auto". */
  function defaultFields(wf, n, input) {
    const d = wf.slots.defaults ?? {}
    const f = {}
    for (const k of ['steps', 'cfg', 'sampler', 'scheduler', 'width', 'height', 'negative']) if (d[k] != null) f[k] = auto(d[k])
    if (wf.slots.hires) {
      f.hires = auto(live.config.hires_default)
      if (d.hires?.steps != null) f.hires_steps = auto(d.hires.steps)
      if (d.hires?.denoise != null) f.hires_denoise = auto(d.hires.denoise)
    }
    f.seed_strategy = auto('random', 'new seed per image')
    f.seed = auto(d.seed ?? Math.floor(Math.random() * 1e12))
    f.loras = auto((d.loras ?? []).filter((l) => l.name).map((l) => ({ name: l.name, weight: l.weight ?? 1 })), 'the workflow’s own LoRA')
    // a new job starts from the card's quality tags, never from the sample prompt saved in the workflow
    const prefix = qualityPrefix(wf.id)
    f.prompts = auto(Array(n).fill(prefix ? `${prefix}, ` : ''))
    if (input?.length) f.input_images = { value: input, source: 'locked', reason: 'set by hand' }
    return f
  }

  async function create() {
    if (!canCreate) return
    busy = true
    try {
      const wf = (wfs[pick] = await getWorkflow(pick))
      const job = await api.createJob({ workflow_id: pick, count, fields: defaultFields(wf, count, wf.kind === 'edit' ? images.slice(0, neededImages.length) : null) })
      adding = false
      images = []
      welcome(job, 470) // the panel folds first: the card moves up while it does
    } catch (e) {
      toastError(e)
    } finally {
      busy = false
    }
  }

  async function duplicate(job) {
    try {
      welcome(await api.createJob({ workflow_id: job.workflow_id, count: job.count, fields: job.fields, description: job.description }))
    } catch (e) {
      toastError(e)
    }
  }

  // ----- bringing a card into view: new cards go to the end of the list, often below the window -----
  let fresh = $state(null) // { id, delay }: the card just made, whose entrance waits until the page has moved to it
  const delayOf = (id, i) => (fresh?.id === id ? fresh.delay : 80 + i * 110)
  /** Show a job that was just made. `wait`: time for what is above it to settle. */
  async function welcome(job, wait = 0) {
    fresh = { id: job.id, delay: wait + 120 }
    upsertJob(job)
    if (wait) await new Promise((r) => setTimeout(r, wait))
    reveal(job.id)
  }
  /** Scroll to a job's card (or the batch card it is in) and put the focus on its first prompt. `again`: replay its entrance. */
  async function reveal(id, again = false) {
    await tick()
    const batch = live.jobs.find((j) => j.id === id)?.batch_id
    const card = document.querySelector(`[data-job="${id}"]`) ?? document.querySelector(`[data-batch="${batch}"]`)
    if (!card) return
    intoView(card)
    if (again) arriveAgain(card)
    ;(card.querySelector('.p .t') ?? card.querySelector('.bx-toggle, button:not(:disabled)'))?.focus({ preventScroll: true })
  }
  /** Remove cards, with a few seconds to take them back. From the keyboard, the focus goes to Undo (they are gone). */
  async function removeCards(jobs, byKeyboard, batchId = null) {
    const id = removeWithUndo(jobs, batchId)
    if (!byKeyboard) return
    await tick()
    document.querySelector(`[data-toast="${id}"] .act`)?.focus()
  }
  const remove = (job, byKeyboard) => removeCards([job], byKeyboard)
  const removeBatch = (batch, byKeyboard) => removeCards(batch.jobs, byKeyboard, batch.id)
  // confirmed while the planner was at work: no way back
  const abortJob = (job) => removeNow(() => api.removeJob(job.id))
  const abortBatch = (batch) => removeNow(() => api.removeBatch(batch.id, 'plan'))

  // ----- "Use as new job" from the gallery -----
  async function fromRecipe(r) {
    try {
      const wf = await getWorkflow(r.workflow_id)
      const f = defaultFields(wf, 1, r.input_images?.length ? r.input_images : null)
      for (const k of ['steps', 'cfg', 'sampler', 'scheduler', 'width', 'height', 'negative', 'hires_steps', 'hires_denoise']) {
        if (r[k] != null && k in f) f[k] = auto(r[k], 'from the image’s recipe')
      }
      if (wf.slots.hires && r.hires != null) f.hires = auto(!!r.hires, 'from the image’s recipe')
      f.loras = auto(r.loras ?? [], 'from the image’s recipe')
      f.prompts = auto([r.prompt ?? ''], 'from the image’s recipe')
      wfs[r.workflow_id] = wf
      welcome(await api.createJob({ workflow_id: r.workflow_id, count: 1, fields: f }))
      toast('Added to Plan')
    } catch (e) {
      toastError(e)
    }
  }
  onMount(() => {
    if (prefill.recipe) {
      const r = prefill.recipe
      prefill.recipe = null
      fromRecipe(r)
    }
  })

  // ----- run -----
  const canRun = (j) => j.status === 'ready' && !blockingIssues(j).length && unwrittenAt(j) < 0
  const runnableDrafts = $derived(drafts.filter(canRun))
  const total = $derived(runnableDrafts.reduce((n, j) => n + j.count, 0))
  let running = $state(false)
  async function runAll() {
    if (!total || running) return
    running = true
    const n = total
    try {
      for (const j of runnableDrafts) upsertJob(await api.queueJob(j.id))
      toast(`${n} ${n === 1 ? 'image' : 'images'} queued`, { action: { label: 'Open queue', run: () => go('queue') } })
    } catch (e) {
      toastError(e)
      refreshJobs()
    } finally {
      running = false
    }
  }
  /** Run all of a batch: only the jobs the card counted as ready go to the queue (the others still need a prompt or a fix). */
  async function runBatch(batch, ready) {
    const skippedBefore = batch.jobs.length - ready.length
    let queued = 0
    let failed
    for (const j of ready) {
      try {
        upsertJob(await api.queueJob(j.id))
        queued++
      } catch (e) {
        failed = e
      }
    }
    if (failed) toastError(failed)
    await refreshJobs()
    const skipped = skippedBefore + ready.length - queued
    if (queued) toast(`${queued} ${queued === 1 ? 'job' : 'jobs'} queued${skipped ? `, ${skipped} skipped` : ''}`, { action: { label: 'Open queue', run: () => go('queue') } })
  }
  async function runOne(job) {
    try {
      upsertJob(await api.queueJob(job.id))
      toast(`${job.count} ${job.count === 1 ? 'image' : 'images'} queued`, { action: { label: 'Open queue', run: () => go('queue') } })
    } catch (e) {
      toastError(e)
      refreshJobs()
    }
  }

  // ----- planning: the request box, live status, re-plan -----
  const replannable = $derived(drafts.filter((j) => j.status !== 'planning' && j.description))
  // Plans on screen: the one being worked on, the ones waiting in the line, and finished ones until they are dismissed or fade
  let tracked = $state([]) // ids of the plans shown, in the order they were first seen
  const shown = $derived(
    tracked
      .map((id) => live.plans[id])
      // a plan the user removed, or took out of the line before it started, leaves nothing to report
      .filter((p) => p && p.error_kind !== 'removed' && !(p.status === 'cancelled' && !p.started_at))
      .sort((a, b) => a.id - b.id),
  )
  const inLine = (p) => p.status === 'queued' && !!p.queue_position // waiting behind another plan
  const working = $derived(shown.filter((p) => !inLine(p))) // full status: being worked on, or finished
  const waiting = $derived(shown.filter(inLine).sort((a, b) => a.queue_position - b.queue_position))
  const planning = $derived(activePlans().length > 0)
  let box = $state() // the request box, while it is shown
  const sent = {} // plan id -> { request, workflowId, images } of the requests made here, in case one fails
  const restored = new Set() // plans whose request went back into the box

  function track(id) {
    if (!tracked.includes(id)) tracked.push(id)
  }
  function dismiss(id) {
    tracked = tracked.filter((x) => x !== id)
  }
  function show(p) {
    // the event stream can be ahead of the answer to the request (a plan that fails at once): never go back from done or failed
    if (!live.plans[p.id] || isActivePlan(live.plans[p.id])) live.plans[p.id] = p
    track(p.id)
  }
  /** Send a request to be planned. Returns the plan, or null when the app refused it (the reason is said). */
  async function send(was) {
    try {
      const p = await api.plan(was.request, was.workflowId, was.images)
      sent[p.id] = was
      show(p)
      return live.plans[p.id]
    } catch (e) {
      toastError(e)
      return null
    }
  }
  async function startPlan(request, workflowId, images) {
    const p = await send({ request, workflowId, images })
    return !!p && p.status !== 'failed' // failed already: the text stays in the box
  }
  /** The jobs a plan made or planned that are cards here. */
  const cardsOf = (p) => drafts.filter((j) => p.job_ids?.includes(j.id))
  /** What "Retry" does after a failed plan, or null when it can't be repeated from here. Cards the plan left unplanned are
   *  planned again; a request that made no cards is sent again. */
  function retryOf(p) {
    const unplanned = cardsOf(p).filter((j) => j.status === 'draft')
    const was = sent[p.id]
    if (unplanned.length && p.kind !== 'tweak') {
      return async () => {
        if (!(await replan(unplanned))) return
        if (was) box?.clear(was.request) // the cards carry the request now: the same words must not be planned twice
        dismiss(p.id)
      }
    }
    if (p.kind !== 'plan' || !was) return null
    return async () => {
      box?.clear(was.request) // it goes back there if the plan fails again
      if (await send(was)) dismiss(p.id)
      else box?.restore(was.request, was.images)
    }
  }
  /** Re-plan one job, or every job that can be (locked fields stay either way). */
  async function replan(jobs) {
    try {
      const p = jobs.length === 1 ? await api.replanJob(jobs[0].id) : await api.replan(jobs.map((j) => j.id))
      for (const j of jobs) upsertJob({ ...j, status: 'planning' })
      show(p)
      return true
    } catch (e) {
      toastError(e)
      refreshJobs()
      return false
    }
  }
  // plans that are working or waiting (also ones started in another window or before a reload) are shown
  $effect(() => {
    for (const p of activePlans()) track(p.id)
  })
  // a request that failed goes back into the box, so fixing the cause and pressing Plan again is one step
  $effect(() => {
    for (const p of shown) {
      const was = sent[p.id]
      if (p.status === 'failed' && p.kind === 'plan' && was && !restored.has(p.id)) {
        restored.add(p.id)
        box?.restore(was.request, was.images)
      }
    }
  })
  // events normally keep the status current; this catches a missed one for every plan in the line with one request
  $effect(() => {
    if (!planning) return
    const t = setInterval(refreshPlans, 2000)
    return () => clearInterval(t)
  })
  // a finished plan's summary fades after a while, but not while the pointer or the focus is on it; a failed or stopped one
  // stays until dismissed
  const fades = new Map() // plan id -> timer
  const fadeSoon = (id) => fades.set(id, setTimeout(() => { fades.delete(id); dismiss(id) }, 15000))
  const hold = (id) => clearTimeout(fades.get(id))
  function release(p, node) {
    if (p.status !== 'done' || node.matches(':hover') || node.contains(document.activeElement)) return
    hold(p.id)
    fadeSoon(p.id)
  }
  $effect(() => {
    for (const p of shown) {
      if (p.status === 'done' && !fades.has(p.id)) fadeSoon(p.id)
    }
  })
  onMount(() => () => fades.forEach(clearTimeout))

  async function stopSide(job) {
    try { upsertJob(await api.cancelJob(job.id)) } catch (e) { toastError(e) }
  }
  async function stopSideBatch(batch) {
    try { await api.cancelBatch(batch.id); await refreshJobs() } catch (e) { toastError(e) }
  }
  const removeSide = (job) => removeNow(() => api.removeJob(job.id))
  const removeSideBatch = (batch) => removeNow(() => api.removeBatch(batch.id, 'queue'))
  /** Stop a plan that is being worked on (it ends after its current step), or take one out of the line (it never runs). */
  async function stopPlan(p) {
    try { live.plans[p.id] = await api.cancelPlan(p.id) } catch (e) { toastError(e) }
  }
  /** Stop a plan at once and remove its jobs. */
  const removePlan = (p) => removeNow(async () => (live.plans[p.id] = await api.removePlan(p.id)))
  /** The plan still planning a batch's jobs: the one that last planned them (a re-plan has a newer id than the batch's own), or null. */
  function planOf(batch) {
    const ids = [...batch.jobs.filter((j) => j.status === 'planning').map((j) => j.plan_id), batch.id]
    return ids.find((id) => isActivePlan(live.plans[id])) ?? null
  }
</script>

<main class="page with-side">
  <div class="head"><h1>Plan</h1><LlmSwitcher /><span class="spacer"></span><ComfyStatus /></div>
  <RunSummary />

  <div class="col">
    <LlmNotice />
    {#if plannable || !live.ready}
      <RequestBox bind:this={box} {planning} primary={total === 0} onplan={startPlan} />
    {:else if !live.offline}
      <PlanStart primary={total === 0} compact={drafts.length > 0} onadd={runnable.length && !drafts.length && !adding ? openPanel : null} />
    {/if}
    <div class="plans">
      {#each working as p (p.id)}
        {@const made = cardsOf(p)}
        <div out:leave role="presentation" onpointerenter={() => hold(p.id)} onfocusin={() => hold(p.id)}
          onpointerleave={(e) => release(p, e.currentTarget)} onfocusout={(e) => { const node = e.currentTarget; setTimeout(() => node.isConnected && release(p, node)) }}>
          <PlanStatus plan={p} onclose={() => dismiss(p.id)} oncancel={() => stopPlan(p)} onremove={() => removePlan(p)} jobs={made.length}
            onshow={() => reveal(made[0].id, true)} onretry={p.status === 'failed' ? retryOf(p) : null} />
        </div>
      {/each}
      {#each waiting as p (p.id)}
        <div out:leave><QueuedPlan plan={p} oncancel={() => stopPlan(p)} /></div>
      {/each}
    </div>

    <!-- one block, so that an absent heading or a folded panel leaves no gap of its own behind -->
    <div class="jobs">
    {#if drafts.length || adding}
      <div class="section-head sticks">
        <h2>Jobs</h2>
        <InfoTip title="Jobs" text="A job is a workflow plus how many images you want and a prompt for each. Plan makes them from your request, or you can add one by hand; Run sends them to the queue. Grey chips were chosen by the LLM or are the workflow’s defaults. Mint chips with a lock are yours: change a chip and it locks, and a re-plan leaves it alone. Click the lock to hand it back." />
        <span class="spacer"></span>
        {#if replannable.length}
          <button class="btn" onclick={() => replan(replannable)} title="Plan every job again. Everything you locked stays as it is."><Icon name="retry" />Re-plan all</button>
        {/if}
        <button class="btn" id="add-job" onclick={() => (adding ? (adding = false) : openPanel())} aria-expanded={adding}><Icon name={adding ? 'x' : 'plus'} />{adding ? 'Close' : 'Add job by hand'}</button>
        {#if total > 0}
          <button class="btn primary" onclick={runAll} disabled={running}><Icon name="play" />Run all ({total} {total === 1 ? 'image' : 'images'})</button>
        {/if}
      </div>
    {/if}

    <div class="reveal" class:open={adding} onkeydown={panelKey} role="presentation">
      <div>
        <div class="composer">
          {#if runnable.length}
            <div class="stack" style="gap:10px">
              <div class="pick-head"><h3>Workflow</h3>{#if pickedWf}<span class="picked" title={pickedWf.title}>{displayName(pickedWf.title).label}</span>{/if}</div>
              <WorkflowPicker workflows={runnable} value={pick} onchange={(id) => { if (id !== pick) { pick = id; images = [] } }} />
              {#if notReady}<p class="hint">{notReady} {notReady === 1 ? 'workflow isn’t' : 'workflows aren’t'} ready to run. <a href="#/library">See why in Library</a></p>{/if}
            </div>
            {#if pickedWf?.kind === 'edit'}
              <div class="pick-head"><h3>Input images</h3><InfoTip text="This workflow edits pictures instead of starting from nothing. Drop the image or images it should work from." label="About input images" /></div>
              <div class="drops" style="margin-top:0">
                {#each neededImages as slot, i}
                  <DropZone label={slot.label || `Input image ${i + 1}`} name={images[i] || null} onchange={(n) => (images[i] = n)} />
                {/each}
              </div>
            {/if}
            <div class="bar">
              <div class="stepper" role="group" aria-label="Number of images">
                <button aria-label="Fewer images" disabled={count <= 1} onclick={() => (count = Math.max(1, count - 1))}><Icon name="minus" /></button>
                <input type="number" min="1" max={maxImages} aria-label="Images" bind:value={count} onchange={() => (count = Math.min(Math.max(Math.round(Number(count) || 1), 1), maxImages))} />
                <button aria-label="More images" disabled={count >= maxImages} onclick={() => (count = Math.min(maxImages, count + 1))}><Icon name="plus" /></button>
              </div>
              <span class="muted">{count === 1 ? 'image' : 'images'}</span>
              <span class="spacer"></span>
              <button class="btn" onclick={create} disabled={!canCreate}>{busy ? 'Creating' : 'Create job'}</button>
            </div>
          {:else}
            <p class="muted">No workflow is ready to run yet. Import one in the Library first.</p>
            <div class="bar"><a class="btn" href="#/library">Open Library</a></div>
          {/if}
        </div>
      </div>
    </div>

    <div class="list">
    {#if !live.ready}
      <div class="skeleton" aria-hidden="true"></div>
    {:else if drafts.length}
      <div class="col" style="gap:20px">
        {#each cards as card, i (card.key)}
          {#if card.batch}
            {@const planId = planOf(card)}
            <div class="card-slot" out:leave>
              <BatchCard batch={card} {wfs} oncancelplan={planId != null ? () => stopPlan(live.plans[planId]) : null} onrunall={runBatch} onreplanmany={replan} onremoveall={removeBatch} onabortall={abortBatch}
                onupdate={upsertJob} onrefresh={refreshJobs} onremove={remove} onabort={abortJob} onduplicate={duplicate} onrun={runOne} onreplan={(j) => replan([j])} />
            </div>
          {:else}
            {@const job = card.job}
            <div class="card-slot" out:leave>
              {#if wfs[job.workflow_id]}
                <JobCard {job} wf={wfs[job.workflow_id]} delay={delayOf(job.id, i)} onupdate={upsertJob} onrefresh={refreshJobs} onremove={remove} onabort={abortJob} onduplicate={duplicate} onrun={runOne} onreplan={(j) => replan([j])} />
              {:else if !job.workflow_id}
                <JobCard {job} wf={null} delay={delayOf(job.id, i)} onupdate={upsertJob} onrefresh={refreshJobs} onremove={remove} onabort={abortJob} onduplicate={duplicate} onrun={runOne} onreplan={(j) => replan([j])} />
              {:else}
                <div class="skeleton"></div>
              {/if}
            </div>
          {/if}
        {/each}
      </div>
    {:else if !adding && !live.offline && plannable}
      <div class="empty fade-in">
        <div class="glyph"><Icon name="plan" /></div>
        <h3>No jobs yet</h3>
        <p>Describe what you want in the box above and press Plan. The jobs appear here for you to check and run.</p>
        <button class="btn" onclick={openPanel}><Icon name="plus" />Add job by hand</button>
      </div>
    {/if}
    </div>
    </div>
  </div>

  <aside class="side" aria-label="Queue">
    {#if sideJobs.length || !live.offline}<h2>Queue</h2>{/if}
    {#if sideJobs.length}
      <div class="group">
        {#each sideJobs as entry (entry.key)}
          {#if entry.batch}
            <BatchRow batch={entry} oncancel={stopSideBatch} onremove={removeSideBatch} onremovejob={removeSide} />
          {:else}
            <QueueRow job={entry.job} oncancel={stopSide} onremove={removeSide} />
          {/if}
        {/each}
      </div>
      <a class="side-link" href="#/queue">Open queue</a>
    {:else if !live.offline}
      <p class="muted sm">Nothing running. Jobs you run show up here.</p>
    {/if}
  </aside>
</main>

<style>
  .col > :global(.notice) { margin: -12px 0 -8px; } /* the privacy line belongs to the head above the request box */
  .plans { display: grid; gap: 8px; }
  .plans:not(:has(> *)) { display: none; }
  .jobs > .reveal > div > :global(.composer) { margin: 28px 0 2px; }
  .jobs > .section-head ~ .list { margin-top: 28px; }
  /* nothing at all in it (the next step stands in for the request box): no gap for it either */
  .jobs:not(:has(.section-head, .list > *, .reveal.open)) { display: none; }
</style>
