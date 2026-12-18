<script>
  // Shown on Plan in place of the request box while there is no workflow to plan with: the one next step, by what is missing.
  import Icon from './Icon.svelte'
  import { live, requestWorkflows, go } from './store.svelte.js'
  import { isBuilding } from './cards.js'
  import { displayName } from './names.js'

  // primary: its button is the page's mint one. compact: there are job cards under it. onadd: a job by hand is possible too.
  let { primary = true, compact = false, onadd } = $props()

  const runnable = $derived(requestWorkflows().filter((w) => w.runnable))
  const statusOf = (id) => live.workflowCards.find((c) => c.key === id)?.status

  // query: what the Library opens on arrival
  const step = $derived.by(() => {
    if (!requestWorkflows().length) {
      return { icon: 'import', title: 'Import your first workflow', action: 'Import a workflow', query: { import: 1 },
        text: 'Planning works on a workflow you saved in ComfyUI. Import one in the Library, then approve its card.' }
    }
    if (!runnable.length) {
      return { icon: 'alert', title: 'No workflow can run yet', action: 'See what is missing', query: { workflow: requestWorkflows()[0].id },
        text: 'ComfyUI lacks files or nodes your workflows need. The Library names them.' }
    }
    const draft = runnable.find((w) => statusOf(w.id) === 'draft')
    if (draft) {
      return { icon: 'check', title: 'Approve a card to start planning', action: 'Review the card', query: { workflow: draft.id },
        text: `The planner works only from cards you have checked. Read the one for ${displayName(draft.title).label} and approve it.` }
    }
    const first = runnable[0]
    const writing = isBuilding(live.cardBuilds[`workflow:${first.id}`])
    return { icon: 'library', title: writing ? 'A card is being written' : 'Build a card to start planning', action: 'Open the card', query: { workflow: first.id },
      text: writing ? `Once it is written, check the card for ${displayName(first.title).label} and approve it.` : `A card tells the planner how to use a workflow. Build one for ${displayName(first.title).label}, check it and approve it.` }
  })
</script>

<div class="empty fade-in" class:compact>
  <div class="glyph"><Icon name={step.icon} /></div>
  <h3>{step.title}</h3>
  <p>{step.text}</p>
  <div class="acts">
    <button class="btn" class:primary onclick={() => go('library', step.query)}>{step.action}</button>
    {#if onadd}<button class="btn" onclick={onadd}><Icon name="plus" />Add job by hand</button>{/if}
  </div>
  <a class="text-btn" href="#/how">How it works</a>
</div>

<style>
  .acts { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
</style>
