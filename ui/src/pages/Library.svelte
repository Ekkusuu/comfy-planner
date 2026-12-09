<script>
  import { onMount, tick, untrack } from 'svelte'
  import Icon from '../Icon.svelte'
  import InfoTip from '../InfoTip.svelte'
  import CoverBadge from '../CoverBadge.svelte'
  import ComfyStatus from '../ComfyStatus.svelte'
  import CardEditor from '../CardEditor.svelte'
  import LoraCatalogue from '../LoraCatalogue.svelte'
  import DeleteDialog from '../DeleteDialog.svelte'
  import Wildcards from '../Wildcards.svelte'
  import { api } from '../api.js'
  import { isBuilding } from '../cards.js'
  import { displayName } from '../names.js'
  import { fade } from '../motion.js'
  import { modal } from '../modal.js'
  import { live, route, toast, toastError, refreshWorkflows, refreshWorkflowCards, refreshLoras, recheckWorkflows, comfyUp, startComfy, ui, restorePlace } from '../store.svelte.js'

  let open = $state(null) // workflow id
  let shown = $state(null) // last opened id, kept while the side sheet fades out
  let queuing = $state(false)
  let importing = $state(false)
  let saved = $state(null) // [{name, path}] or null while loading
  let busyPath = $state(null)
  let checking = $state(false)
  let broken = $state({}) // image id -> its cover failed to load
  let deleting = $state(null) // the workflow whose delete dialog is open: { id, title }

  // One section at a time, each with its own address (#/library, #/library/loras, #/library/wildcards). All three stay in the
  // page, so a search or an open folder is still there when you come back to its section.
  const section = $derived(['loras', 'wildcards'].includes(route.arg) ? route.arg : 'workflows')
  let wildcardCount = $state() // the Wildcards section says how many lists there are
  const sections = $derived([
    { id: 'workflows', href: '#/library', label: 'Workflows', count: live.ready ? live.workflows.length : undefined },
    { id: 'loras', href: '#/library/loras', label: 'LoRAs', count: live.ready && live.loras.length ? live.loras.length : undefined },
    { id: 'wildcards', href: '#/library/wildcards', label: 'Wildcards', count: wildcardCount },
  ])
  // each section is where you left it, also when you come back from another page
  $effect(() => {
    section
    untrack(restorePlace)
  })

  const ready = $derived(live.workflows.filter((w) => w.runnable).length)
  const down = $derived(live.health !== null && !comfyUp())
  const wf = $derived(live.workflows.find((w) => w.id === (open ?? shown)))

  const cardOf = (id) => live.workflowCards.find((c) => c.key === id)
  const cardChip = (id) => {
    if (isBuilding(live.cardBuilds[`workflow:${id}`])) return { text: 'Writing', busy: true }
    const status = cardOf(id)?.status
    return status === 'approved' ? { text: 'Approved', tone: 'ok' } : status === 'draft' ? { text: 'Draft', tone: 'draft' } : { text: 'No card' }
  }
  const wfMissing = $derived(live.workflows.filter((w) => w.runnable && !cardOf(w.id)?.status))

  function openSheet(id) {
    open = id
    shown = id
  }
  let editor = $state() // the open card editor
  /** Close the sheet, unless the editor has unsaved edits to ask about first. */
  function closeSheet() {
    if (editor && !editor.mayClose()) return
    open = null
  }
  // Esc leaves a field alone while you type in it
  const typing = (e) => !!e.target.closest?.('input, textarea, select')
  const sheetEscape = (e) => !editor?.keepEditing() && !typing(e) && closeSheet()
  /** Esc closes the import list. */
  function onkey(e) {
    if (e.key === 'Escape' && !e.defaultPrevented && !typing(e)) importing = false
  }
  // Models may have been added since the last visit: scan again on arrival (quietly) and on the button.
  onMount(() => {
    recheckWorkflows()
    refreshWorkflowCards()
    refreshLoras()
  })
  /** Queue a build for each workflow that has no card; they run one after another with the LLM loaded once. */
  async function buildAll(keys) {
    queuing = true
    try {
      for (const key of keys) live.cardBuilds[`workflow:${key}`] = await api.buildCard('workflows', key)
      toast(`Writing ${keys.length} ${keys.length === 1 ? 'card' : 'cards'}. The queue waits for the current image.`)
    } catch (e) {
      toastError(e)
    } finally {
      queuing = false
    }
  }
  async function rescan() {
    checking = true
    const err = await recheckWorkflows()
    checking = false
    if (err) toastError(err)
    else toast('Workflows rescanned')
  }
  let importPanel = $state()
  async function showImport() {
    importing = !importing
    if (importing) {
      saved = null
      try { saved = await api.savedWorkflows() } catch (e) { saved = []; toastError(e) }
    }
  }
  /** Open the list from somewhere else than its own button (which is then gone): the focus goes with it. */
  async function openImport() {
    if (!importing) showImport()
    await tick()
    importPanel?.focus({ preventScroll: true })
  }
  // a link can open the import list (?import=1) or one workflow's card (?workflow=id): Plan's next step does
  $effect(() => {
    const { workflow, import: wantsImport } = route.query
    if (!wantsImport && !(workflow && live.workflows.some((w) => w.id === workflow))) return
    untrack(() => (wantsImport ? openImport() : openSheet(workflow)))
    history.replaceState(null, '', '#/library') // done once: coming back doesn't open it again
    route.query = {}
  })
  const importedFor = (path) => live.workflows.find((w) => w.source_path === path)
  async function doImport(item) {
    busyPath = item.path
    try {
      const wf = await api.importWorkflow(item.path)
      await refreshWorkflows()
      refreshWorkflowCards()
      const name = displayName(wf.title).label
      toast(wf.runnable ? `${name} is ready` : `${name} imported, but it can’t run yet`)
    } catch (e) {
      toastError(e)
    } finally {
      busyPath = null
    }
  }

  /** The workflow is gone from the list: close its sheet too. */
  function deleted() {
    const id = deleting.id
    deleting = null
    if (open !== id) return
    editor?.forget()
    open = null
  }
  const missingText = (m) => (m.input ? `${m.value}` : `${m.class}`)
</script>

<svelte:window onkeydown={onkey} />

<main class="page">
  <div class="head sticks">
    <h1>Library</h1>
    <nav class="seg sections" aria-label="Library sections">
      {#each sections as s (s.id)}
        <a href={s.href} aria-current={section === s.id ? 'page' : undefined}>{s.label}{#if s.count !== undefined}<span class="n">{s.count}</span>{/if}</a>
      {/each}
    </nav>
    <span class="spacer"></span>
    <ComfyStatus start={!(importing && down && section === 'workflows')} />
  </div>

  <section class="stack lg" hidden={section !== 'workflows'}>
    <div class="section-head">
      <h2 class="sr">Workflows</h2>
      {#if live.workflows.length}<span class="n">{ready} of {live.workflows.length} ready to run</span>{/if}
      <InfoTip title="Workflows" text="Image recipes you built in ComfyUI. Import one and the app keeps its own copy, then the LLM writes a card describing it so the planner knows when to use it. Approve the card after you've checked it. Ready means every model file it needs is on disk; when one is missing, add it, then press Rescan." />
      <span class="spacer"></span>
      {#if wfMissing.length}
        <button class="btn" onclick={() => buildAll(wfMissing.map((w) => w.id))} disabled={queuing} title="Write draft cards for the workflows that have none"><Icon name="spark" />Build {wfMissing.length} missing {wfMissing.length === 1 ? 'card' : 'cards'}</button>
      {/if}
      {#if live.workflows.length}
        {#if down}<span class="waits" id="rescan-waits">Rescan needs ComfyUI running</span>{/if}
        <button class="btn" onclick={rescan} disabled={checking || down} aria-describedby={down ? 'rescan-waits' : undefined} title="Check the model files again, after adding some or restarting ComfyUI">
          <span class:spin={checking} style="display:grid"><Icon name="retry" /></span>Rescan
        </button>
      {/if}
      <button class="btn" onclick={showImport} aria-expanded={importing}><Icon name={importing ? 'x' : 'import'} />{importing ? 'Close' : 'Import'}</button>
    </div>

    <div class="reveal" class:open={importing}>
      <div>
        <div class="composer" style="gap:6px" tabindex="-1" bind:this={importPanel} aria-label="Import a workflow" role="group">
          <h3>Saved in ComfyUI</h3>
          {#if down}
            <div class="off">
              <p class="muted">ComfyUI is offline. Importing needs it running, so it can check your model files.</p>
              <button class="btn sm" class:primary={!live.workflows.length} onclick={startComfy} disabled={ui.starting}>
                {#if ui.starting}<span class="spin" style="display:grid"><Icon name="loader" /></span>Starting{:else}<Icon name="play" />Start ComfyUI{/if}
              </button>
            </div>
          {/if}
          {#if saved === null}
            <p class="muted">Looking for workflows…</p>
          {:else if !saved.length}
            <p class="muted">No saved workflows found in ComfyUI’s user folder.</p>
          {:else}
            <ul class="imports">
              {#each saved as item (item.path)}
                {@const have = importedFor(item.path)}
                <li>
                  <span class="nm">{item.name}</span>
                  {#if have}<span class="muted" style="font-size:var(--fs-sm)">{have.runnable ? 'Imported' : 'Imported, not runnable'}</span>{/if}
                  <button class="btn sm" disabled={busyPath !== null || down} onclick={() => doImport(item)}>
                    {#if busyPath === item.path}<span class="spin" style="display:grid"><Icon name="loader" /></span>Importing{:else}{have ? 'Re-import' : 'Import'}{/if}
                  </button>
                </li>
              {/each}
            </ul>
          {/if}
        </div>
      </div>
    </div>

    {#if !live.ready}
      <div class="skeleton" aria-hidden="true"></div>
    {:else if !live.workflows.length && live.offline}
      <!-- not known, so nothing is claimed: the banner says why -->
    {:else if !live.workflows.length}
      {#if !importing}
        <div class="empty fade-in">
          <div class="glyph"><Icon name="box" /></div>
          <h3>No workflows yet</h3>
          <p>Import a workflow you saved in ComfyUI. The app keeps its own converted copy and never changes your original.</p>
          <button class="btn primary" onclick={openImport}><Icon name="import" />Import</button>
        </div>
      {/if}
    {:else}
      <div class="wfgrid">
        {#each live.workflows as w (w.id)}
          {@const chip = cardChip(w.id)}
          {@const nm = displayName(w.title)}
          <div class="wf-cell">
            <button class="wf" class:open={open === w.id} data-wf={w.id} onclick={() => openSheet(w.id)} aria-haspopup="dialog">
              <span class="cover">
                <CoverBadge tone={chip.tone} busy={chip.busy}>{chip.text}</CoverBadge>
                {#if w.cover_image_id !== null && !broken[w.cover_image_id]}
                  <img src={api.thumbUrl(w.cover_image_id)} alt="" loading="lazy" decoding="async" onerror={() => (broken[w.cover_image_id] = true)} />
                {:else}
                  <span class="ph"><Icon name="image" /><span>No images yet</span></span>
                {/if}
              </span>
              <span class="meta" title={w.title}>
                <span class="wf-name">
                  <span class="wf-title">{nm.name}</span>
                  {#if nm.variant}<span class="wf-variant">{nm.variant}</span>{/if}
                </span>
                <span class="sub">
                  <span class="kind">{w.kind === 'edit' ? 'Image edit' : 'Text to image'}</span>
                  <span class="spacer"></span>
                  {#if w.runnable}
                    <span class="state"><span class="dot"></span>Ready</span>
                  {:else}
                    <span class="state warn"><span class="dot off"></span>Missing {w.missing.length} {w.missing.length === 1 ? 'file' : 'files'}</span>
                  {/if}
                </span>
              </span>
            </button>
            <button class="wf-del" aria-label="Delete {nm.label}" title="Delete this workflow" onclick={() => (deleting = { id: w.id, title: nm.label })}><Icon name="trash" /></button>
          </div>
        {/each}
      </div>
    {/if}
  </section>

  <div hidden={section !== 'loras'}><LoraCatalogue /></div>

  <div hidden={section !== 'wildcards'}><Wildcards bind:count={wildcardCount} /></div>
</main>

{#if open !== null && wf}
  {@const nm = displayName(wf.title)}
  <div class="sheetbox" use:modal={{ onescape: sheetEscape }} transition:fade={{ duration: 180 }}>
    <button class="sheet-scrim" tabindex="-1" aria-label="Close" onclick={closeSheet}></button>
    <div class="sheet" role="dialog" aria-modal="true" aria-label="Workflow {nm.label}">
      <div class="sheet-head">
        <div class="sheet-name" title={wf.title}><h3>{nm.name}</h3>{#if nm.variant}<p>{nm.variant}</p>{/if}</div>
        <span class="spacer"></span>
        <button class="icon-btn danger" onclick={() => (deleting = { id: wf.id, title: nm.label })} aria-label="Delete {nm.label}" title="Delete this workflow"><Icon name="trash" /></button>
        <button class="icon-btn" data-focus onclick={closeSheet} aria-label="Close details"><Icon name="x" /></button>
      </div>
      {#if !wf.runnable}
        <div class="miss">
          <p>{wf.missing.length ? 'These aren’t on disk yet, so this workflow can’t run:' : 'This workflow can’t run:'}</p>
          <ul>
            {#each wf.missing as m}<li><span class="mono">{missingText(m)}</span> <span class="muted">{m.class}{m.input ? `.${m.input}` : ''}</span></li>{/each}
            {#each wf.warnings.filter((x) => typeof x === 'string') as x}<li>{x}</li>{/each}
          </ul>
        </div>
      {/if}
      <CardEditor bind:this={editor} {wf} onclose={() => (open = null)} />
    </div>
  </div>
{/if}

{#if deleting}
  <DeleteDialog kind="workflow" target={deleting.id} name={deleting.title} ondone={deleted} onclose={() => (deleting = null)} />
{/if}

<style>
  section[hidden] { display: none; } /* .stack would show it */
  /* The page's own sections: a step up from the small toolbar toggles, so the current one reads at a glance. Neutral, not
     mint: mint stays for the primary action. */
  .sections { margin-left: 10px; padding: 3px; gap: 3px; background: var(--surface); border-color: var(--line2); }
  .sections a { height: 30px; padding: 0 14px; font-size: var(--fs-md); border-radius: calc(var(--r-lg) - 3px); }
  .sections a:hover:not([aria-current]) { background: var(--hover); }
  .sections a[aria-current] { background: var(--float); color: var(--text); font-weight: 500; box-shadow: inset 0 0 0 1px var(--line2), 0 1px 2px rgba(0, 0, 0, 0.35); }
  .sections a[aria-current] .n { color: var(--text-soft); }
  .sections a:focus-visible { outline-offset: 1px; }
  .waits { color: var(--muted); font-size: var(--fs-sm); }
  .off { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
  .off p { flex: 1; min-width: 240px; font-size: var(--fs-sm); }
  .imports { list-style: none; margin: 4px 0 0; padding: 0; display: grid; }
  .imports li { display: flex; align-items: center; gap: 12px; padding: 7px 0; border-top: 1px solid var(--line); }
  .imports li:first-child { border-top: 0; }
  .imports .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .wfgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 14px; }
  .wf-cell { position: relative; min-width: 0; display: grid; }
  .wf-del { position: absolute; top: 8px; right: 8px; z-index: 3; width: 26px; height: 26px; border-radius: var(--r-pill); display: grid; place-items: center; background: var(--overlay); border: 1px solid var(--line2); color: var(--text-soft); opacity: 0; transition: opacity 0.2s var(--ease), color 0.2s var(--ease), border-color 0.2s var(--ease), background 0.2s var(--ease); }
  .wf-del :global(svg.i) { width: 13px; height: 13px; }
  .wf-cell:hover .wf-del, .wf-del:focus-visible { opacity: 1; }
  .wf-del:hover, .wf-del:focus-visible { border-color: var(--red-line); color: var(--red); background: var(--red-dim); }
  @media (hover: none) { .wf-del { opacity: 1; } }
  .wf { display: grid; grid-template-rows: auto 1fr; align-content: start; text-align: left; background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-2xl); overflow: hidden; transition: border-color 0.25s var(--ease), transform 0.15s var(--ease); }
  .wf:hover { border-color: var(--line2); }
  .wf.open { border-color: var(--mint-line); }
  .wf:focus-visible { outline: 2px solid var(--mint); outline-offset: 2px; }
  .wf:active { transform: scale(0.99); }
  .cover { position: relative; display: block; aspect-ratio: 4 / 3; background: var(--raised); overflow: hidden; }
  .cover img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; transition: transform 0.6s var(--ease); animation: fadein 0.45s var(--ease) backwards; }
  .wf:hover .cover img { transform: scale(1.03); }
  .cover::after { content: ''; position: absolute; inset: 0; box-shadow: inset 0 -1px 0 var(--line); pointer-events: none; }
  .ph { position: absolute; inset: 0; display: grid; place-content: center; justify-items: center; gap: 8px; color: var(--faint); font-size: var(--fs-sm); background: var(--ph-glow); }
  .ph :global(svg.i) { width: 22px; height: 22px; }
  /* the name and, under it, the variant that tells workflows apart: in full, on as many lines as it needs */
  .meta { display: grid; grid-template-rows: 1fr auto; gap: 8px; padding: 12px 14px 13px; min-width: 0; }
  .wf-name { display: grid; gap: 2px; align-content: start; min-width: 0; }
  .wf-title { font-weight: 500; line-height: 1.35; overflow-wrap: anywhere; }
  .wf-variant { color: var(--muted); font-size: var(--fs-sm); line-height: 1.4; overflow-wrap: anywhere; }
  .sub { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .kind { height: 22px; padding: 0 8px; border-radius: var(--r-sm); background: var(--raised); color: var(--muted); font-size: var(--fs-xs); font-weight: 500; display: inline-flex; align-items: center; white-space: nowrap; }
  .state { display: inline-flex; align-items: center; gap: 7px; color: var(--muted); font-size: var(--fs-sm); white-space: nowrap; }
  .state.warn { color: var(--amber); }

  .miss p { color: var(--amber); font-size: var(--fs-md); margin-bottom: 6px; }
  .miss ul { margin: 0; padding: 0 0 0 18px; display: grid; gap: 3px; font-size: var(--fs-md); }
</style>
