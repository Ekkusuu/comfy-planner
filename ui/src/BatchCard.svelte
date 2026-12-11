<script>
  // A batch on the Plan page: the jobs one request made, as one card. Compact rows; opening a row shows the normal job card,
  // so every job can still be edited, locked and re-planned on its own. A long closed list scrolls inside the card; with a
  // row open it takes its full height, so there is only the page to scroll.
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import JobCard from './JobCard.svelte'
  import { live, workflowTitle, workflowLabel, blockingIssues, unwrittenAt, clip } from './store.svelte.js'
  import { displayName } from './names.js'
  import { takeFocus } from './motion.js'

  // onremoveall(batch, byKeyboard) removes the cards with a way back; onabortall(batch) removes them while planning, at once
  let { batch, wfs, oncancelplan, onrunall, onreplanmany, onremoveall, onabortall, ...cardHandlers } = $props()

  const jobs = $derived(batch.jobs)
  const total = $derived(jobs.length)
  const planned = $derived(jobs.filter((j) => j.status !== 'planning').length)
  const failed = $derived(jobs.filter((j) => j.status === 'draft'))
  const images = $derived(jobs.reduce((n, j) => n + j.count, 0))
  const complete = (j) => unwrittenAt(j) < 0
  const ready = $derived(jobs.filter((j) => j.status === 'ready' && !blockingIssues(j).length && complete(j)))
  const readyImages = $derived(ready.reduce((n, j) => n + j.count, 0))
  const working = $derived(planned < total)
  const pct = $derived(Math.round((planned / Math.max(total, 1)) * 100))

  let open = $state(false)
  let opened = $state({}) // job id -> its card is shown
  const inProgress = $derived(working || !!oncancelplan)
  let confirming = $state(false)
  let removeBtn = $state()
  function pressRemove(e) {
    if (inProgress) confirming = true
    else onremoveall(batch, e.detail === 0)
  }
  async function keepJobs() {
    confirming = false
    await tick()
    removeBtn?.focus()
  }
  $effect(() => {
    if (!inProgress) confirming = false // planning ended while the question was open
  })
  const esc = (e) => e.key === 'Escape' && (e.preventDefault(), keepJobs())
  const anyOpen = $derived(jobs.some((j) => opened[j.id]))
  const mixed = $derived(jobs.some((j) => j.workflow_id !== jobs[0].workflow_id)) // else the line above the rows names it
  /** Open or close a row, keeping it where it was in the window: the list grows to its full height or goes back to its box. */
  async function toggleRow(row, id) {
    const top = row.getBoundingClientRect().top
    opened[id] = !opened[id]
    await tick()
    if (anyOpen) scrollBy(0, row.getBoundingClientRect().top - top)
    else row.scrollIntoView({ block: 'nearest' })
  }

  const stateOf = (j) => {
    if (j.status === 'planning') return ['Planning', 'wait']
    if (j.status === 'draft') return j.error ? ['Not planned', 'err'] : ['Needs attention', 'warn']
    if (blockingIssues(j).length || !complete(j)) return ['Needs attention', 'warn']
    return ['Ready', 'ok']
  }
  const loraText = (j) => (j.fields?.loras?.value ?? []).map((l) => displayName(l.name).name).join(', ')
</script>

<section class="job arrive bx-card" class:busy={working} data-batch={batch.id}>
  <div class="jh">
    <div class="bx-name">
      <button class="bx-toggle" aria-expanded={open} onclick={() => (open = !open)} title={batch.request}>
        <span class="turn" class:open><Icon name="chevright" /></span>
        <h3>{batch.request ? `“${clip(batch.request, 110)}”` : 'Batch'}</h3>
      </button>
    </div>
    <div class="ja">
    {#if working && oncancelplan}
      <button class="btn sm" onclick={oncancelplan} title="Stop planning. What is planned stays, the rest becomes drafts you can plan later."><Icon name="stop" />Stop planning</button>
    {/if}
    {#if !working && failed.length}
      <button class="btn sm" onclick={() => onreplanmany(failed)} title="Plan the jobs that failed or were not reached again. Everything you locked stays as it is."><Icon name="retry" />Re-plan failed ({failed.length})</button>
    {/if}
    <button class="btn sm" onclick={() => onrunall(batch, ready)} disabled={!ready.length || working}><Icon name="play" />Run all{ready.length ? ` (${readyImages} ${readyImages === 1 ? 'image' : 'images'})` : ''}</button>
    {#if confirming && inProgress}
      <span class="bx-ask">Stop planning and remove {total === 1 ? 'this job' : `these ${total} jobs`}?</span>
      <button class="btn sm" use:takeFocus onclick={keepJobs} onkeydown={esc}>Keep planning</button>
      <button class="btn sm danger armed" onclick={() => { confirming = false; onabortall(batch) }} onkeydown={esc}><Icon name="x" />Remove</button>
    {:else}
      <button class="btn sm danger" bind:this={removeBtn} onclick={pressRemove} title="Remove these jobs from Plan"><Icon name="x" />Remove</button>
    {/if}
    </div>
  </div>

  <p class="bx-count">
    <b>{planned} of {total}</b> planned · {images} {images === 1 ? 'image' : 'images'} · {workflowLabel(jobs[0]?.workflow_id)}
    {#if failed.length && !working}<span class="bx-flag">· {failed.length} need{failed.length === 1 ? 's' : ''} attention</span>{/if}
  </p>
  {#if working}<div class="prog" role="progressbar" aria-label="Planning progress" aria-valuenow={pct} aria-valuemin="0" aria-valuemax="100" style="margin:0 0 10px"><i style="width:{pct}%"></i></div>{/if}

  {#if open}
    <ul class="bx-rows" class:capped={!anyOpen} class:mixed>
      {#each jobs as job, i (job.id)}
        {@const [label, tone] = stateOf(job)}
        <li class="bx-item" class:bx-on={opened[job.id]}>
          <button class="bx-row" aria-expanded={!!opened[job.id]} onclick={(e) => toggleRow(e.currentTarget, job.id)}>
            <span class="bx-no">{i + 1}</span>
            <span class="bx-text" title={job.description}>{job.description || 'Untitled job'}{#if job.count > 1}<span class="bx-n2"> · {job.count} images</span>{/if}</span>
            <span class="bx-loras" title={loraText(job)}>{loraText(job) || '—'}</span>
            {#if mixed}<span class="bx-wf" title={workflowTitle(job.workflow_id)}>{workflowLabel(job.workflow_id)}</span>{/if}
            <span class="state bx-state" class:warn={tone === 'warn'} class:err={tone === 'err'}><span class="dot" class:wait={tone === 'wait'} class:off={tone === 'warn'} class:bad={tone === 'err'}></span>{label}</span>
          </button>
          {#if opened[job.id]}
            <div class="bx-open-card">
              {#if wfs[job.workflow_id] || !job.workflow_id}
                <JobCard {job} wf={wfs[job.workflow_id] ?? null} delay={0} batchRequest={batch.request} {...cardHandlers} />
              {:else}
                <div class="skeleton"></div>
              {/if}
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .bx-name { flex: 1 1 240px; display: flex; align-items: center; gap: 8px; min-width: 0; min-height: 32px; }
  .bx-toggle { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 0 1 auto; padding-block: 2px; margin-block: -2px; text-align: left; }
  .bx-toggle h3 { display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .bx-toggle .turn { color: var(--muted); }
  .bx-count { color: var(--muted); font-size: var(--fs-sm); margin: 4px 0 10px; }
  .bx-count b { color: var(--text-soft); font-weight: 500; }
  .bx-flag { color: var(--amber); }
  .bx-ask { color: var(--text-soft); font-size: var(--fs-md); }
  .bx-rows { list-style: none; margin: 0 0 10px; padding: 0; border-top: 1px solid var(--line); }
  .bx-rows.capped { max-height: 640px; overflow: auto; }
  .bx-item { border-bottom: 1px solid var(--line); }
  .bx-item:last-child { border-bottom: 0; }
  .bx-row { width: 100%; display: grid; grid-template-columns: 28px minmax(0, 1.8fr) minmax(0, 1fr) 104px; gap: 12px; align-items: center; padding: 8px 4px; text-align: left; font-size: var(--fs-md); border-radius: var(--r-md); transition: background 0.2s var(--ease); }
  .mixed .bx-row { grid-template-columns: 28px minmax(0, 1.8fr) minmax(0, 1fr) minmax(0, 1fr) 104px; }
  .bx-row:hover { background: var(--raised); }
  .bx-no { color: var(--faint); font-family: var(--mono); font-size: var(--fs-xs); }
  .bx-text { color: var(--text-soft); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bx-n2 { color: var(--muted); }
  .bx-loras, .bx-wf { color: var(--muted); font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bx-state { justify-content: flex-end; }
  .bx-on .bx-row { background: var(--raised); }
  .bx-open-card { padding: 10px 0 14px 28px; }
  @media (max-width: 900px) { .bx-row, .mixed .bx-row { grid-template-columns: 24px minmax(0, 1fr) 96px; } .bx-loras, .bx-wf { display: none; } }
</style>
