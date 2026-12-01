<script>
  // What the running row on the Queue page says beside its picture: a labelled bar for the image being made and one for the
  // whole job or batch, the time spent and an estimate of the time left, the prompt in the making, and the finished images.
  // Everything comes from the job list, the progress events and the running job itself (loaded again as its images change).
  import { api } from './api.js'
  import { live, comfyUp, toastLoadError, imageTotals } from './store.svelte.js'
  import { clamped } from './motion.js'

  // jobs: the row's jobs (one, or a batch's). onopen(job): show that job's finished images.
  let { jobs, onopen } = $props()

  const running = $derived(jobs.find((j) => j.status === 'running') ?? null)
  const p = $derived(running ? live.progress[running.id] : null)
  const totals = $derived(imageTotals(jobs))
  const frac = $derived(p?.frac ?? 0)
  const pct = (x) => Math.min(100, Math.round(x * 100))
  const whole = $derived(pct((totals.done + frac) / Math.max(totals.total, 1)))
  const batch = $derived(jobs.length > 1)

  // ----- the running job in full: its images say what is being made, how long each took, and which are finished -----
  let detail = $state(null)
  const changes = $derived(running ? [running.id, ...['done', 'running', 'failed'].map((s) => running.image_counts?.[s] ?? 0)].join(':') : '')
  $effect(() => {
    if (!changes || live.offline) return
    const id = Number(changes.split(':')[0])
    let stale = false
    api.job(id).then((job) => { if (!stale) detail = job }).catch(toastLoadError)
    return () => { stale = true }
  })
  const images = $derived(detail && detail.id === running?.id ? detail.images : [])
  const current = $derived(images.find((i) => i.status === 'running') ?? null)
  const prompt = $derived((current ?? images.find((i) => i.status === 'pending'))?.recipe?.prompt ?? '')
  let all = $state(false) // the whole prompt
  let cut = $state(false) // three lines don't hold it

  // why nothing moves, when nothing does
  const waiting = $derived(
    live.health && !comfyUp() ? 'Waiting for ComfyUI' : live.health?.queue?.held && !current ? 'Paused for planning' : '',
  )
  const step = $derived(waiting || (!p ? 'Starting' : p.max > 1 ? `Step ${p.value} of ${p.max}` : 'Working'))

  // ----- time -----
  let now = $state(Date.now())
  $effect(() => {
    const timer = setInterval(() => (now = Date.now()), 1000)
    return () => clearInterval(timer)
  })
  const seconds = (from, to) => (from ? Math.max(0, ((to ? Date.parse(to) : now) - Date.parse(from)) / 1000) : 0)
  // time spent on this row's jobs: finished ones from start to end, plus the running one so far (waits between them left out)
  const elapsed = $derived(jobs.reduce((s, j) => s + (j.status === 'running' || j.finished_at ? seconds(j.started_at, j.finished_at) : 0), 0))
  const clock = (s) => {
    const t = Math.floor(s)
    const mm = Math.floor(t / 60) % 60
    const ss = String(t % 60).padStart(2, '0')
    return t >= 3600 ? `${Math.floor(t / 3600)}:${String(mm).padStart(2, '0')}:${ss}` : `${mm}:${ss}`
  }
  // images still to be made: the running job's, and (unless the queue is paused) those of the jobs waiting behind it
  const toMake = $derived(
    jobs
      .filter((j) => j.status === 'running' || (j.status === 'queued' && !live.health?.queue?.paused))
      .reduce((n, j) => n + Math.max(0, j.count - (j.image_counts?.done ?? 0) - (j.image_counts?.failed ?? 0)), 0),
  )
  // how long an image takes: the middle one of those finished here (the first one also loads the model, which would skew a mean)
  const usual = $derived.by(() => {
    const took = images.filter((i) => i.status === 'done' && i.started_at && i.finished_at).map((i) => seconds(i.started_at, i.finished_at))
    for (const j of jobs) {
      const n = j.image_counts?.done ?? 0
      if (j.status === 'done' && n && j.started_at && j.finished_at) took.push(seconds(j.started_at, j.finished_at) / n)
    }
    took.sort((a, b) => a - b)
    return took.length ? (took[Math.floor((took.length - 1) / 2)] + took[Math.ceil((took.length - 1) / 2)]) / 2 : 0
  })
  const left = $derived.by(() => {
    if (waiting || !toMake) return ''
    if (!usual) return totals.total > 1 ? 'Time left shows after the first image' : ''
    const s = current ? usual * (toMake - 1) + Math.max(usual - seconds(current.started_at), 0) : usual * toMake
    if (s < 50) return 'Under a minute left'
    const min = Math.round(s / 60)
    return min < 90 ? `About ${min} min left` : `About ${Math.round(min / 6) / 10} h left`
  })

  // ----- finished images, oldest first: the covers of the batch's other jobs and every one of the running job's -----
  const SHOWN = 8
  const finished = $derived(
    jobs.flatMap((j) => {
      if (j.id === running?.id) return images.filter((i) => i.status === 'done').map((i) => ({ id: i.id, job: j }))
      return j.cover_image_id ? [{ id: j.cover_image_id, job: j }] : []
    }),
  )
  const more = $derived(Math.max(0, finished.length - SHOWN))
</script>

{#snippet bar(label, value, share, unknown)}
  <span class="label">{label}</span>
  <div class="prog" class:indet={unknown} role="progressbar" aria-label={label} aria-valuenow={share} aria-valuemin="0" aria-valuemax="100" aria-valuetext={value}><i style="width:{share}%"></i></div>
  <span class="value">{value}</span>
{/snippet}

<div class="run">
  <div class="bars">
    {@render bar('This image', step, pct(frac), !p && !waiting)}
    {#if totals.total > 1}
      {@render bar(batch ? 'Whole batch' : 'Whole job', `${totals.done} of ${totals.total} images`, whole, false)}
    {/if}
  </div>
  {#if elapsed || left}
    <p class="time">{#if elapsed}<span>Elapsed <span class="mono">{clock(elapsed)}</span></span>{/if}{#if left}<span>{left}</span>{/if}</p>
  {/if}
  {#if prompt}
    <div class="making">
      <p class="prompt" class:all use:clamped={{ text: prompt, report: (v) => (cut = v) }}>{prompt}</p>
      {#if cut || all}<button class="show" aria-expanded={all} onclick={() => (all = !all)}>{all ? 'Show less' : 'Show the whole prompt'}</button>{/if}
    </div>
  {/if}
  {#if finished.length}
    <ul class="made" aria-label="Finished images">
      {#if more}<li class="rest mono">+{more}</li>{/if}
      {#each finished.slice(-SHOWN) as f (f.id)}
        <li>
          <button onclick={() => onopen?.(f.job)} aria-label="Open the finished images of job {f.job.id}" title="Open in the Gallery">
            <img src={api.thumbUrl(f.id, 128)} alt="" loading="lazy" decoding="async" />
          </button>
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .run { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; margin-top: 14px; max-width: 560px; }
  .bars { display: grid; grid-template-columns: auto minmax(60px, 1fr) auto; gap: 8px 12px; align-items: center; font-size: 12.5px; }
  .bars .prog { margin: 0; }
  .label { color: var(--muted); }
  .value { color: var(--text-soft); text-align: right; min-width: 11ch; }
  .time { display: flex; flex-wrap: wrap; gap: 2px 18px; color: var(--muted); font-size: 12.5px; }
  .time .mono { color: var(--text-soft); }
  .making { display: grid; justify-items: start; gap: 2px; }
  .prompt { color: var(--text-soft); font-size: 13.5px; line-height: 1.55; overflow-wrap: anywhere; user-select: text; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .prompt.all { display: block; }
  .show { margin-left: -6px; padding: 1px 6px; border-radius: var(--r-sm); color: var(--muted); font-size: 12.5px; transition: color 0.2s var(--ease), background 0.2s var(--ease); }
  .show:hover { color: var(--text); background: var(--raised); }
  .made { list-style: none; margin: 0; padding: 2px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .made button { display: block; width: 44px; height: 56px; border-radius: var(--r-md); overflow: hidden; background: var(--raised); box-shadow: 0 0 0 1px var(--line2); transition: box-shadow 0.2s var(--ease); }
  .made button:hover { box-shadow: 0 0 0 1px var(--mint-line); }
  .made img { width: 100%; height: 100%; object-fit: cover; animation: fadein 0.45s var(--ease) backwards; }
  .rest { color: var(--muted); padding-right: 4px; }
</style>
