<script>
  // The Gallery's viewer: one image large, its recipe beside it. The picture fits the stage or shows at 100% (one image
  // pixel on one screen pixel) with drag to pan. Arrows, Home, End and the wheel step through the images; Del asks to delete.
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import Menu from './Menu.svelte'
  import LoraCoverPicker from './LoraCoverPicker.svelte'
  import ToolPicker from './ToolPicker.svelte'
  import { api } from './api.js'
  import { copyText } from './clipboard.js'
  import { live, go, toast, toastError, prefill, refreshWorkflows, imageTools } from './store.svelte.js'
  import { displayName } from './names.js'
  import { pop, fade, dismissable } from './motion.js'
  import { modal } from './modal.js'

  // images: the ones to step through, newest first; id: the one shown (null closes). total: how many there are to step through,
  // as it is said ("8", or "100+" while older pages are not loaded). deletedText(n): what is said after a delete.
  // ongone(ids): they were deleted. onrated(id, rating): the favourite mark changed.
  let { images, id = $bindable(), total, deletedText, ongone, onrated } = $props()

  const idx = $derived(images.findIndex((i) => i.id === id))
  const cur = $derived(images[idx])
  const r = $derived(cur?.recipe ?? {})
  const made = $derived(r.workflow_title ? displayName(r.workflow_title) : { name: 'Image', variant: '' })
  // what you typed on the Plan page, for images from planned jobs
  const asked = $derived(live.jobs.find((j) => j.id === cur?.job_id)?.meta?.request ?? '')

  const close = () => (id = null)
  const step = (d) => {
    const n = images[idx + d]
    if (n) id = n.id
  }

  // ----- fit or 100% -----
  let dims = $state({}) // image id -> its pixel size, known once the full file has loaded
  let zoomed = $state(false)
  let canvas = $state()
  const size = $derived(dims[cur?.id])
  const actualWidth = $derived(size ? size.w / devicePixelRatio : 0)
  const onload = (image, e) => (dims[image.id] = { w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })
  /** Show the picture at 100%, with the point (x, y; 0 to 1 across the picture) in the middle of the stage. */
  async function zoomIn(x = 0.5, y = 0.5) {
    if (!size) return
    zoomed = true
    await tick()
    const img = canvas.querySelector('img')
    canvas.scrollLeft = img.offsetLeft + x * img.offsetWidth - canvas.clientWidth / 2
    canvas.scrollTop = img.offsetTop + y * img.offsetHeight - canvas.clientHeight / 2
  }
  // a drag pans; a click that did not drag switches between fit and 100%
  let drag = null
  let dragged = false
  function grab(e) {
    dragged = false
    if (!zoomed || e.button !== 0 || e.pointerType === 'touch') return // a finger scrolls by itself
    e.preventDefault()
    drag = { x: e.clientX, y: e.clientY, left: canvas.scrollLeft, top: canvas.scrollTop }
    canvas.setPointerCapture(e.pointerId)
  }
  function pull(e) {
    if (!drag) return
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y
    if (Math.abs(dx) + Math.abs(dy) > 4) dragged = true
    canvas.scrollLeft = drag.left - dx
    canvas.scrollTop = drag.top - dy
  }
  const drop = () => (drag = null)
  function press(e) {
    if (dragged) return
    if (zoomed) return (zoomed = false)
    const img = canvas.querySelector('img')
    const box = img.getBoundingClientRect()
    if (!img.naturalWidth) return
    const scale = Math.min(box.width / img.naturalWidth, box.height / img.naturalHeight) // object-fit: contain
    const w = img.naturalWidth * scale, h = img.naturalHeight * scale
    const x = (e.clientX - box.left - (box.width - w) / 2) / w
    const y = (e.clientY - box.top - (box.height - h) / 2) / h
    if (x >= 0 && x <= 1 && y >= 0 && y <= 1) zoomIn(x, y) // a click beside the picture does nothing
  }
  /** At 100% an arrow moves over the picture while it is larger than the stage that way. True when it did. */
  function pan(e) {
    const move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]
    if (!zoomed || !move) return false
    const room = move[0] ? canvas.scrollWidth - canvas.clientWidth : canvas.scrollHeight - canvas.clientHeight
    if (room <= 0) return false
    e.preventDefault()
    canvas.scrollBy({ left: move[0] * 120, top: move[1] * 120 })
    return true
  }
  // the wheel over a fitted picture steps through images; one step per notch, then a short pause so a spin doesn't skip ahead
  let wheelAt = 0
  function onwheel(e) {
    if (zoomed || e.ctrlKey || Math.abs(e.deltaY) < 4) return // at 100% the wheel moves over the picture
    e.preventDefault()
    if (e.timeStamp - wheelAt < 220) return
    wheelAt = e.timeStamp
    step(e.deltaY > 0 ? 1 : -1)
  }
  // warm the cache for the neighbours so arrow keys don't wait on the network
  $effect(() => {
    for (const n of [images[idx - 1], images[idx + 1]]) if (n) new Image().src = api.imageUrl(n.id)
  })

  // ----- delete -----
  let confirming = $state(false) // inline "Delete this image?"
  let askedAt = 0 // when the question appeared
  let menu = $state() // the "more actions" button, which Delete sits behind
  let yesBtn = $state() // the Delete that answers the question
  let busy = $state(false)
  /** Ask, and put the focus on the answer, so deleting takes a second, separate press. */
  async function ask() {
    pickingLora = pickingTool = false
    confirming = true
    askedAt = performance.now()
    await tick()
    yesBtn?.focus()
  }
  async function withdraw() {
    confirming = false
    await tick()
    menu?.focus()
  }
  async function removeCurrent() {
    if (!cur || busy || performance.now() - askedAt < 400) return // too soon after asking to be an answer (a double click, a bouncing key)
    const gone = cur.id, next = images[idx + 1] ?? images[idx - 1]
    busy = true
    try {
      await api.deleteImage(gone)
      id = next?.id ?? null
      ongone([gone])
      toast(deletedText(1))
    } catch (e) {
      toastError(e)
    } finally {
      busy = false
      if (id !== null) withdraw() // the next image (or this one, if it stayed) starts unasked
    }
  }
  // another image starts fitted, unasked and with nothing open
  $effect(() => {
    id
    confirming = false
    zoomed = false
    pickingLora = pickingTool = false
  })

  // ----- favourite, covers, folder -----
  const favourite = $derived(cur?.rating === 1)
  async function toggleFavourite() {
    try {
      const out = await api.setFavourite(cur.id, !favourite)
      onrated(out.id, out.rating)
    } catch (e) {
      toastError(e)
    }
  }
  const coverOf = $derived(cur ? live.workflows.find((w) => w.id === (cur.workflow_id ?? r.workflow_id)) : null)
  const isCover = $derived(!!coverOf?.cover_pinned && coverOf.cover_image_id === cur?.id)
  async function makeCover() {
    try {
      await api.setCover(coverOf.id, cur.id)
      await refreshWorkflows()
      toast(`Cover for ${displayName(coverOf.title).label} updated`)
    } catch (e) {
      toastError(e)
    }
  }
  async function openFolder() {
    try {
      await api.openImageFolder(cur.id)
    } catch (e) {
      toastError(e)
    }
  }
  let pickingLora = $state(false)
  let pickingTool = $state(false) // the image tools to run on this picture
  let picker = $state()
  async function openPicker() {
    pickingTool = false
    pickingLora = true
    await tick()
    picker?.querySelector('input, button')?.focus()
  }
  async function openTools() {
    pickingLora = false
    pickingTool = true
    await tick()
    picker?.querySelector('button')?.focus()
  }
  function closePicker(refocus) {
    if (!pickingLora && !pickingTool) return
    pickingLora = pickingTool = false
    if (refocus) menu?.focus()
  }
  const more = $derived(
    [
      imageTools().length > 0 && { label: 'Run an image tool', icon: 'wand', moves: true, run: openTools },
      coverOf && { label: isCover ? 'Workflow cover' : 'Use as workflow cover', icon: isCover ? 'check' : 'image', disabled: isCover, run: makeCover },
      { label: 'Use as LoRA cover', icon: 'palette', moves: true, run: openPicker },
      { label: 'Open folder', icon: 'folder', run: openFolder },
      { label: 'Delete', hint: 'Del', icon: 'trash', danger: true, moves: true, run: ask },
    ].filter(Boolean),
  )

  // ----- keys; Esc withdraws the innermost thing first (modal.js sends it here) -----
  function escape() {
    if (pickingLora || pickingTool) closePicker(true)
    else if (confirming) withdraw()
    else if (zoomed) zoomed = false
    else close()
  }
  function onkey(e) {
    if (e.target.closest?.('input, textarea, .lora-pop')) return // typing in the LoRA finder: the keys are for it
    // a key held down never deletes: Delete must be pressed again, and a held Enter does not press buttons over and over
    if (e.repeat && (e.key === 'Delete' || (e.key === 'Enter' && e.target.closest?.('button')))) return e.preventDefault()
    if (e.key === 'Delete') confirming ? removeCurrent() : ask()
    else if (pan(e)) return
    else if (e.key === 'ArrowLeft') step(-1)
    else if (e.key === 'ArrowRight') step(1)
    else if (e.key === 'Home') step(-idx)
    else if (e.key === 'End') step(images.length - 1 - idx)
  }

  async function copyRecipe() {
    if (await copyText(JSON.stringify(r, null, 2))) toast('Recipe copied')
    else toast("Couldn't copy the recipe.", { kind: 'err' })
  }
  function useAsJob() {
    prefill.recipe = { ...r, workflow_id: cur.workflow_id ?? r.workflow_id } // the job's workflow now; the recipe keeps the one that made the image
    id = null
    go('plan')
  }
  const when = (s) => (s ? new Date(s).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '')
  const rows = $derived.by(() => {
    if (!cur) return []
    const sz = r.width && r.height ? [r.width, r.height] : size ? [size.w, size.h] : null
    const out = [['Size', sz ? `${sz[0]}×${sz[1]}` : null], ['Steps', r.steps], ['CFG', r.cfg], ['Sampler', r.sampler], ['Scheduler', r.scheduler], ['Seed', r.seed]]
    if (r.hires) out.push(['Hires', `${r.hires_steps ?? '?'} steps, denoise ${r.hires_denoise ?? '?'}`])
    return out.filter(([, v]) => v != null)
  })
</script>

<svelte:window onkeydown={onkey} />

{#if cur}
  <div class="viewer" role="dialog" aria-modal="true" aria-label="Image {cur.id}" use:modal={{ onescape: escape }} transition:fade={{ duration: 220 }}>
    <button class="scrim" tabindex="-1" aria-label="Close" onclick={close}></button>
    <div class="vframe" transition:pop={{ y: 10, scale: 0.98, duration: 320 }}>
      <div class="stage" onwheel={onwheel}>
        <!-- a shortcut for the pointer: the Fit and 100% buttons under the picture do the same from the keyboard -->
        <div class="canvas" class:zoomed class:alpha={cur.tool} bind:this={canvas} role="presentation" onclick={press} onpointerdown={grab} onpointermove={pull} onpointerup={drop} onpointercancel={drop}>
          {#key cur.id}
            <img class="big fade-in" src={api.imageUrl(cur.id)} alt={r.prompt ?? 'Generated image'} draggable="false" style:width={zoomed ? `${actualWidth}px` : null} onload={(e) => onload(cur, e)} />
          {/key}
        </div>
        <button class="nav-btn l" onclick={() => step(-1)} disabled={idx <= 0} aria-label="Previous image"><Icon name="chevleft" /></button>
        <button class="nav-btn r" onclick={() => step(1)} disabled={idx >= images.length - 1} aria-label="Next image"><Icon name="chevright" /></button>
        <div class="under">
          <span class="at mono" aria-live="polite">{idx + 1} of {total}</span>
          <div class="seg" role="group" aria-label="Zoom">
            <button aria-pressed={!zoomed} onclick={() => (zoomed = false)}>Fit</button>
            <button aria-pressed={zoomed} onclick={() => !zoomed && zoomIn()} disabled={!size} title="Actual size. Drag, or use the arrow keys, to move over the picture.">100%</button>
          </div>
        </div>
      </div>
      <aside class="recipe">
        <div class="rh">
          <div class="grow">
            <h2 title={r.workflow_title}>{made.name}</h2>
            {#if made.variant}<p class="variant">{made.variant}</p>{/if}
            <p class="muted">{cur.label ? `${cur.label} · ` : ''}{when(cur.finished_at)} · Job {cur.job_id}, image {cur.idx}</p>
          </div>
          <button class="icon-btn star" class:on={favourite} aria-pressed={favourite} aria-label="Favourite" onclick={toggleFavourite}
            title={favourite ? 'A favourite. Click to take the mark off.' : 'Mark as a favourite: it leads its folder’s cover, and the planner learns what you like from its prompt.'}>
            <Icon name={favourite ? 'starred' : 'star'} />
          </button>
          <button class="icon-btn" data-focus onclick={close} aria-label="Close"><Icon name="x" /></button>
        </div>
        <div class="rbody">
          {#if asked}<section><h4>You asked</h4><p class="prompt">{asked}</p></section>{/if}
          {#if r.prompt}<section><h4>Prompt</h4><p class="prompt">{r.prompt}</p></section>{/if}
          {#if r.prompt_template && r.prompt_template !== r.prompt}<section><h4>Template</h4><p class="prompt dim">{r.prompt_template}</p></section>{/if}
          {#if r.negative}<section><h4>Negative</h4><p class="prompt dim">{r.negative}</p></section>{/if}
          {#if r.loras?.length}
            <section><h4>LoRAs</h4>
              <div class="tags">{#each r.loras as l}<span class="chip" title={l.name}>{displayName(l.name).name} <span class="mono muted">{l.weight}</span></span>{/each}</div></section>
          {/if}
          <section><h4>Settings</h4>
            <dl class="dl tight">{#each rows as [k, v]}<dt>{k}</dt><dd class="mono">{v}</dd>{/each}</dl></section>
        </div>
        <div class="ract">
          {#if confirming}
            <span class="ask">Delete this image? <span class="muted">The file goes to the Recycle Bin.</span></span>
            <span class="spacer"></span>
            <button class="btn sm" onclick={withdraw} disabled={busy}>Cancel</button>
            <button class="btn sm danger armed" bind:this={yesBtn} onclick={removeCurrent} disabled={busy}><Icon name="trash" />Delete</button>
          {:else}
            {#if !cur.tool}<button class="btn primary use" onclick={useAsJob} title="Make a new job on Plan with this image’s workflow and settings"><Icon name="plus" />Use as new job</button>{/if}
            <button class="btn" onclick={copyRecipe} title="Copy everything used to make this image (prompt, seed, size, LoRAs and the rest) as text"><Icon name="copy" />Copy recipe</button>
            <Menu bind:this={menu} label="More actions" items={more} up buttonClass="btn square" />
          {/if}
          {#if pickingLora}
            <div class="pop lora-pop" bind:this={picker} role="dialog" aria-label="Use as LoRA cover" use:dismissable={(e) => closePicker(e.type === 'keydown')} transition:pop={{ y: 4 }}>
              <LoraCoverPicker imageId={cur.id} used={(r.loras ?? []).map((l) => l.name)} ondone={() => closePicker(true)} />
            </div>
          {:else if pickingTool}
            <div class="pop lora-pop" bind:this={picker} role="dialog" aria-label="Run an image tool" use:dismissable={(e) => closePicker(e.type === 'keydown')} transition:pop={{ y: 4 }}>
              <ToolPicker imageId={cur.id} ondone={() => closePicker(true)} />
            </div>
          {/if}
        </div>
      </aside>
    </div>
  </div>
{/if}

<style>
  .viewer { position: fixed; inset: 0; z-index: 60; display: grid; place-items: center; padding: 20px; }
  .scrim { position: absolute; inset: 0; background: var(--scrim-strong); cursor: default; }
  .vframe { position: relative; width: min(1320px, 100%); height: min(860px, 100%); display: grid; grid-template-columns: minmax(0, 1fr) 360px; grid-template-rows: minmax(0, 1fr); border-radius: var(--r-2xl); background: var(--surface); border: 1px solid var(--line2); box-shadow: var(--shadow-overlay); overflow: hidden; }
  .stage { position: relative; background: var(--bg); min-height: 0; min-width: 0; }
  .canvas { position: absolute; inset: 0; overflow: hidden; }
  /* fitted: the picture keeps clear of the counter and the zoom switch under it */
  .big { position: absolute; left: 20px; top: 20px; width: calc(100% - 40px); height: calc(100% - 80px); object-fit: contain; border-radius: var(--r-md); cursor: zoom-in; }
  .canvas.alpha .big { background: var(--checker); } /* a tool's pictures often have transparent parts */
  .canvas.zoomed { display: grid; overflow: auto; cursor: grab; touch-action: pan-x pan-y; }
  .canvas.zoomed:active { cursor: grabbing; }
  .canvas.zoomed .big { position: static; height: auto; max-width: none; margin: auto; border-radius: 0; cursor: inherit; }
  .nav-btn { position: absolute; top: 50%; width: 36px; height: 36px; margin-top: -18px; border-radius: 50%; background: var(--overlay-control); border: 1px solid var(--line2); display: grid; place-items: center; color: var(--text); transition: background 0.2s var(--ease), opacity 0.2s var(--ease); }
  .nav-btn:hover:not(:disabled) { background: var(--float); }
  .nav-btn:disabled { opacity: 0; pointer-events: none; }
  .nav-btn.l { left: 14px; }
  .nav-btn.r { right: 14px; }
  .under { position: absolute; left: 50%; bottom: 14px; transform: translateX(-50%); display: flex; align-items: center; gap: 10px; padding: 3px 3px 3px 12px; border-radius: var(--r-xl); background: var(--overlay-control); border: 1px solid var(--line2); white-space: nowrap; }
  .under .at { color: var(--text-soft); }
  .under .seg { border: 0; }
  .under .seg button:disabled { opacity: 0.45; }
  .recipe { display: grid; grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr) auto; border-left: 1px solid var(--line); min-height: 0; }
  .rh { display: flex; align-items: flex-start; gap: 4px; padding: 16px 12px 12px 18px; }
  .rh h2 { font-size: var(--fs-lg); font-weight: 600; letter-spacing: -0.005em; }
  .rh p { font-size: var(--fs-sm); }
  .rh .variant { color: var(--text-soft); }
  .star.on, .star.on:hover { color: var(--mint); }
  .rbody { overflow: auto; padding: 4px 18px 16px; display: grid; gap: 18px; align-content: start; }
  .rbody h4 { margin: 0 0 6px; font-size: var(--fs-sm); font-weight: 500; color: var(--muted); }
  .prompt { color: var(--text-soft); font-size: var(--fs-md); line-height: 1.55; overflow-wrap: anywhere; user-select: text; }
  .prompt.dim { color: var(--muted); }
  .tags { display: flex; flex-wrap: wrap; gap: 6px; }
  .dl.tight { grid-template-columns: 90px 1fr; gap: 6px 12px; padding: 0; }
  .dl.tight dt { padding: 0; }
  .ract { position: relative; display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 14px 18px; border-top: 1px solid var(--line); }
  .use { flex: 1 1 auto; }
  .ract :global(.btn.square) { width: 32px; padding: 0; }
  .ask { flex-basis: 100%; color: var(--text-soft); font-size: var(--fs-md); }
  .lora-pop { left: auto; right: 18px; top: auto; bottom: calc(100% - 8px); width: min(324px, calc(100% - 36px)); max-height: min(420px, 60vh); overflow-y: auto; padding: 8px; transform-origin: calc(100% - 16px) 100%; }

  @media (max-width: 900px) {
    .viewer { padding: 0; }
    .vframe { grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr) minmax(0, 46%); height: 100%; border-radius: 0; border: 0; }
    .recipe { border-left: 0; border-top: 1px solid var(--line); }
    .big { left: 12px; top: 12px; width: calc(100% - 24px); height: calc(100% - 68px); }
  }
</style>
