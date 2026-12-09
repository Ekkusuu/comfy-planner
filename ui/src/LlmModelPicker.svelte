<script>
  // The one model picker: the models of every connected provider, grouped by provider, from the providers' own lists, with a search
  // box when the list is long. Choosing one applies at once. Used in the Plan head and under Settings. No model name is typed anywhere.
  import { onMount } from 'svelte'
  import FilterMenu from './FilterMenu.svelte'
  import { llm, loadModels, chooseModel, activeName, thinkingOf } from './llm.svelte.js'

  let { foot = null } = $props() // a link under the list: { label, href }
  const SEP = '\t' // a choice is "provider<tab>model"

  onMount(() => loadModels()) // an agent may have switched it, or a provider has new models
  const inUse = $derived(`${llm.active.provider}${SEP}${llm.active.model}`)
  const count = $derived(llm.groups.reduce((n, g) => n + g.models.length, 0))
  const options = $derived(
    llm.groups.flatMap((g) => [
      { heading: g.label },
      ...(g.error
        ? [{ value: `${g.id}${SEP}`, label: g.error, note: 'Unavailable', warn: true, disabled: true }]
        : g.models.map((m) => ({ value: `${g.id}${SEP}${m.id}`, label: m.name || m.id }))),
    ]),
  )

  async function pick(value) {
    if (value === inUse) return
    const [provider, model] = value.split(SEP)
    // the thinking level stays when the new model has it too, else the provider's own default applies
    const level = thinkingOf(provider, model)?.levels.includes(llm.active.thinking) ? llm.active.thinking : ''
    await chooseModel(provider, model, level)
  }
</script>

<FilterMenu label="" name="Language model" text={activeName()} {options} selected={[inUse]} single wide tall search={count > 10} {foot} onpick={pick} />
