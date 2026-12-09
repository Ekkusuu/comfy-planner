<script>
  // The thinking level of the model in use: only the levels it supports, in the provider's own words, and nothing at all when the model
  // has no thinking control. When the provider doesn't say what its own default is, "Default" is the first choice. As a menu in the
  // Plan head, as a segmented control under Settings.
  import FilterMenu from './FilterMenu.svelte'
  import { llm, chooseLevel, thinkingOf, levelInUse, levelLabel } from './llm.svelte.js'

  let { menu = false } = $props()
  const control = $derived(thinkingOf(llm.active.provider, llm.active.model))
  const level = $derived(levelInUse(control, llm.active.thinking))
  const choices = $derived(control ? [...(control.default ? [] : [{ value: '', label: 'Default' }]), ...control.levels.map((l) => ({ value: l, label: levelLabel(l) }))] : [])
  const pick = (value) => value !== level && chooseLevel(value)
</script>

{#if control}
  {#if menu}
    <FilterMenu label="Thinking" name="Thinking" options={choices} selected={[level]} single onpick={pick} />
  {:else}
    <div class="seg" role="radiogroup" aria-label="Thinking">
      {#each choices as c (c.value)}
        <button type="button" role="radio" aria-checked={c.value === level} onclick={() => pick(c.value)}>{c.label}</button>
      {/each}
    </div>
  {/if}
{/if}
