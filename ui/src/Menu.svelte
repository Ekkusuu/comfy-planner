<script>
  // A "…" button that opens a short list of actions. The list opens on its first item; arrows, Home and End move; Esc goes
  // back to the button; Tab leaves.
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import { pop, dismissable } from './motion.js'

  // items: [{ label, icon, run(byKeyboard), danger, disabled, moves, hint }]; `moves`: the action puts the focus somewhere
  // itself; `hint`: the key that does the same.
  // up: the list opens above the button. buttonClass: how the button looks.
  let { label, items, up = false, buttonClass = 'icon-btn' } = $props()

  let open = $state(false)
  let button = $state()
  let list = $state()
  export const focus = () => button?.focus()

  async function show() {
    open = true
    await tick()
    list?.querySelector('button:not(:disabled)')?.focus()
  }
  function close(refocus = false) {
    if (!open) return
    open = false
    if (refocus) button?.focus()
  }
  function choose(item, e) {
    close(!item.moves)
    item.run(e.detail === 0)
  }
  function key(e) {
    if (e.key === 'Tab') return close(true) // the browser then moves on from the button
    if (e.key.startsWith('Arrow') || e.key === 'Home' || e.key === 'End') e.stopPropagation() // the page's own keys stay out
    const rows = [...list.querySelectorAll('button:not(:disabled)')]
    const at = rows.indexOf(document.activeElement)
    const to = { ArrowDown: (at + 1) % rows.length, ArrowUp: (at - 1 + rows.length) % rows.length, Home: 0, End: rows.length - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault()
    rows[to].focus()
  }
</script>

<div class="menu-wrap" use:dismissable={open ? (e) => close(e.type === 'keydown') : null}>
  <button type="button" class={buttonClass} bind:this={button} aria-label={label} title={label} aria-haspopup="menu" aria-expanded={open}
    onclick={() => (open ? close() : show())}><Icon name="more" /></button>
  {#if open}
    <div class="menu" class:up role="menu" aria-label={label} tabindex="-1" bind:this={list} onkeydown={key} transition:pop={{ y: up ? 4 : -4 }}>
      {#each items as item (item.label)}
        <button type="button" role="menuitem" tabindex="-1" class:danger={item.danger} disabled={item.disabled} onclick={(e) => choose(item, e)}>
          <Icon name={item.icon} />{item.label}{#if item.hint}<kbd aria-hidden="true">{item.hint}</kbd>{/if}
        </button>
      {/each}
    </div>
  {/if}
</div>
