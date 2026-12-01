<script module>
  // The newest loaded frame outlives the component, so a batch that hops between jobs, or a return to the Queue page,
  // keeps its picture instead of going blank.
  let held = null // { scope, url, ar }
</script>

<script>
  // The large live picture of the running row on the Queue page: the newest step preview of the image being generated.
  // A frame replaces the last one only after it has loaded (no flicker). Between images the last frame stays, dimmed.
  // Until the first frame there is only a small box that says what it waits for.
  import Icon from './Icon.svelte'
  import { api } from './api.js'
  import { live, comfyUp } from './store.svelte.js'

  // jobId: the job now running (null between jobs of a batch). scope: what the picture belongs to, a job or a whole batch.
  let { jobId, scope } = $props()

  let frame = $state(held?.scope === scope ? held : null)
  $effect(() => {
    const number = jobId != null ? live.preview[jobId] : null
    if (!number) return
    const url = api.previewUrl(jobId, number)
    const img = new Image()
    let stale = false
    img.onload = () => {
      if (stale) return
      frame = held = { scope, url, ar: img.naturalWidth / img.naturalHeight }
    }
    img.src = url
    return () => { stale = true }
  })
  const between = $derived(!!frame && !live.preview[jobId])
  const waiting = $derived(
    live.health && !comfyUp() ? 'Waiting for ComfyUI'
      : live.health?.queue?.held ? 'Waiting while the planner uses the graphics card'
        : live.progress[jobId] ? 'The first preview is on its way'
          : 'Waiting for ComfyUI to start the image',
  )
</script>

{#if frame}
  <div class="stage-pic" class:between style="--ar:{frame.ar}">
    <img src={frame.url} alt="Live preview of the image being generated" decoding="sync" />
  </div>
{:else}
  <div class="stage-pic waiting">
    <Icon name="image" />
    <span>{waiting}</span>
  </div>
{/if}
