<script>
  // The language model switcher in the Plan head: which profile plans and writes cards, one click to change it. Applies at once.
  // A profile that can't be used yet says why in the list; fixing it is under Settings. While planning or a card build runs the
  // app refuses a switch, and says so in a toast.
  import { onMount } from 'svelte'
  import FilterMenu from './FilterMenu.svelte'
  import { llm, refreshLlm, stateOf, switchProfile } from './llm.svelte.js'

  onMount(refreshLlm) // an agent may have switched it meanwhile
  const options = $derived(
    llm.profiles.map((p) => {
      const look = stateOf(p)
      return { value: p.id, label: p.name, note: look.warn ? look.word : '', warn: look.warn, disabled: !p.ready && !p.active }
    }),
  )
</script>

{#if llm.loaded && llm.profiles.length > 1}
  <FilterMenu label="LLM" name="Language model" {options} selected={[llm.active]} single wide onpick={(id) => id !== llm.active && switchProfile(id)}
    foot={{ label: 'Language model settings', href: '#/settings?part=llm' }} />
{/if}
