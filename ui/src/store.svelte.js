// Shared live state: routing, ComfyUI health, jobs + progress from the SSE stream, toasts.
import { api, onReach } from './api.js'
import { displayName } from './names.js'

// ---------- routing (hash) ----------
export const route = $state({ name: 'plan', arg: null, query: {} })

const titles = { plan: 'Plan', queue: 'Queue', gallery: 'Gallery', library: 'Library', how: 'How it works', settings: 'Settings', setup: 'Set up' }
// A view is a page, a Library section, or a folder or job in the Gallery. Leaving one notes how far it was scrolled.
history.scrollRestoration = 'manual' // the browser would put it back before the page has its content: restorePlace does it
const places = new Map() // view -> scrollY when it was left
let view = ''
function parseHash() {
  const [path, qs = ''] = location.hash.replace(/^#\/?/, '').split('?')
  const [name, arg] = path.split('/')
  const next = Object.hasOwn(titles, name) ? name : 'plan'
  const query = Object.fromEntries(new URLSearchParams(qs))
  const to = [next, arg, next === 'gallery' && (query.group || query.job)].filter(Boolean).join('/')
  if (to !== view) {
    if (view) places.set(view, scrollY) // read now, while the old view is still on screen
    view = to
    scrollTo(0, 0) // a view starts at its top, unless it puts its place back
  }
  route.name = next
  document.title = `${titles[next]} · Comfy Planner`
  route.arg = arg || null
  route.query = query
}
parseHash()
addEventListener('hashchange', parseHash)
export const go = (name, query) => {
  const qs = query ? '?' + new URLSearchParams(query) : ''
  location.hash = `#/${name}${qs}`
}
/** Scroll back to where this view was left, once the page is tall enough (its lists may still be arriving). Moving about
 *  yourself in the meantime wins. */
export function restorePlace() {
  const y = places.get(view)
  if (!y) return
  const ways = ['wheel', 'pointerdown', 'keydown']
  const stop = () => {
    watch.disconnect()
    clearTimeout(timer)
    for (const type of ways) removeEventListener(type, stop)
  }
  const back = () => {
    stop()
    scrollTo(0, y)
  }
  const watch = new ResizeObserver(() => document.documentElement.scrollHeight - innerHeight >= y && back())
  const timer = setTimeout(back, 1500) // a page that is shorter than it was goes as far as it can
  for (const type of ways) addEventListener(type, stop, { passive: true })
  watch.observe(document.body)
}

// ---------- toasts ----------
export const toasts = $state([])
let toastId = 0
const timers = new Map() // toast id -> the timer that takes it away
/** Say something at the bottom of the window. An error stays until you close it. Anything else leaves by itself (opt.ms),
 *  but not while the pointer or the focus is on it. opt.action: { label, run }. opt.onleave runs when the toast goes
 *  without its action having been used. Returns the toast's id. */
export function toast(text, opt = {}) {
  const kind = opt.kind || 'ok'
  if (kind === 'err') {
    const same = toasts.find((t) => t.kind === 'err' && t.text === text)
    if (same) return same.id // a repeating failure is said once
    const errors = toasts.filter((t) => t.kind === 'err')
    if (errors.length >= 3) dismiss(errors[0].id) // never a wall of them
  }
  const ms = kind === 'err' ? 0 : opt.ms || (opt.action ? 6000 : 3200)
  const t = { id: ++toastId, text, kind, ms, action: opt.action, onleave: opt.onleave }
  toasts.push(t)
  releaseToast(t.id)
  return t.id
}
export const toastError = (e) => toast(e?.message || String(e), { kind: 'err' })
/** For something a page loads by itself: when the app is out of reach, the banner has already said so. */
export const toastLoadError = (e) => e?.offline || toastError(e)
/** Keep a toast on screen (someone is on it). */
export const holdToast = (id) => clearTimeout(timers.get(id))
/** Start its time again. */
export function releaseToast(id) {
  holdToast(id)
  const ms = toasts.find((t) => t.id === id)?.ms
  if (ms) timers.set(id, setTimeout(() => dismiss(id), ms))
}
export function dismiss(id, used = false) {
  const i = toasts.findIndex((t) => t.id === id)
  if (i < 0) return
  const [t] = toasts.splice(i, 1)
  holdToast(id)
  timers.delete(id)
  if (!used) t.onleave?.()
}

// ---------- live state ----------
export const live = $state({
  health: null, // /api/health or null while unknown
  offline: false, // the app itself can't be reached (not ComfyUI): what is on screen may be old, and empty lists mean nothing
  jobs: [], // /api/jobs/changes (with image_counts and cover_image_id)
  imagesStamp: 0, // goes up when images finish or are deleted, so the Gallery loads what it shows again
  workflows: [],
  options: { available: false, samplers: [], schedulers: [], loras: [] },
  config: { max_images_per_job: 16, max_images_per_request: 200, hires_default: true, card_families: [], lora_kinds: [] },
  progress: {}, // job_id -> { idx, frac, value, max, node }: value of max are the steps of the node at work
  preview: {}, // job_id -> number of the newest step preview of the image being generated (the picture is fetched by number)
  plans: {}, // plan id -> /api/plans/{id} record (status queued|waiting|loading|planning|done|failed|cancelled; queue_position 1 = next up in the line)
  cardBuilds: {}, // 'workflow:<id>' | 'lora:<file>' -> latest build state { stage, message, ... }
  workflowCards: [], // /api/cards/workflows (status per workflow)
  loras: [], // /api/cards/loras (every LoRA file / card)
  wildcardsStamp: 0, // goes up when a wildcard list is deleted, so the Wildcards section loads its lists again
  update: null, // /api/update: whether this copy can update itself and where an update stands (null while unknown)
  offer: null, // {latest, url, notes}: the newer version the check at start found, until its notice is dismissed
  ready: false,
})

export const comfyUp = () => !!live.health?.comfy?.reachable

export async function refreshHealth() {
  try {
    live.health = await api.health()
  } catch {
    live.health = null
  }
}
// The job list arrives whole once, then as changes. One request runs at a time, so answers can't overtake each other.
let jobsRev = '' // hand it back to get only what changed since that answer
let jobsLast = Promise.resolve()
let jobsNext = null // a fetch that has not started yet: calls made meanwhile share it
let jobsWhole = false
/** Bring the job list up to date. `whole`: take all of it again (an edit shown on screen was refused). */
export function refreshJobs(whole = false) {
  jobsWhole ||= whole
  if (!jobsNext) {
    jobsNext = jobsLast = jobsLast.then(async () => {
      jobsNext = null
      const since = jobsWhole ? '' : jobsRev
      jobsWhole = false
      try {
        applyJobs(await api.jobChanges(since))
      } catch {
        if (!since) jobsRev = '' // the whole list is still owed
      }
    })
  }
  return jobsNext
}
function applyJobs({ rev, full, jobs, gone }) {
  jobsRev = rev
  if (full) live.jobs = jobs
  else if (jobs.length || gone.length) {
    const byId = new Map(live.jobs.map((j) => [j.id, j]))
    for (const id of gone) byId.delete(id)
    for (const j of jobs) byId.set(j.id, j)
    live.jobs = [...byId.values()].sort((a, b) => a.position - b.position || a.id - b.id)
  }
}
export async function refreshPlans() {
  try {
    for (const p of await api.plans(5)) live.plans[p.id] = p
  } catch {}
}
export async function refreshWorkflows() {
  try {
    live.workflows = await api.workflows()
  } catch {}
}
/** Check every workflow against the running ComfyUI. Returns the error (ComfyUI down) or null; the list then falls back to the last check. */
export async function recheckWorkflows() {
  try {
    live.workflows = await api.recheckWorkflows()
    return null
  } catch (e) {
    await refreshWorkflows()
    return e
  }
}
export async function refreshWorkflowCards() {
  try {
    live.workflowCards = await api.cards('workflows')
  } catch {}
}
export async function refreshLoras(rescan = false) {
  try {
    live.loras = rescan ? await api.rescanLoras() : await api.cards('loras')
  } catch (e) {
    if (rescan) throw e
  }
}
/** Add and remove the user's tags on LoRAs; the list on screen follows at once. Throws the server's message. */
export async function changeLoraTags(keys, add = [], remove = []) {
  const { tags } = await api.loraTags(keys, add, remove)
  for (const entry of live.loras) if (entry.key in tags) entry.user_tags = tags[entry.key]
}
/** After a LoRA, workflow or wildcard list was deleted (here or in another window): load what it touched again. */
export function afterDelete(kind) {
  if (kind === 'lora') refreshLoras()
  else if (kind === 'workflow') {
    refreshWorkflows()
    refreshWorkflowCards()
    refreshJobs() // its jobs no longer name it
  } else if (kind === 'wildcard') live.wildcardsStamp++
}
export async function refreshCardBuilds() {
  try {
    for (const b of await api.cardBuilds()) live.cardBuilds[`${b.kind}:${b.key}`] = b
  } catch {}
}
export async function refreshConfig() {
  try {
    live.config = await api.config()
  } catch {}
}
export async function refreshOptions() {
  try {
    live.options = await api.options()
  } catch {}
}
let updateEvents = 0
/** Take the update state a request answers with, unless an event brought a newer one while it was on its way. */
export async function changeUpdate(request) {
  const before = updateEvents
  const status = await request
  if (before === updateEvents) live.update = status
}
export const refreshUpdate = () => changeUpdate(api.update()).catch(() => {})

const debounce = (fn, ms) => {
  let t
  return () => {
    clearTimeout(t)
    t = setTimeout(fn, ms)
  }
}
const softJobs = debounce(refreshJobs, 120)
const softImages = debounce(() => live.imagesStamp++, 200)
const softHealth = debounce(refreshHealth, 300)
const softLoras = debounce(refreshLoras, 300)
const softCards = debounce(() => {
  refreshWorkflowCards()
  refreshLoras()
}, 200)

function onEvent(ev) {
  switch (ev.type) {
    case 'plan':
      live.plans[ev.plan.id] = ev.plan
      softJobs()
      break
    case 'queue':
      if (live.health) live.health.queue = ev.queue
      softHealth()
      break
    case 'job':
      if (ev.status !== 'running') delete live.progress[ev.job_id]
      if (ev.status !== 'done') delete live.preview[ev.job_id] // a finished job keeps its last frame until its thumbnail is there
      softJobs()
      if (ev.status === 'done') softImages()
      break
    case 'image':
      if (ev.status === 'running') live.progress[ev.job_id] = { idx: ev.idx, frac: 0, node: null }
      if (ev.status !== 'done') delete live.preview[ev.job_id] // a finished image keeps its last frame until its thumbnail is there
      softJobs()
      if (ev.status === 'done') softImages()
      break
    case 'lora_cover':
      softLoras() // a LoRA's cover was fetched in the background
      break
    case 'library':
      afterDelete(ev.kind) // something was deleted, perhaps from another window
      break
    case 'update':
      updateEvents++
      live.update = ev.update
      break
    case 'card': {
      live.cardBuilds[`${ev.kind}:${ev.key}`] = ev
      if (ev.stage === 'done' || ev.stage === 'failed') softCards()
      break
    }
    case 'progress': {
      const p = live.progress[ev.job_id] || (live.progress[ev.job_id] = { idx: ev.idx, frac: 0, node: null })
      p.idx = ev.idx
      p.frac = ev.max ? ev.value / ev.max : 0
      p.value = ev.value
      p.max = ev.max
      p.node = ev.node
      break
    }
    case 'preview':
      live.preview[ev.job_id] = ev.number
      break
    case 'executing': {
      const p = live.progress[ev.job_id]
      if (p) p.node = ev.node
      break
    }
  }
}

let source
function listen() {
  source = new EventSource('/api/events')
  source.onmessage = (m) => {
    try {
      onEvent(JSON.parse(m.data))
    } catch {}
  }
  // EventSource reconnects by itself; re-sync everything once it does.
  source.onopen = resync
  source.onerror = refreshHealth // a dropped stream is the first sign that the app is gone
}
export function connect() {
  if (source) return
  listen()
  // The app window suspends this page while it is hidden in the tray, so events can be missed: re-sync when it is shown.
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) resync()
  })
}

function resync() {
  refreshJobs()
  live.imagesStamp++
  refreshHealth()
  refreshCardBuilds()
  refreshPlans()
  refreshUpdate()
}

onReach((answered) => {
  if (answered !== live.offline) return // nothing changed
  live.offline = !answered
  if (answered) reload()
})
/** The app is back (it may have been restarted): load everything the pages show again. */
function reload() {
  if (source?.readyState === EventSource.CLOSED) listen()
  resync()
  refreshWorkflows()
  refreshWorkflowCards()
  refreshConfig()
  refreshOptions()
  refreshLoras()
  live.wildcardsStamp++
}

// ---------- first-run setup ----------
// Skipping or finishing the setup page is remembered for this session only (until the app window is closed).
const SETUP_DISMISSED = 'cp.setup.dismissed'
export const setupDismissed = () => {
  try {
    return sessionStorage.getItem(SETUP_DISMISSED) === '1'
  } catch {
    return false
  }
}
export function dismissSetup() {
  try {
    sessionStorage.setItem(SETUP_DISMISSED, '1')
  } catch {}
}
/** At start: open the setup page when something the app can't work without is missing (unless it was skipped this session). */
async function checkSetup() {
  if (setupDismissed() || route.name === 'setup') return
  try {
    if ((await api.setupStatus()).needs_setup) go('setup')
  } catch {}
}

export async function boot() {
  connect()
  await Promise.all([refreshHealth(), refreshJobs(), refreshWorkflows(), refreshOptions(), refreshConfig(), refreshCardBuilds(), refreshPlans(), refreshWorkflowCards()])
  live.ready = true
  checkSetup()
  refreshLoras() // covers on the job cards; not waited for, the first scan can take a while
  setInterval(refreshHealth, 6000)
  // options need ComfyUI; pick them up once it comes back
  let wasUp = comfyUp()
  setInterval(() => {
    if (comfyUp() && (!wasUp || !live.options.available)) refreshOptions()
    wasUp = comfyUp()
  }, 3000)
}

// ---------- derived helpers ----------
export const runningJobs = () => live.jobs.filter((j) => j.status === 'running')
export const queuedJobs = () => live.jobs.filter((j) => j.status === 'queued')
export const activeCount = () => runningJobs().length + queuedJobs().length

/** Images were deleted (or may have been, in part): the Gallery, the job rows and the workflow covers catch up. */
export function imagesDeleted() {
  live.imagesStamp++
  refreshJobs()
  refreshWorkflows()
}

export const clip = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + '…' : s)
export const jobTitle = (job) => {
  if (job.description) return job.description
  const p = job.fields?.prompts?.value?.[0]
  return p ? clip(p, 56) : 'Untitled job'
}
/** The workflow's full title as imported: for tooltips. */
export const workflowTitle = (id) => (id ? live.workflows.find((w) => w.id === id)?.title || id : 'No workflow yet')
/** The same on one line, as it reads on screen. */
export const workflowLabel = (id) => (id ? displayName(workflowTitle(id)).label : workflowTitle(id))

export const isActivePlan = (p) => !!p && p.status !== 'done' && p.status !== 'failed' && p.status !== 'cancelled'
/** Every planning run that is still working or waiting in the line, in the order submitted (the first is the one being worked on). */
export const activePlans = () => Object.values(live.plans).filter(isActivePlan).sort((a, b) => a.id - b.id)
export const blockingIssues = (job) => (job.issues ?? []).filter((i) => i.severity === 'blocking')

// ---------- what the planner may use ----------
/** A card of this status is one the planner reads: approved, or a draft when drafts are allowed. */
export const cardUsable = (status) => status === 'approved' || (live.config.allow_draft_cards && status === 'draft')
/** The workflows that take a written request. An image tool takes none, so the Plan page neither lists nor counts it. */
export const requestWorkflows = () => live.workflows.filter((w) => w.kind !== 'tool')
/** Workflows the planner can work on (runnable, with a usable card), each with what its card says it is for. */
export const planWorkflows = () =>
  requestWorkflows().flatMap((w) => {
    const c = live.workflowCards.find((c) => c.key === w.id)
    return w.runnable && c && cardUsable(c.status) ? [{ ...w, best_for: c.best_for, purpose: c.purpose }] : []
  })
/** Image tools you can run on a picture (runnable, with a usable card): workflows that take one picture and no request. */
export const imageTools = () =>
  live.workflows.flatMap((w) => {
    const c = live.workflowCards.find((c) => c.key === w.id)
    return w.runnable && w.kind === 'tool' && c && cardUsable(c.status) ? [{ ...w, best_for: c.best_for, purpose: c.purpose }] : []
  })

// ---------- prompts that are still to be written ----------
/** The quality tags the workflow's card starts every prompt with ('' when it has none). */
export const qualityPrefix = (workflowId) => live.workflowCards.find((c) => c.key === workflowId)?.quality_prefix ?? ''
const bare = (s) => (s ?? '').replace(/[\s,]+/g, '').toLowerCase()
/** Nothing of its own yet: blank, or only that prefix (spaces and commas aside). Such a prompt names no subject. */
export const isUnwritten = (text, prefix) => !bare(text) || bare(text) === bare(prefix)
/** Number (from 0) of the job's first unwritten prompt, or -1. A job with one can't be run. */
export const unwrittenAt = (job) => (job.fields?.prompts?.value ?? []).findIndex((p) => isUnwritten(p, qualityPrefix(job.workflow_id)))

// ---------- batches: the jobs one request made ----------
/** Group a list of jobs for display. Jobs from one request that gave several jobs become one {batch: true, id, key, request, jobs};
 *  every other job is {job, key}. The group sits where its first job is. */
export function groupJobs(jobs) {
  const sizes = new Map()
  for (const j of jobs) if (j.batch_id != null) sizes.set(j.batch_id, (sizes.get(j.batch_id) ?? 0) + 1)
  const out = []
  const made = new Map()
  for (const j of jobs) {
    if (j.batch_id == null || sizes.get(j.batch_id) < 2) {
      out.push({ job: j, key: `j${j.id}` })
      continue
    }
    let b = made.get(j.batch_id)
    if (!b) {
      b = { batch: true, id: j.batch_id, key: `b${j.batch_id}`, request: j.batch_request || j.meta?.request || '', jobs: [] }
      made.set(j.batch_id, b)
      out.push(b)
    }
    b.jobs.push(j)
  }
  return out
}
/** The rows of the Queue page: jobs that were run (or wait to), grouped into batches; jobs you cleared are left out. */
export function queueEntries() {
  const shown = ['queued', 'running', 'done', 'failed', 'cancelled']
  return groupJobs(live.jobs.filter((j) => shown.includes(j.status) && !j.cleared_at))
}
/** running | queued | done | problems: the section of the Queue page a row belongs to. A batch is running if any job runs,
 *  queued if any waits, done when all are done, otherwise problems (failed or cancelled). */
export function entryState(e) {
  const js = e.batch ? e.jobs : [e.job]
  if (js.some((j) => j.status === 'running')) return 'running'
  if (js.some((j) => j.status === 'queued')) return 'queued'
  return js.every((j) => j.status === 'done') ? 'done' : 'problems'
}
/** Images of a batch (or one job) that are made, and in total. */
export const imageTotals = (jobs) => ({
  done: jobs.reduce((n, j) => n + (j.image_counts?.done ?? 0), 0),
  total: jobs.reduce((n, j) => n + j.count, 0),
})
/** What deleting a Gallery folder ("b<plan id>" or "j<job id>") would stop: 'running' (jobs of it run or wait), 'planning'
 *  (its jobs or its request are still being planned), or null. */
export function folderWork(key) {
  const n = Number(key.slice(1))
  const batch = key[0] === 'b'
  const jobs = live.jobs.filter((j) => (batch ? j.batch_id : j.id) === n)
  if (jobs.some((j) => j.status === 'running' || j.status === 'queued')) return 'running'
  return jobs.some((j) => j.status === 'planning') || (batch && isActivePlan(live.plans[n])) ? 'planning' : null
}
/** A batch's cover: the first finished image of its first job that has one (its image id, or null). */
export const batchCover = (jobs) => jobs.find((j) => j.cover_image_id)?.cover_image_id ?? null

// A "pending prefill" from the gallery ("Use as new job"), consumed by the Plan page.
export const prefill = $state({ recipe: null })

// ---------- edits not saved yet, kept while you are on another page ----------
export const unsaved = $state({ settings: {} }) // settings changed in the form: key -> its value there
export const cardDrafts = new Map() // 'workflow:<id>' | 'lora:<file>' -> a card as edited

// ---------- removing ----------
/** Remove at once (queue rows, and work in progress once confirmed); `call` is one of the api's remove requests. */
export async function removeNow(call) {
  try {
    await call()
  } catch (e) {
    toastError(e)
  }
  await refreshJobs()
}

// cards that haven't run don't ask: they go with a way back
export const leaving = $state([]) // ids of cards taken off the screen whose Undo is still up
/** Take cards away at once, and remove them on the server only when the Undo toast goes. `batchId`: they are a batch card.
 *  Returns the toast's id. (An app closed in that moment keeps them.) */
export function removeWithUndo(jobs, batchId = null) {
  const ids = jobs.map((j) => j.id)
  leaving.push(...ids)
  const back = () => {
    for (const id of ids) {
      const i = leaving.indexOf(id)
      if (i >= 0) leaving.splice(i, 1)
    }
  }
  // a job queued from elsewhere meanwhile is not a card any more: it stays
  const stillCard = (id) => live.jobs.some((j) => j.id === id && ['draft', 'ready', 'planning'].includes(j.status))
  return toast(ids.length === 1 ? 'Job removed' : `${ids.length} jobs removed`, {
    action: { label: 'Undo', run: back },
    onleave: async () => {
      if (batchId != null) await removeNow(() => api.removeBatch(batchId, 'plan'))
      else if (stillCard(ids[0])) await removeNow(() => api.removeJob(ids[0]))
      back()
    },
  })
}

// ---------- start ComfyUI ----------
export const ui = $state({ starting: false })
export async function startComfy() {
  ui.starting = true
  try {
    const r = await api.startComfy()
    // `comfy launch --background` returns before the server answers; wait for it.
    for (let i = 0; i < 40 && !comfyUp(); i++) {
      await refreshHealth()
      if (!comfyUp()) await new Promise((res) => setTimeout(res, 1500))
    }
    if (comfyUp()) toast('ComfyUI is ready')
    else if (r.exit_code) toast(`Could not start ComfyUI: ${r.output.trim().split('\n').pop()}`, { kind: 'err' })
    else toast('ComfyUI is starting, give it a moment', { ms: 6000 })
  } catch (e) {
    toastError(e)
  } finally {
    ui.starting = false
  }
}

// Local preview URLs for uploaded input images (name on ComfyUI -> object URL), this session only.
export const previews = $state({})

// ---------- jobs + workflows helpers ----------
export function upsertJob(job) {
  const { images, ...rest } = job
  const i = live.jobs.findIndex((j) => j.id === rest.id)
  if (i >= 0) live.jobs[i] = { ...live.jobs[i], ...rest }
  else live.jobs.push(rest)
}
export const removeJob = (id) => {
  const i = live.jobs.findIndex((j) => j.id === id)
  if (i >= 0) live.jobs.splice(i, 1)
}

const wfCache = new Map()
/** Full workflow (with slots + defaults), cached per session. */
export function getWorkflow(id, fresh = false) {
  if (fresh || !wfCache.has(id)) {
    const asked = api.workflow(id)
    asked.catch(() => wfCache.delete(id)) // a failure isn't kept: the next call asks again
    wfCache.set(id, asked)
  }
  return wfCache.get(id)
}
