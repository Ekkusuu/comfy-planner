<script>
  // The language model in the Plan head: the model in use, one click to choose another, and its thinking level when it has one.
  // Applies at once. Providers are connected under Settings. While planning or a card build runs the app refuses a switch, and says so in a toast.
  import { onMount } from 'svelte'
  import LlmModelPicker from './LlmModelPicker.svelte'
  import LlmThinking from './LlmThinking.svelte'
  import { llm, refreshLlm } from './llm.svelte.js'

  onMount(refreshLlm) // an agent may have switched the model since the page was last open
</script>

{#if llm.loaded}
  <LlmModelPicker foot={{ label: 'Connect a provider', href: '#/settings?part=llm' }} />
  <LlmThinking menu />
{/if}
