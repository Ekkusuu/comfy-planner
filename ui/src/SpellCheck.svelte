<script>
  // Spelling for a textarea: wavy underlines on a copy of its text behind it, and a short list of replacements on a click
  // on one (or Ctrl+. with the caret in it). The textarea keeps the focus and passes its events on.
  // Goes in the textarea's positioned parent, with the textarea at its top left corner and painted above.
  import { flushSync, onMount, tick, untrack } from 'svelte'
  import { api } from './api.js'
  import { dismissable } from './motion.js'
  import { stem } from './mentions.js'
  import { live } from './store.svelte.js'
  import * as spell from './spell.js'

  // keys: the LoRA file names. ready: the checker is loaded. current: the id of the highlighted option while the list is open.
  let { area, text, keys, ready = $bindable(false), current = $bindable() } = $props()

  const WAIT = 250 // after the last key
  const PAUSE = 900 // before the word you are still typing is marked too

  let marks = $state.raw([])
  let shown = $state.raw('') // the text the marks belong to
  let lists = $state.raw([]) // names of the wildcard lists
  let open = $state.raw(null) // { start, end, word, items, left, top }
  let active = $state(0)
  let layer = $state()
  let copy = $state()
  let held = null // the misspelled word at the caret, not marked yet
  let timer, pause, idle
  let first // its own handle: the first change of the text cancels `idle`

  const parts = $derived.by(() => {
    const out = []
    let at = 0
    for (const m of marks) {
      out.push({ t: shown.slice(at, m.start) }, { t: shown.slice(m.start, m.end), at: m.start })
      at = m.end
    }
    if (out.length) out.push({ t: shown.slice(at) })
    return out
  })
  const count = $derived(open ? open.items.length + 2 : 0) // the replacements, Add to dictionary, Ignore
  $effect(() => {
    current = open ? `rq-sp-${active}` : undefined
  })

  /** Load the checker, once. */
  export function wake() {
    if (!ready) spell.load().then(() => (ready = true)).catch(() => {}) // the browser's own spelling stays on
  }
  onMount(() => {
    if (text.trim()) first = requestIdleCallback(wake) // a saved draft is marked without being clicked
    return () => {
      clearTimeout(timer)
      clearTimeout(pause)
      cancelIdleCallback(idle)
      cancelIdleCallback(first)
    }
  })

  $effect(() => {
    live.wildcardsStamp // a list was deleted, or the app is back
    if (ready && !live.offline) api.wildcards().then((d) => (lists = d.lists.map((l) => l.name))).catch(() => {})
  })
  $effect(() => {
    if (!ready) return
    const names = [...lists]
    for (const l of live.loras) names.push(stem(l.key), ...(l.card?.trigger_words ?? []))
    spell.setVocabulary(names)
    queueMicrotask(() => check(false)) // outside the effect: check() flushes the page
  })
  $effect(() => {
    // on each change only carry the marks along; looking at the words waits for a gap in the typing
    const next = text
    untrack(() => {
      if (next === shown) return
      marks = spell.carry(marks, shown, next)
      shown = next
      held = null
      open = null
      clearTimeout(timer)
      clearTimeout(pause)
      cancelIdleCallback(idle)
      if (ready) timer = setTimeout(() => (idle = requestIdleCallback(() => check(false), { timeout: WAIT })), WAIT)
    })
  })

  /** Mark the misspelled words now. Unless `all`, the one at the caret waits: it may not be finished. */
  function check(all) {
    if (!ready || !area) return
    clearTimeout(timer)
    clearTimeout(pause)
    cancelIdleCallback(idle)
    shown = area.value
    let found = spell.misspelled(shown, keys)
    held = null
    if (!all && document.activeElement === area) {
      const caret = area.selectionStart
      held = found.find((m) => caret >= m.start && caret <= m.end) ?? null
      if (held) {
        found = found.filter((m) => m !== held)
        pause = setTimeout(() => check(true), PAUSE)
      }
    }
    marks = found
    flushSync()
    sync()
  }

  /** Keep the copy the size of the textarea's text area, and scrolled with it. */
  function sync() {
    if (!layer || !marks.length) return
    layer.style.width = `${area.clientWidth}px`
    layer.style.height = `${area.clientHeight}px`
    copy.style.transform = `translateY(${-area.scrollTop}px)`
  }
  $effect(() => {
    if (!area) return
    const moved = () => {
      open = null
      sync()
    }
    area.addEventListener('scroll', moved, { passive: true })
    let width = area.clientWidth
    const watch = new ResizeObserver(() => {
      if (area.clientWidth !== width) open = null // the words have moved
      width = area.clientWidth
      sync()
    })
    watch.observe(area)
    return () => {
      area.removeEventListener('scroll', moved)
      watch.disconnect()
    }
  })

  const markAt = (caret) => marks.find((m) => caret >= m.start && caret <= m.end)
  const spanOf = (m) => copy.querySelector(`[data-at="${m.start}"]`)

  function show(m) {
    const box = spanOf(m)?.getClientRects()[0]
    if (!box) return
    const base = layer.parentElement.getBoundingClientRect()
    const left = Math.max(-8, Math.min(box.left - base.left - 8, base.width - 212))
    active = 0
    open = { ...m, items: spell.suggest(m.word), left, top: box.bottom - base.top + 6 }
  }
  export function close() {
    open = null
  }

  /** A click in the textarea: on a marked word it opens the list. `busy`: another list is open there. */
  export function click(e, busy) {
    open = null
    if (!ready) return
    check(true)
    if (busy || area.selectionStart !== area.selectionEnd) return
    const m = markAt(area.selectionStart)
    if (!m) return
    // the caret also lands at a word's end from a click in the empty space after it
    const on = [...(spanOf(m)?.getClientRects() ?? [])].some((r) => e.clientX >= r.left - 2 && e.clientX <= r.right + 2 && e.clientY >= r.top - 2 && e.clientY <= r.bottom + 2)
    if (on) show(m)
  }
  /** The caret moved without typing: a word it has left can be marked. */
  export function moved() {
    if (held && (area.selectionStart < held.start || area.selectionStart > held.end)) check(true)
  }

  /** A key in the textarea. True when it was for the spelling list. */
  export function key(e) {
    if (e.key === '.' && (e.ctrlKey || e.metaKey)) {
      if (!ready) return false
      check(true)
      const m = markAt(area.selectionStart)
      if (!m) return false
      e.preventDefault()
      show(m)
      return true
    }
    if (!open) return false
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      active = (active + (e.key === 'ArrowDown' ? 1 : count - 1)) % count
    } else if ((e.key === 'Enter' || e.key === 'Tab') && !e.shiftKey && !e.altKey && !e.ctrlKey && !e.metaKey) {
      choose(active)
    } else if (e.key === 'Escape') {
      e.stopPropagation()
      open = null
    } else {
      if (!['Control', 'Shift', 'Alt', 'Meta'].includes(e.key)) open = null
      return false
    }
    e.preventDefault()
    return true
  }

  async function choose(i) {
    const o = open
    if (!o) return
    open = null
    if (i >= o.items.length) {
      if (i === o.items.length) spell.addWord(o.word)
      else spell.ignore(o.word)
      await tick()
      check(true)
    } else if (area.value.slice(o.start, o.end) === o.word) {
      const next = o.items[i]
      area.focus({ preventScroll: true })
      area.setSelectionRange(o.start, o.end)
      // execCommand, so that Ctrl+Z takes the replacement back
      if (!document.execCommand('insertText', false, next)) {
        area.setRangeText(next, o.start, o.end, 'end')
        area.dispatchEvent(new Event('input', { bubbles: true }))
      }
    }
  }
</script>

<div class="layer" bind:this={layer} aria-hidden="true">
  <div class="copy" bind:this={copy}>{#each parts as p}{#if p.at === undefined}{p.t}{:else}<span class="miss" data-at={p.at}>{p.t}</span>{/if}{/each}</div>
</div>

{#if open}
  <div class="float-list sp-menu" id="rq-sp" role="listbox" tabindex="-1" aria-label="Spelling of {open.word}" style="left:{open.left}px;top:{open.top}px"
    use:dismissable={close} onmousedown={(e) => e.preventDefault()}>
    {#if !open.items.length}<div class="none" role="presentation">No suggestions</div>{/if}
    {#each [...open.items, 'Add to dictionary', 'Ignore'] as label, i}
      {#if i === open.items.length}<div class="rule" role="presentation"></div>{/if}
      <button type="button" class="opt" class:on={i === active} class:act={i >= open.items.length} id="rq-sp-{i}" role="option" aria-selected={i === active} tabindex="-1"
        onmousemove={() => (active = i)} onclick={() => choose(i)}>{label}</button>
    {/each}
  </div>
{/if}

<style>
  /* the copy must wrap exactly as the textarea does: same font, size, line height and wrapping, no padding or border */
  .layer { position: absolute; left: 0; top: 0; overflow: hidden; pointer-events: none; user-select: none; }
  .copy { color: transparent; font: inherit; font-size: var(--fs-lg); line-height: 1.6; white-space: pre-wrap; overflow-wrap: break-word; }
  .miss { text-decoration: underline wavy var(--amber); text-decoration-thickness: 1px; text-underline-offset: 3px; text-decoration-skip-ink: none; }
  .sp-menu { width: 220px; }
  .opt { height: 32px; min-width: 0; padding: 0 10px; border-radius: var(--r-md); text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--fs-md); color: var(--text); }
  .opt.act { color: var(--text-soft); }
  .opt.on { background: var(--raised); color: var(--text); box-shadow: inset 0 0 0 1px var(--mint-line); }
  .rule { height: 1px; margin: 3px 6px; background: var(--line2); }
  .none { padding: 6px 10px; font-size: var(--fs-sm); color: var(--muted); }
</style>
