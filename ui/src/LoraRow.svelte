<script>
  // How a LoRA reads in a list to pick from (the request box's @ menu, a job's "+ LoRA"): cover, name, and a short word on the
  // right (its kind, family or card status). The row around it (.lora-row in app.css) belongs to the list.
  import LoraCover from './LoraCover.svelte'
  import { displayName } from './names.js'

  let { entry, note = '' } = $props() // a /api/cards/loras entry, or just { key }
</script>

<span class="thumb-box"><LoraCover {entry} /></span>
<span class="name">{displayName(entry.key).name}</span>
<span class="note">{note}</span>

<style>
  .thumb-box { position: relative; width: 34px; height: 34px; border-radius: var(--r-sm); overflow: hidden; flex: none; background: var(--raised); box-shadow: 0 0 0 1px var(--line2); }
  .name { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .note { flex: none; color: var(--faint); font-size: var(--fs-sm); }
  .note::first-letter { text-transform: uppercase; }
</style>
