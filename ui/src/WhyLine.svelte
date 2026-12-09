<script>
  // One quiet line under a field: who set it (a quiet dot = the LLM or the workflow, lock = you), why, and any clamp note or issue.
  import Icon from './Icon.svelte'
  import { sentence } from './names.js'

  let { field, fallback = '', issues = [] } = $props()

  const locked = $derived(field?.source === 'locked')
  const text = $derived.by(() => {
    const r = (field?.reason ?? '').trim()
    if (locked) return !r || r === 'set by hand' ? 'Locked by you' : sentence(r)
    return sentence(r) || fallback
  })
</script>

{#if field}
  <span class="why" class:locked>{#if locked}<Icon name="lock" />{:else}<span class="why-dot"></span>{/if}<span>{text}</span></span>
  {#if field.note}<span class="why flag"><Icon name="alert" /><span>{sentence(field.note)}</span></span>{/if}
{/if}
{#each issues as issue}
  <span class="why flag" class:block={issue.severity === 'blocking'}><Icon name="alert" /><span>{issue.message}</span></span>
{/each}
