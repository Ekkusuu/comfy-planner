// One modal behaviour for the side sheets, the image viewer and the delete dialog: put use:modal on the overlay's outer
// element. While it is open the rest of the app is inert and the page can't scroll, Tab stays inside, Escape reaches the
// top overlay only, and closing hands focus back to what opened it. Overlays stack (a delete dialog over a sheet).
// The element marked data-focus takes the focus on opening; regions marked data-modal-keep (the toasts) stay usable.

const stack = [] // open overlays, the last one on top
let frozen = [] // the elements made inert here (ones that already were are left alone)

const FOCUSABLE = 'a[href], button, input, select, textarea, summary, [tabindex]'
const tabbable = (root) =>
  [...root.querySelectorAll(FOCUSABLE)].filter(
    (el) => el.tabIndex >= 0 && !el.disabled && !el.closest('[inert]') && el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden',
  )

/** Make everything beside the top overlay inert (walking up from it to the body), and lock the page's scroll. */
function freeze() {
  for (const el of frozen) el.inert = false
  frozen = []
  const top = stack.at(-1)
  document.documentElement.classList.toggle('modal-open', !!top)
  for (let el = top?.node; el && el !== document.body; el = el.parentElement) {
    for (const other of el.parentElement?.children ?? []) {
      if (other === el || other.inert || other.hasAttribute('data-modal-keep')) continue
      other.inert = true
      frozen.push(other)
    }
  }
}

// Registered when the app loads, so it runs before the pages' own window handlers and can keep Escape from reaching them.
// Anything inside an overlay that handles Escape itself (a popover, an info bubble) stops the event before it gets here.
addEventListener('keydown', (e) => {
  const top = stack.at(-1)
  if (!top) return
  if (e.key === 'Escape' && !e.defaultPrevented) {
    e.preventDefault()
    e.stopImmediatePropagation()
    top.options.onescape?.(e)
  } else if (e.key === 'Tab') {
    const list = [top.node, ...document.querySelectorAll('[data-modal-keep]')].flatMap(tabbable)
    const at = document.activeElement
    const wrap = e.shiftKey ? (at === list[0] || at === document.body ? list.at(-1) : null) : at === list.at(-1) ? list[0] : null
    if (!wrap) return
    e.preventDefault()
    wrap.focus()
  }
})

/** options: { onescape(event) } */
export function modal(node, options = {}) {
  const entry = { node, options, opener: document.activeElement }

  function take() {
    if (stack.includes(entry)) return
    stack.push(entry)
    freeze()
  }
  // Runs when the closing transition starts, not when it ends: the page must be usable again at once.
  function release() {
    const i = stack.indexOf(entry)
    if (i < 0) return
    const onTop = i === stack.length - 1
    const held = node.contains(document.activeElement) || document.activeElement === document.body
    if (!onTop && node.contains(stack[i + 1].opener)) stack[i + 1].opener = entry.opener
    stack.splice(i, 1)
    freeze()
    if (onTop && held && entry.opener?.isConnected) entry.opener.focus({ preventScroll: true })
  }

  take()
  node.querySelector('[data-focus]')?.focus({ preventScroll: true })
  node.addEventListener('outrostart', release)
  node.addEventListener('introstart', take)
  return {
    update(next) { entry.options = next },
    destroy() {
      release()
      node.removeEventListener('outrostart', release)
      node.removeEventListener('introstart', take)
    },
  }
}
