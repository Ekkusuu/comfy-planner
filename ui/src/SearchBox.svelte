<script>
  // A search field with its magnifier: the Library's LoRAs, the Gallery, and the two lists a LoRA is picked from.
  // Its look is .search-box in app.css.
  import Icon from './Icon.svelte'

  // label: its accessible name. onkeydown: for a list the arrow keys move through from here.
  let { value = $bindable(''), label, placeholder = label, onkeydown } = $props()
</script>

<div class="search-box">
  <Icon name="search" />
  <input class="field" type="search" aria-label={label} {placeholder} bind:value {onkeydown} autocomplete="off" spellcheck="false" />
</div>
