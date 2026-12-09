<script>
  // A small toolbar button that opens a list to choose from. Used for the LoRA filters (several values may be chosen,
  // each with a check mark and a count) and for the sort (one value; picking it closes the list).
  // Arrows, Home and End move through the rows; Enter and Space choose; Esc closes only this list and puts focus back
  // on the button; Tab leaves and closes it. A long list can have a search box (it filters as you type, arrows move down into
  // the rows) and group headings: an option with only `heading` is a title, not a choice.
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import SearchBox from './SearchBox.svelte'
  import { pop, dismissable } from './motion.js'

  let {
    label, // the button's name: Kind, Family, Tags, Sort
    options, // [{ value, label?, count?, note?, warn?, disabled? }], or [{ heading }] for a group title
    selected, // the chosen values (several), or [the chosen value] when `single`
    single = false,
    onpick, // (value) => void
    tall = false, // a long list: scrolls inside a limited height
    wide = false, // long values, such as workflow names
    name = 'Sort by', // what a single choice is called for a screen reader: "Sort by: Newest"
    foot = null, // a link under the list: { label, href }
    search = false, // a search box above the list
    text = '', // what the button says when it should not be the chosen row's own text (the model in use, before its list has loaded)
  } = $props()

  let open = $state(false)
  let right = $state(false) // open to the left of the button's right edge when there's no room on the right
  let active = $state(0) // the row that can be reached with Tab (roving)
  let wrap = $state(null)
  let button = $state(null)
  let rows = $state(null)
  let searchBox = $state(null)
  let q = $state('')

  const has = (v) => selected.includes(v)
  const textOf = (o) => o.label ?? o.value
  const current = $derived(single ? options.find((o) => !o.heading && has(o.value)) : null)
  // what the search leaves (a group title stays while one of its choices does), each choice numbered for the keyboard
  const shown = $derived.by(() => {
    const needle = search ? q.trim().toLowerCase() : ''
    let head = null
    let n = -1
    const out = []
    for (const o of options) {
      if (o.heading) head = o
      else if (!needle || String(textOf(o)).toLowerCase().includes(needle)) {
        if (head) out.push(head), (head = null)
        out.push({ ...o, n: ++n })
      }
    }
    return out
  })

  async function show() {
    const r = button.getBoundingClientRect()
    const width = Math.min(wide ? 340 : single ? 184 : 248, innerWidth - 24)
    right = r.left + width > innerWidth - 12 && r.right >= width
    q = ''
    active = Math.max(0, options.filter((o) => !o.heading).findIndex((o) => has(o.value)))
    open = true
    await tick()
    if (search) searchBox?.querySelector('input')?.focus()
    else rows?.querySelectorAll('button')[active]?.focus()
  }
  function close(refocus = true) {
    if (!open) return
    open = false
    if (refocus) button?.focus()
  }
  // Esc and a press outside close the list. A press on the button itself is the button's own toggle.
  function away(e) {
    if (e.type === 'pointerdown' && wrap?.contains(e.target)) return
    close(e.type === 'keydown')
  }
  function pick(value) {
    onpick(value)
    if (single) close()
  }
  function move(e) {
    const list = [...rows.querySelectorAll('button')]
    const at = list.indexOf(document.activeElement)
    const to = { ArrowDown: Math.min(at + 1, list.length - 1), ArrowUp: Math.max(at - 1, 0), Home: 0, End: list.length - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault()
    active = to
    list[to]?.focus()
  }
  function fromSearch(e) {
    if (e.key !== 'ArrowDown') return
    e.preventDefault()
    rows?.querySelectorAll('button')[0]?.focus()
  }
  function leaving(e) {
    // focus went somewhere outside the list (Tab): close it, leaving focus where it went
    if (e.relatedTarget && !wrap.contains(e.relatedTarget)) close(false)
  }
</script>

<div class="fm" bind:this={wrap} onfocusout={leaving}>
  <button
    type="button"
    class="btn fm-btn"
    class:on={selected.length > 0 && !single}
    bind:this={button}
    aria-haspopup="true"
    aria-expanded={open}
    aria-label={single ? `${name}: ${text || (current ? textOf(current) : '')}` : selected.length ? `${label}, ${selected.length} chosen` : label}
    onclick={() => (open ? close(false) : show())}
    onkeydown={(e) => open && e.key === 'Escape' && (e.stopPropagation(), close())}
  >
    {#if single}{#if label}<span class="fm-k">{label}:</span>{/if}<span class="fm-v">{text || (current ? textOf(current) : '')}</span>
    {:else}<span>{label}</span>{#if selected.length}<span class="fm-n">{selected.length}</span>{/if}{/if}
    <Icon name="chevron" />
  </button>

  {#if open}
    <div class="fm-pop" class:right class:single class:tall class:wide transition:pop={{ y: -4, duration: 200 }} use:dismissable={away}>
      {#if search}<div class="fm-search" bind:this={searchBox}><SearchBox bind:value={q} label="Search {name.toLowerCase()}" placeholder="Search" onkeydown={fromSearch} /></div>{/if}
      <div class="fm-rows" bind:this={rows} role={single ? 'radiogroup' : 'group'} aria-label={single ? name : `Filter by ${label.toLowerCase()}`} onkeydown={move}>
        {#each shown as o (o.heading ? `h:${o.heading}` : o.value)}
          {#if o.heading}
            <span class="fm-head">{o.heading}</span>
          {:else}
          {@const on = has(o.value)}
          {@const i = o.n}
          <button
            type="button"
            class="fm-row"
            class:on
            disabled={o.disabled}
            role={single ? 'radio' : undefined}
            aria-checked={single ? on : undefined}
            aria-pressed={single ? undefined : on}
            tabindex={i === active ? 0 : -1}
            title={textOf(o)}
            onfocus={() => (active = i)}
            onclick={() => pick(o.value)}
          >
            <span class="fm-check" aria-hidden="true"><Icon name="check" /></span>
            <span class="fm-text">{textOf(o)}</span>
            {#if o.note}<span class="fm-note" class:warn={o.warn}>{o.note}</span>{/if}
            {#if o.count !== undefined}<span class="fm-count">{o.count}</span>{/if}
          </button>
          {/if}
        {:else}
          <span class="fm-none">No match</span>
        {/each}
      </div>
      {#if foot}<a class="fm-foot" href={foot.href} onclick={() => close(false)}>{foot.label}</a>{/if}
    </div>
  {/if}
</div>

<style>
  .fm { position: relative; display: inline-flex; }
  .fm-btn { color: var(--text-soft); padding-right: 9px; }
  .fm-btn :global(svg.i) { color: var(--muted); transition: transform 0.25s var(--ease); }
  .fm-btn[aria-expanded='true'] :global(svg.i) { transform: rotate(180deg); }
  .fm-btn[aria-expanded='true'], .fm-btn.on { border-color: var(--line3); color: var(--text); }
  .fm-k { color: var(--muted); }
  .fm-v { color: var(--text); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .fm-n { min-width: 18px; height: 18px; padding: 0 5px; border-radius: var(--r-pill); background: var(--raised); color: var(--text); font-size: var(--fs-xs); line-height: 18px; text-align: center; font-variant-numeric: tabular-nums; }

  .fm-pop { position: absolute; z-index: 40; left: 0; top: calc(100% + 6px); width: 248px; max-width: calc(100vw - 24px); padding: 6px; border-radius: var(--r-xl); background: var(--float); border: 1px solid var(--line2); box-shadow: var(--shadow-pop); transform-origin: 16px 0; }
  .fm-pop.single { width: 184px; }
  .fm-pop.wide { width: 340px; }
  .fm-pop.right { left: auto; right: 0; transform-origin: calc(100% - 16px) 0; }
  .fm-pop.tall .fm-rows { max-height: 284px; overflow-y: auto; overscroll-behavior: contain; }
  .fm-rows { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1px; }
  .fm-row { display: flex; align-items: center; gap: 8px; width: 100%; min-height: 30px; padding: 0 8px; border-radius: var(--r-md); text-align: left; color: var(--text-soft); font-size: var(--fs-md); transition: background 0.15s var(--ease), color 0.15s var(--ease); }
  .fm-row:hover { background: var(--hover); color: var(--text); }
  .fm-row.on { color: var(--text); }
  .fm-row:focus-visible { outline: 2px solid var(--mint); outline-offset: -2px; }
  .fm-check { width: 14px; height: 14px; flex: none; display: grid; place-items: center; color: transparent; }
  .fm-check :global(svg.i) { width: 14px; height: 14px; stroke-width: 2.2; }
  .fm-row.on .fm-check { color: var(--text); }
  .fm-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .fm-row:disabled { color: var(--muted); cursor: default; }
  .fm-row:disabled:hover { background: none; }
  .fm-search { padding: 0 0 6px; }
  .fm-head { padding: 8px 8px 3px; color: var(--muted); font-size: var(--fs-xs); font-weight: 500; }
  .fm-rows > .fm-head:first-child { padding-top: 2px; }
  .fm-none { padding: 6px 8px; color: var(--muted); font-size: var(--fs-sm); }
  .fm-note { flex: none; color: var(--muted); font-size: var(--fs-xs); }
  .fm-note.warn { color: var(--amber); }
  .fm-foot { display: flex; align-items: center; min-height: 30px; margin-top: 4px; padding: 0 8px; border-top: 1px solid var(--line); border-radius: 0 0 var(--r-md) var(--r-md); color: var(--muted); font-size: var(--fs-sm); transition: color 0.2s var(--ease), background 0.2s var(--ease); }
  .fm-foot:hover { color: var(--text); background: var(--hover); }
  .fm-count { flex: none; color: var(--muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
</style>
