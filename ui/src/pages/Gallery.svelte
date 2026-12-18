<script module>
  // how far the top level was loaded when the Gallery was left (a return asks for as much, to be scrolled back there), and
  // whether it was filtered then (the filters start empty again, so the place in the filtered list means nothing)
  const left = { entries: 0, filtered: false }
</script>

<script>
  import { onDestroy, tick, untrack } from 'svelte'
  import Icon from '../Icon.svelte'
  import FilterMenu from '../FilterMenu.svelte'
  import SearchBox from '../SearchBox.svelte'
  import ImageViewer from '../ImageViewer.svelte'
  import CoverBadge from '../CoverBadge.svelte'
  import SelectMark from '../SelectMark.svelte'
  import ComfyStatus from '../ComfyStatus.svelte'
  import CancelQuestion from '../CancelQuestion.svelte'
  import { api } from '../api.js'
  import { live, route, go, toast, toastError, toastLoadError, jobTitle, imagesDeleted, restorePlace, folderWork } from '../store.svelte.js'
  import { displayName } from '../names.js'
  import { collapse, takeFocus, nearEnd } from '../motion.js'

  const jobFilter = $derived(route.query.job ? Number(route.query.job) : null)
  const groupKey = $derived(route.query.group || null) // an open folder: a batch ("b12") or a hand-made job with several images ("j5")

  // What is on screen comes from the API and is loaded again when images finish or are deleted: the top level (single images
  // and folders, a page at a time), one folder, or - from a Queue link - the images of one job. On the top level you can
  // search and filter: then the matching images are listed one by one, without folders.
  const mode = $derived(groupKey ? `g${groupKey}` : jobFilter ? `j${jobFilter}` : 'top')

  // ----- search and filters -----
  let typed = $state('') // what is in the search field
  let words = $state('') // what is searched for: the same, a moment after typing stops
  let workflows = $state([]) // ids
  let favourites = $state(false)
  $effect(() => {
    const next = typed.trim()
    const timer = setTimeout(() => (words = next), 250)
    return () => clearTimeout(timer)
  })
  const filtering = $derived(!!words || workflows.length > 0 || favourites)
  const toolbarShown = $derived(!groupKey && !jobFilter && !!(imageTotal || filtering)) // the search and filter bar
  const filters = $derived({ q: words, workflows, favourites })
  const asked = $derived(JSON.stringify(filters))
  function clearFilters() {
    typed = words = ''
    workflows = []
    favourites = false
  }
  const toggleWorkflow = (id) => (workflows = workflows.includes(id) ? workflows.filter((w) => w !== id) : [...workflows, id])

  let entries = $state([]) // top level: {type: 'image', ...image} or {type: 'group', key, title, request, count, cover_image_id, cover_ratio}
  let imageTotal = $state(0)
  let singles = $state(0) // top-level entries that are single images (filtered: every match)
  let made = $state({}) // workflow id -> its images
  let folder = $state(null) // {key, title, request, count, images}
  let flat = $state([]) // the images of one job
  let loaded = $state(false)
  let shownMode = ''
  let shownFilters = ''
  let loadId = 0
  const PAGE = 100 // top-level entries per page
  let wanted = left.entries || PAGE // how many are on screen or asked for: a reload asks for as many again, also after a folder was open
  let arriving = !left.filtered // the top level goes back to where it was left once it has loaded
  left.filtered = false
  onDestroy(() => Object.assign(left, { entries: filtering ? 0 : wanted, filtered: filtering }))
  let entryTotal = $state(0) // top-level entries there are
  let loadingMore = $state(false)
  let moreFailed = $state(false) // don't ask again by itself until something else has loaded
  let grid = $state()
  const keyOf = (e) => (e.type === 'group' ? e.key : e.id)
  const hasMore = $derived(!groupKey && !jobFilter && loaded && entries.length < entryTotal)
  function counts(r) {
    entryTotal = r.total
    imageTotal = r.images
    singles = r.singles
    made = r.workflows
    moreFailed = false
  }
  async function load(m) {
    const id = ++loadId
    try {
      if (groupKey) folder = await api.galleryGroup(groupKey)
      else if (jobFilter) flat = await api.images(500, 0, jobFilter)
      else {
        const r = await api.gallery(wanted, 0, filters)
        if (id !== loadId) return
        entries = r.entries
        counts(r)
      }
    } catch (e) {
      if (e.offline) return // keep what is on screen: it all loads again when the app answers
      if (groupKey) folder = null // gone (deleted, or a stale link)
      else toastError(e)
    }
    if (id !== loadId || m !== mode) return
    loaded = true
    if (!arriving || m !== 'top') return
    arriving = false
    await tick()
    restorePlace()
  }
  $effect(() => {
    const m = mode
    const f = asked
    live.imagesStamp // images finished or were deleted
    untrack(() => {
      if (m !== shownMode) {
        if (shownMode) arriving = true // back from a folder or a job
        shownMode = m
        loaded = false
        folder = null
        endSelect()
      }
      if (f !== shownFilters) {
        if (shownFilters) wanted = PAGE // what is on screen stays until the matches are there
        shownFilters = f
        picked = []
        pickedFolders = []
        bulkConfirm = false
      }
      load(m)
    })
  })
  /** The next page of the top level. A reload that starts meanwhile wins. */
  async function loadMore() {
    if (loadingMore || !hasMore) return
    loadingMore = true
    const id = loadId
    try {
      const r = await api.gallery(PAGE, entries.length, filters)
      if (id !== loadId) return
      const have = new Set(entries.map(keyOf)) // a newer image moves everything down by one: don't show it twice
      entries = [...entries, ...r.entries.filter((e) => !have.has(keyOf(e)))]
      counts(r)
      wanted = Math.max(wanted, entries.length)
    } catch (e) {
      moreFailed = true
      toastLoadError(e)
    } finally {
      loadingMore = false
    }
  }
  /** The "Load more" button. From the keyboard the focus moves on to the first picture that arrived. */
  async function pressMore(e) {
    const before = entries.length
    const byKeyboard = e.detail === 0
    await loadMore()
    await tick()
    if (byKeyboard && entries.length > before) grid?.querySelectorAll('.tile')[before]?.focus()
  }
  const items = $derived(groupKey ? (folder?.images ?? []) : jobFilter ? flat : entries.filter((e) => e.type === 'image'))
  const shown = $derived(groupKey || jobFilter ? items : entries)
  const count = $derived(groupKey ? (folder?.count ?? 0) : jobFilter ? flat.length : imageTotal)

  // ----- the top level by day, newest first; a folder or a job is one run of pictures -----
  const day = (stamp) => (stamp ? new Date(stamp).toDateString() : '')
  function dayName(stamp) {
    if (!stamp) return 'Undated'
    const date = new Date(stamp)
    const today = new Date()
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1)
    if (date.toDateString() === today.toDateString()) return 'Today'
    if (date.toDateString() === yesterday.toDateString()) return 'Yesterday'
    return date.toLocaleDateString([], { day: 'numeric', month: 'long', year: date.getFullYear() === today.getFullYear() ? undefined : 'numeric' })
  }
  const days = $derived.by(() => {
    if (groupKey || jobFilter) return shown.length ? [{ key: 'all', label: '', items: shown }] : []
    const out = []
    for (const e of shown) {
      const stamp = e.type === 'group' ? e.newest : e.finished_at
      if (out.at(-1)?.key !== day(stamp)) out.push({ key: day(stamp), label: dayName(stamp), items: [] })
      out.at(-1).items.push(e)
    }
    return out
  })

  // ----- the job whose images are shown (from a Queue link) -----
  const job = $derived(jobFilter ? live.jobs.find((j) => j.id === jobFilter) : null)
  const jobEmpty = $derived.by(() => {
    if (!job) return ['No images yet', 'The job no longer exists, or it has no finished images.']
    if (job.status === 'queued' || job.status === 'running') return ['No images yet', 'Images appear here as they finish.']
    if (job.status === 'done' && !job.image_counts?.done) return ['No images left', 'This job’s images were deleted.']
    return ['No images yet', 'It has no finished images.']
  })

  const options = $derived(
    [...new Set([...Object.keys(made), ...workflows])]
      .map((id) => ({ value: id, label: displayName(live.workflows.find((w) => w.id === id)?.title || id).label, count: made[id] ?? 0 }))
      .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label)),
  )

  /** Drop deleted images from what is on screen now, before the reload brings the same news. */
  function forget(ids) {
    const gone = new Set(ids)
    const before = entries.length
    entries = entries.filter((e) => !(e.type === 'image' && gone.has(e.id)))
    entryTotal -= before - entries.length
    singles -= before - entries.length
    flat = flat.filter((i) => !gone.has(i.id))
    if (folder) folder = { ...folder, images: folder.images.filter((i) => !gone.has(i.id)), count: folder.images.filter((i) => !gone.has(i.id)).length }
    imageTotal = Math.max(0, imageTotal - ids.length)
    imagesDeleted()
  }

  // Aspect ratios, learned as thumbnails load (recipes can lack a size)
  let ratios = $state({})
  const ratio = (im) => (im.recipe.width && im.recipe.height ? im.recipe.width / im.recipe.height : (ratios[im.id] ?? 0.8))
  const onThumb = (im, e) => (ratios[im.id] = e.currentTarget.naturalWidth / e.currentTarget.naturalHeight)

  // ----- viewer -----
  let sel = $state(null) // image id
  const idx = $derived(items.findIndex((i) => i.id === sel))
  // how many pictures the viewer can step through (on the top level: the ones outside folders, loaded yet or not)
  const total = $derived(String(groupKey || jobFilter ? items.length : Math.max(singles, items.length)))
  $effect(() => {
    if (sel !== null && idx < 0) sel = null // filtered away
  })
  // stepping towards the oldest picture loaded: fetch the next page before the viewer runs out
  $effect(() => {
    entries.length // a page of folders alone adds no picture to step to: ask for the one after it
    if (sel !== null && idx >= items.length - 3 && !moreFailed) untrack(loadMore)
  })
  // a changed favourite mark can move a folder's cover or take a picture out of the matches: load again once the viewer closes
  let marked = false
  function rated(id, rating) {
    const image = items.find((i) => i.id === id)
    if (image) image.rating = rating
    marked = true
  }
  $effect(() => {
    if (sel === null && marked) {
      marked = false
      untrack(() => load(mode))
    }
  })

  // ----- select and delete -----
  let selecting = $state(false)
  let picked = $state([]) // image ids
  let pickedFolders = $state([]) // folder keys, on the top level only
  const foldersPicked = $derived(entries.filter((e) => e.type === 'group' && pickedFolders.includes(e.key)))
  const pickedImages = $derived(picked.length + foldersPicked.reduce((sum, f) => sum + f.count, 0)) // what deleting them removes
  const anyPicked = $derived(picked.length + pickedFolders.length > 0)
  const countOf = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
  // said after every delete, and asked before it: the files can be got back from the Recycle Bin
  const deletedText = (n) => (n === 1 ? 'Image deleted. The file is in the Recycle Bin.' : `${n} images deleted. The files are in the Recycle Bin.`)
  const binNote = (n) => (n === 1 ? 'The file goes to the Recycle Bin.' : 'The files go to the Recycle Bin.')
  /** "2 folders and 3 images (27 images in all)", or just "3 images". */
  const pickedText = $derived.by(() => {
    if (!foldersPicked.length) return countOf(picked.length, 'image')
    const what = picked.length ? `${countOf(foldersPicked.length, 'folder')} and ${countOf(picked.length, 'image')}` : countOf(foldersPicked.length, 'folder')
    return `${what} (${countOf(pickedImages, 'image')} in all)`
  })
  let bulkConfirm = $state(false)
  let bulkBtn = $state()
  async function cancelBulk() {
    bulkConfirm = false
    await tick()
    bulkBtn?.focus()
  }
  let busy = $state(false)
  // deleting a folder stops what is still being made for it: the question says so first
  const keepWork = (work) => (work === 'planning' ? 'Keep planning' : 'Keep running')
  const pickedWork = $derived.by(() => {
    const work = foldersPicked.map((f) => folderWork(f.key))
    return work.includes('running') ? 'running' : work.includes('planning') ? 'planning' : null
  })

  // ----- delete a whole folder (asks first, like the images do) -----
  let folderConfirm = $state(false)
  let folderBtn = $state()
  const openWork = $derived(groupKey ? folderWork(groupKey) : null)
  async function cancelFolder() {
    folderConfirm = false
    await tick()
    folderBtn?.focus()
  }
  async function removeFolder() {
    if (!folder || busy) return
    busy = true
    try {
      const { deleted } = await api.deleteGalleryGroup(groupKey)
      imagesDeleted()
      toast(deletedText(deleted)) // more than were on screen, if some finished meanwhile
      go('gallery')
    } catch (e) {
      toastError(e)
      imagesDeleted() // some of the folder may be gone: load what is left
    } finally {
      busy = false
      folderConfirm = false
    }
  }
  function endSelect() {
    selecting = false
    picked = []
    pickedFolders = []
    bulkConfirm = false
    folderConfirm = false
  }
  const toggleSelect = () => (selecting ? endSelect() : (selecting = true))
  function toggleTile(im) {
    picked = picked.includes(im.id) ? picked.filter((i) => i !== im.id) : [...picked, im.id]
    bulkConfirm = false
  }
  function toggleFolder(group) {
    pickedFolders = pickedFolders.includes(group.key) ? pickedFolders.filter((k) => k !== group.key) : [...pickedFolders, group.key]
    bulkConfirm = false
  }
  /** Delete a folder: the ids of the images it showed (the screen drops them at once) and how many were deleted. */
  async function deleteFolder(key) {
    const { images } = await api.galleryGroup(key)
    const { deleted } = await api.deleteGalleryGroup(key)
    return { ids: images.map((i) => i.id), deleted }
  }
  async function removePicked() {
    busy = true
    const folderKeys = [...pickedFolders]
    const [imageResults, folderResults] = await Promise.all([
      Promise.allSettled(picked.map((id) => api.deleteImage(id))),
      Promise.allSettled(folderKeys.map(deleteFolder)),
    ])
    const gone = picked.filter((_, i) => imageResults[i].status === 'fulfilled')
    const goneFolders = folderKeys.filter((_, i) => folderResults[i].status === 'fulfilled')
    const folders = folderResults.flatMap((x) => (x.status === 'fulfilled' ? [x.value] : []))
    const goneIds = [...gone, ...folders.flatMap((f) => f.ids)]
    const failed = [...imageResults, ...folderResults].find((x) => x.status === 'rejected')
    busy = false
    entries = entries.filter((e) => !(e.type === 'group' && goneFolders.includes(e.key)))
    entryTotal -= goneFolders.length
    forget(goneIds)
    if (failed) {
      toastError(failed.reason)
      picked = picked.filter((id) => !gone.includes(id))
      pickedFolders = pickedFolders.filter((k) => !goneFolders.includes(k))
      bulkConfirm = false
      imagesDeleted() // a folder may have been deleted in part: load what is left
    } else {
      toast(deletedText(folders.reduce((n, f) => n + f.deleted, gone.length)))
      endSelect()
    }
  }
  /** Esc takes back a delete question, then leaves select mode (the viewer, when open, has Esc to itself). */
  function onkey(e) {
    if (sel !== null || e.key !== 'Escape' || e.defaultPrevented || e.target.closest?.('input')) return
    if (folderConfirm) cancelFolder()
    else if (bulkConfirm) cancelBulk()
    else if (selecting) endSelect()
  }
</script>

<svelte:window onkeydown={onkey} />

  <!-- Select and the bulk actions. With the filter bar they sit at its right end, level with the other controls and the grid's
       edge; in a folder or a job's images (no filter bar) they stay in the page head. -->
  {#snippet selectActions()}
    {#if selecting && anyPicked}
      {#if bulkConfirm}
        <span class="bulk">
          <span class="ask">{pickedWork ? 'Stop the work in progress and delete' : 'Delete'} {pickedText}? <span class="muted">{binNote(pickedImages)}</span></span>
          <button class="btn" use:takeFocus onclick={cancelBulk} disabled={busy}>{pickedWork ? keepWork(pickedWork) : 'Cancel'}</button>
          <button class="btn danger armed" onclick={removePicked} disabled={busy}><Icon name="trash" />Delete</button>
        </span>
      {:else}
        <span class="muted tally">{pickedImages} selected</span>
        <button class="btn danger" bind:this={bulkBtn} onclick={() => (bulkConfirm = true)}><Icon name="trash" />Delete {pickedImages}</button>
      {/if}
    {/if}
    {#if shown.length}
      <button class="btn" onclick={toggleSelect} aria-pressed={selecting}><Icon name={selecting ? 'check' : 'select'} />{selecting ? 'Done' : 'Select'}</button>
    {/if}
  {/snippet}

<main class="page">
  <div class="head">
    {#if groupKey || jobFilter}
      <button class="btn" onclick={() => go('gallery')} aria-label="Back to all images"><Icon name="chevleft" />All images</button>
    {/if}
    <h1>Gallery</h1>
    <span class="spacer"></span>
    {#if !toolbarShown}{@render selectActions()}{/if}
    <ComfyStatus />
  </div>

  {#if toolbarShown}
    <div class="tools">
      <div class="toolbar">
        <SearchBox label="Search images by prompt or request" placeholder="Search prompts and requests" bind:value={typed} />
        {#if options.length > 1 || workflows.length}
          <FilterMenu label="Workflow" {options} selected={workflows} wide onpick={toggleWorkflow} />
        {/if}
        <div class="seg" role="group" aria-label="Which images">
          <button type="button" aria-pressed={!favourites} onclick={() => (favourites = false)}>All</button>
          <button type="button" aria-pressed={favourites} onclick={() => (favourites = true)}>Favourites</button>
        </div>
        <span class="spacer"></span>
        {#if !(selecting && anyPicked)}<span class="muted tally">{count} {count === 1 ? 'image' : 'images'}</span>{/if}
        {@render selectActions()}
      </div>
      {#if filtering && loaded && shown.length}
        <p class="filter-line fade-in">
          <span aria-live="polite">Showing {entryTotal} of {imageTotal}</span>
          <button type="button" class="text-btn" onclick={clearFilters}>Clear filters</button>
        </p>
      {/if}
    </div>
  {/if}

  {#if groupKey && folder}
    <section class="gfolder" aria-label="Folder">
      <div class="gfolder-text">
        <h2 class="gfolder-label">{groupKey.startsWith('b') ? 'Batch' : folder.tool ? 'Image tool' : 'Job'} · {folder.count} {folder.count === 1 ? 'image' : 'images'}</h2>
        <p class="gfolder-request"><q>{folder.request}</q></p>
      </div>
      <div class="gfolder-acts">
        {#if folderConfirm && openWork}
          <!-- the question is under the panel -->
        {:else if folderConfirm}
          <span class="ask">Delete {folder.count === 1 ? 'this image' : `these ${folder.count} images`}? <span class="muted">{binNote(folder.count)}</span></span>
          <button class="btn sm" use:takeFocus onclick={cancelFolder} disabled={busy}>Cancel</button>
          <button class="btn sm danger armed" onclick={removeFolder} disabled={busy}><Icon name="trash" />Delete</button>
        {:else if folder.count}
          <a class="btn sm" href={api.zipUrl(groupKey)} download title="All the pictures of this folder in one ZIP file, in order"><Icon name="import" />Download ZIP</a>
          <button class="btn sm danger" bind:this={folderBtn} onclick={() => (folderConfirm = true)} disabled={busy}><Icon name="trash" />Delete folder</button>
        {/if}
      </div>
      {#if folderConfirm && openWork}
        <CancelQuestion question="Stop the work in progress and delete this folder? {binNote(folder.count)}" keep={keepWork(openWork)}
          yes="Delete" icon="trash" onkeep={cancelFolder} onyes={() => { folderConfirm = false; removeFolder() }} />
      {/if}
    </section>
  {:else if job}
    <section class="gfolder" aria-label="Job">
      <div class="gfolder-text">
        <h2 class="gfolder-label">Job · {flat.length} {flat.length === 1 ? 'image' : 'images'}</h2>
        <p class="gfolder-request">{job.description || job.meta?.request || jobTitle(job)}</p>
      </div>
    </section>
  {/if}

  {#if !live.ready || !loaded}
    {#if !live.offline}<div class="skeleton" aria-hidden="true"></div>{/if}
  {:else if !shown.length}
    {#if !live.offline}
    <div class="empty fade-in">
      <div class="glyph"><Icon name={filtering && !groupKey && !jobFilter ? 'search' : 'gallery'} /></div>
      {#if groupKey}
        <h3>No images yet</h3>
        <p>This folder is empty or no longer exists.</p>
        <button class="btn" onclick={() => go('gallery')}>Show all images</button>
      {:else if jobFilter}
        <h3>{jobEmpty[0]}</h3>
        <p>{jobEmpty[1]}</p>
        <button class="btn" onclick={() => go('gallery')}>Show all images</button>
      {:else if filtering}
        <h3>No images match</h3>
        <p>Nothing fits the search and filters together.</p>
        <button class="btn" onclick={clearFilters}>Clear filters</button>
      {:else}
        <h3>No images yet</h3>
        <p>Finished images land here with the full recipe that made them, so you can reproduce or build on any of them. A request that gives several images becomes one folder.</p>
        <a class="btn primary" href="#/plan"><Icon name="plan" />Go to Plan</a>
      {/if}
    </div>
    {/if}
  {:else}
    <div class="days" bind:this={grid}>
      {#each days as d (d.key)}
        <section class="day">
          {#if d.label}<h2 class="day-name">{d.label}</h2>{/if}
          <div class="grid">
            {#each d.items as im (im.type === 'group' ? im.key : im.id)}
              {#if im.type === 'group'}
                {@const far = im.cover_ratio ?? ratios[`c${im.key}`] ?? 0.8}
                {@const onFolder = pickedFolders.includes(im.key)}
                <button class="tile folder" class:alpha={im.tool} class:picked={onFolder} style="--ar:{far};--w:{Math.round(far * 220)}" out:collapse
                  onclick={() => (selecting ? toggleFolder(im) : go('gallery', { group: im.key }))}
                  aria-pressed={selecting ? onFolder : undefined}
                  aria-label="{selecting ? 'Select' : 'Open'} folder, {im.count} images: {im.title}">
                  <img src={api.thumbUrl(im.cover_image_id)} alt="" loading="lazy" decoding="async" onload={(e) => (ratios[`c${im.key}`] = e.currentTarget.naturalWidth / e.currentTarget.naturalHeight)} />
                  <span class="gshade"></span>
                  <CoverBadge at="tr"><Icon name="image" />{im.count}</CoverBadge>
                  <span class="gtitle">“{im.title}”</span>
                  {#if selecting}<SelectMark at="tl" on={onFolder} />{/if}
                </button>
              {:else}
                {@const ar = ratio(im)}
                {@const on = picked.includes(im.id)}
                <button class="tile" class:alpha={im.tool} class:picked={on} style="--ar:{ar};--w:{Math.round(ar * 220)}" out:collapse
                  onclick={() => (selecting ? toggleTile(im) : (sel = im.id))}
                  aria-pressed={selecting ? on : undefined}
                  aria-label="{selecting ? 'Select' : 'Open'} {im.rating === 1 ? 'favourite ' : ''}image {im.id}: {im.label ?? im.recipe.prompt?.slice(0, 80) ?? ''}">
                  <img src={api.thumbUrl(im.id)} alt="" loading="lazy" decoding="async" onload={(e) => onThumb(im, e)} />
                  {#if im.label && groupKey}<span class="layer" title={im.label}>{im.label}</span>{/if}
                  {#if im.rating === 1}<CoverBadge at="tr" tone="ok" round><Icon name="starred" /></CoverBadge>{/if}
                  {#if selecting}<SelectMark at="tl" {on} />{/if}
                </button>
              {/if}
            {/each}
          </div>
        </section>
      {/each}
    </div>
    {#if hasMore}
      <div class="older">
        <!-- made again after each page, so that one still near the bottom of the window asks for the next -->
        {#key entries.length}<span use:nearEnd={() => !moreFailed && loadMore()}></span>{/key}
        <button class="btn" onclick={pressMore} aria-disabled={loadingMore}>
          {#if loadingMore}<span class="spin" style="display:grid"><Icon name="loader" /></span>Loading{:else}Load more{/if}
        </button>
      </div>
    {/if}
  {/if}
</main>

{#if idx >= 0}
  <ImageViewer images={items} bind:id={sel} {total} {deletedText} ongone={forget} onrated={rated} />
{/if}

<style>
  .tools { display: grid; gap: 10px; }
  .toolbar :global(.search-box) { max-width: 420px; }
  .days { display: grid; grid-template-columns: minmax(0, 1fr); gap: 24px; }
  .day { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
  .day-name { font-size: var(--fs-sm); font-weight: 500; color: var(--muted); }
  .grid { display: flex; flex-wrap: wrap; gap: 8px; }
  .grid::after { content: ''; flex-grow: 1000000; }
  .older { display: grid; justify-items: center; }
  .tile { position: relative; display: block; flex: calc(var(--ar) * 100) 1 calc(var(--w) * 1px); aspect-ratio: var(--ar); min-width: 0; max-width: 100%; border-radius: var(--r-xl); overflow: hidden; background: var(--surface); outline-offset: 2px; content-visibility: auto; }
  .tile img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; transition: transform 0.6s var(--ease), opacity 0.4s var(--ease), border-radius 0.3s var(--ease); }
  .tile:hover img { transform: scale(1.03); }
  .tile.alpha { background: var(--checker); } /* an image tool's pictures: the clear parts show */
  .layer { position: absolute; left: 6px; right: 6px; bottom: 6px; z-index: 1; padding: 2px 8px; border-radius: var(--r-sm); background: var(--overlay); color: var(--text-soft); font-size: var(--fs-xs); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none; }
  .tile.picked img, .tile.picked:hover img { transform: scale(0.94); border-radius: var(--r-md); }
  .tile::after { content: ''; position: absolute; inset: 0; border-radius: inherit; box-shadow: inset 0 0 0 1px var(--line); pointer-events: none; transition: box-shadow 0.25s var(--ease); }
  .tile:hover::after, .tile:focus-visible::after { box-shadow: inset 0 0 0 1px var(--mint-line); }
  .tile.picked::after, .tile.picked:hover::after { box-shadow: inset 0 0 0 2px var(--mint); }
  /* a folder: the cover with the request on it, and cards stacked behind it */
  .tile.folder { margin: 11px 11px 0 0; box-shadow: 5px -5px 0 -1px var(--raised), 5px -5px 0 0 var(--line2), 10px -10px 0 -2px var(--surface), 10px -10px 0 -1px var(--line); }
  .gshade { position: absolute; inset: 0; background: var(--veil-foot); pointer-events: none; }
  .gtitle { position: absolute; left: 12px; right: 12px; bottom: 10px; z-index: 1; color: var(--text); font-size: var(--fs-md); font-weight: 500; line-height: 1.35; text-align: left; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
  .gfolder { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 16px; padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--r-2xl); background: var(--surface); }
  .gfolder-text { min-width: 0; flex: 1; display: grid; gap: 6px; }
  .gfolder :global(.q-ask) { flex-basis: 100%; }
  .gfolder-label { font-size: var(--fs-sm); font-weight: 500; color: var(--muted); }
  .gfolder-request { color: var(--text-soft); font-size: var(--fs-md); line-height: 1.55; max-height: 9em; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; user-select: text; }
  .gfolder-acts { display: flex; align-items: center; gap: 8px; flex: none; flex-wrap: wrap; justify-content: flex-end; }
  .ask { color: var(--text-soft); font-size: var(--fs-md); }
  .tally { font-size: var(--fs-sm); white-space: nowrap; }
  .gfolder-request q { quotes: '“' '”'; }
  .head { flex-wrap: wrap; row-gap: 8px; }
  .bulk { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
  @media (max-width: 1200px) { .bulk { order: 1; flex-basis: 100%; } } /* the question takes its own line under the head */
</style>
