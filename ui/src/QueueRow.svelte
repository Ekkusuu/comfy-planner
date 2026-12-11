<script>
  // One job in the queue: thumbnail, title, state line, progress, actions. Used on Plan (side) and Queue (full).
  // Remove (onremove) is there in every state; Stop (oncancel) only on a running job, which it keeps for Retry. Both ask first while
  // the job runs, since they throw away work.
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import CancelQuestion from './CancelQuestion.svelte'
  import ErrorDetails from './ErrorDetails.svelte'
  import LivePreview from './LivePreview.svelte'
  import RunStatus from './RunStatus.svelte'
  import { api } from './api.js'
  import { live, jobTitle, workflowTitle, workflowLabel } from './store.svelte.js'

  let { job, full = false, stage = false, oncancel, onretry, onremove, onmove, onopen, first = false, last = false, grip = false, class: cls = '', ...rest } = $props()

  const counts = $derived(job.image_counts ?? {})
  const done = $derived(counts.done ?? 0)
  const p = $derived(live.progress[job.id])
  const cover = $derived(job.cover_image_id ?? null) // its first finished image

  let asking = $state(null) // 'stop' | 'remove': the question that is open
  let stopBtn = $state()
  let removeBtn = $state()
  const running = $derived(job.status === 'running')
  function pressRemove() {
    if (running) asking = 'remove'
    else onremove(job)
  }
  async function keepRunning() {
    const asked = asking
    asking = null
    await tick()
    ;(asked === 'stop' ? stopBtn : removeBtn)?.focus()
  }
  $effect(() => {
    if (!running) asking = null // it finished while the question was open
  })

  // Live look at the image being generated: the newest step preview, swapped in only once it has loaded (no flicker).
  let frame = $state(null) // { job, url } of the newest preview that has loaded
  $effect(() => {
    const number = live.preview[job.id]
    if (!number) return
    const id = job.id
    const url = api.previewUrl(id, number)
    const img = new Image()
    let stale = false
    img.onload = () => { if (!stale) frame = { job: id, url } }
    img.src = url
    return () => { stale = true }
  })
  // Only while this job runs; after its last image, until the finished thumbnail is there. Never after a fail or cancel.
  const showFrame = $derived(!!frame && frame.job === job.id && (job.status === 'running' ? !!live.preview[job.id] : job.status === 'done' && !cover))
  const pct = $derived(Math.min(100, Math.round(((done + (p?.frac ?? 0)) / Math.max(job.count, 1)) * 100)))
  const secs = $derived(job.started_at && job.finished_at ? Math.max(1, Math.round((new Date(job.finished_at) - new Date(job.started_at)) / 1000)) : null)
  const dur = (s) => (s < 90 ? `${s} s` : `${Math.round(s / 60)} min`)
  const plural = (n) => `${n} ${n === 1 ? 'image' : 'images'}`

  const failed = $derived(job.status === 'failed')
  // a finished job made all of its images: any it doesn't have any more were deleted
  const kept = $derived(!done ? 'Images deleted' : done < job.count ? `${done} of ${job.count} images kept` : plural(job.count))
  const line = $derived.by(() => {
    switch (job.status) {
      case 'running': return p ? `Image ${Math.min(p.idx, job.count)} of ${job.count}` : 'Starting'
      case 'queued': return `Waiting · ${plural(job.count)}`
      case 'done': return `${kept}${secs ? ` · ${dur(secs)}` : ''}`
      case 'failed': return done ? `Failed · ${done} of ${job.count} done` : 'Failed'
      case 'cancelled': return done ? `Cancelled · ${done} of ${job.count} done` : 'Cancelled'
      default: return job.status
    }
  })
</script>

<div class="q {cls}" class:sel={!!onopen && !!cover && !stage} class:running={job.status === 'running'} class:failed class:stage {...rest}>
  {#if stage}
    <LivePreview jobId={job.id} scope={`job-${job.id}`} />
  {:else if showFrame}
    <img class="thumb" src={frame.url} alt="" decoding="async" />
  {:else if cover}
    <img class="thumb" src={api.thumbUrl(cover, 128)} alt="" loading="lazy" decoding="async" />
  {:else}
    <span class="thumb ph"><Icon name="image" /></span>
  {/if}
  <div class="q-main">
    {#if onopen && cover && !stage}
      <button class="t cover" title={jobTitle(job)} onclick={() => onopen(job)}>{jobTitle(job)}</button>
    {:else}
      <div class="t" title={jobTitle(job)}>{jobTitle(job)}</div>
    {/if}
    {#if stage}
      <div class="s" title={workflowTitle(job.workflow_id)}>{workflowLabel(job.workflow_id)}</div>
      <RunStatus jobs={[job]} {onopen} />
    {:else}
      <div class="s" class:err={failed} title={full ? `${line} · ${workflowTitle(job.workflow_id)}` : line}>{line}{#if full}{' · ' + workflowLabel(job.workflow_id)}{/if}</div>
      {#if failed && job.error}<ErrorDetails error={job.error} />{/if}
      {#if job.status === 'running'}
        <div class="prog" class:indet={!p} role="progressbar" aria-label="Job progress" aria-valuenow={pct} aria-valuemin="0" aria-valuemax="100"><i style="width:{pct}%"></i></div>
      {/if}
    {/if}
  </div>
  <div class="acts">
    {#if full && job.status === 'queued'}
      {#if grip}<span class="icon-btn sm grip" aria-hidden="true" title="Drag to reorder"><Icon name="grip" /></span>{/if}
      <button class="icon-btn sm" aria-label="Move up" disabled={first} onclick={(e) => { e.stopPropagation(); onmove(-1) }}><Icon name="up" /></button>
      <button class="icon-btn sm" aria-label="Move down" disabled={last} onclick={(e) => { e.stopPropagation(); onmove(1) }}><span style="display:grid;transform:rotate(180deg)"><Icon name="up" /></span></button>
    {/if}
    {#if (job.status === 'failed' || job.status === 'cancelled') && onretry}
      <button class="icon-btn sm" aria-label="Retry job" title="Retry" onclick={(e) => { e.stopPropagation(); onretry(job) }}><Icon name="retry" /></button>
    {/if}
    {#if running && oncancel}
      <button class="icon-btn sm danger" bind:this={stopBtn} aria-label="Stop job" title="Stop job" aria-expanded={asking === 'stop'} onclick={(e) => { e.stopPropagation(); asking = 'stop' }}><Icon name="stop" /></button>
    {/if}
    {#if onremove}
      <button class="icon-btn sm danger" bind:this={removeBtn} aria-label="Remove job" title="Remove" aria-expanded={running ? asking === 'remove' : undefined} onclick={(e) => { e.stopPropagation(); pressRemove() }}><Icon name="x" /></button>
    {/if}
  </div>
  {#if asking === 'stop' && running}
    <CancelQuestion question={done ? 'Stop the rest of this job?' : 'Stop this job?'} keep="Keep running" yes="Stop job"
      onkeep={keepRunning} onyes={() => { asking = null; oncancel(job) }} />
  {:else if asking === 'remove' && running}
    <CancelQuestion question="Stop and remove this job? Finished images stay in the Gallery." keep="Keep running" yes="Remove" icon="x"
      onkeep={keepRunning} onyes={() => { asking = null; onremove(job) }} />
  {/if}
</div>
