<script>
  // One line on the Plan page for windows too narrow for the Queue column beside the jobs (it sits below all of them there):
  // what is running and how far it is, and how much waits. The whole line opens the Queue.
  import { live, comfyUp, jobTitle, queueEntries, entryState, imageTotals } from './store.svelte.js'

  const entries = $derived(queueEntries())
  const running = $derived(entries.find((e) => entryState(e) === 'running'))
  const waiting = $derived(entries.filter((e) => entryState(e) === 'queued').length)
  const jobs = $derived(running ? (running.batch ? running.jobs : [running.job]) : [])
  const totals = $derived(imageTotals(jobs))
  const title = $derived(running ? (running.batch ? running.request || 'Batch' : jobTitle(running.job)) : '')
  const progress = $derived(running?.batch ? `${totals.done} of ${totals.total} images` : `Image ${Math.min(totals.done + 1, totals.total)} of ${totals.total}`)
  // why nothing moves, when nothing does
  const held = $derived(
    live.health && !comfyUp() ? 'Waiting for ComfyUI' : live.health?.queue?.paused ? 'Queue paused' : live.health?.queue?.held ? 'Paused for planning' : '',
  )
</script>

{#if (running || waiting) && !live.offline}
  <a class="runsum" href="#/queue">
    <span class="dot" class:off={held && !running} class:wait={!running}></span>
    {#if running}
      <span class="what">{title}</span>
      <span class="how">{held || progress}</span>
    {:else}
      <span class="what">{held || 'Queue'}</span>
    {/if}
    {#if waiting}<span class="how">{waiting} waiting</span>{/if}
    <span class="go">Open queue</span>
  </a>
{/if}

<style>
  .runsum { display: flex; align-items: center; gap: 12px; min-height: 36px; margin: -14px 0; padding: 0 12px; border: 1px solid var(--line); border-radius: var(--r-xl); background: var(--surface); font-size: var(--fs-sm); transition: border-color 0.2s var(--ease); }
  .runsum:hover { border-color: var(--line2); }
  .what { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-soft); }
  .how { flex: none; color: var(--muted); white-space: nowrap; }
  .go { flex: none; margin-left: auto; color: var(--text); font-weight: 500; white-space: nowrap; }
  @media (min-width: 1000px) { .runsum { display: none; } } /* the Queue column is beside the jobs there */
</style>
