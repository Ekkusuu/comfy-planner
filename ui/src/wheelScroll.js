// Svelte action: turn the vertical mouse wheel into smooth horizontal scrolling on a row.
// The wheel moves the row while it can move that way; once it has come to rest at that end, the wheel scrolls the page
// again. A row with nothing to scroll leaves the wheel to the page, and trackpad sideways gestures, shift+wheel and
// pinch-zoom are left to the browser.
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches

export function wheelScroll(node) {
  let target = 0 // where the glide is heading
  let pos = 0 // where it is now (fractional, node.scrollLeft rounds)
  let raf = 0
  let last = 0
  let idle
  const snap = node.style.scrollSnapType

  const max = () => node.scrollWidth - node.clientWidth

  function stop() {
    cancelAnimationFrame(raf)
    raf = 0
    clearTimeout(idle)
    node.style.scrollSnapType = snap // hands control back, so the browser settles on a tile
  }
  function frame(now) {
    // exponential glide, same feel at 60 and 144 Hz
    pos += (target - pos) * (1 - Math.exp(-(now - last) / 80))
    last = now
    if (Math.abs(target - pos) < 0.5) pos = target
    node.scrollLeft = pos
    if (pos === target) {
      raf = 0
      idle = setTimeout(stop, 120) // snap stays off while wheel notches keep arriving
    } else raf = requestAnimationFrame(frame)
  }

  function wheel(e) {
    if (e.ctrlKey || e.shiftKey || e.deltaY === 0 || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return
    const room = max()
    if (room <= 0) return
    const gliding = raf !== 0
    if (!gliding) target = pos = node.scrollLeft
    const dir = Math.sign(e.deltaY)
    // at the end that way: the page takes the wheel, except while the row is still gliding there
    if (dir > 0 ? target >= room - 1 : target <= 1) {
      if (gliding) e.preventDefault()
      return
    }
    e.preventDefault()
    const px = e.deltaMode === 1 ? e.deltaY * 40 : e.deltaMode === 2 ? e.deltaY * node.clientWidth : e.deltaY
    target = Math.min(Math.max(target + px, 0), room)
    if (reduced()) {
      node.scrollLeft = target
      return
    }
    clearTimeout(idle)
    node.style.scrollSnapType = 'none'
    if (!raf) {
      last = performance.now()
      raf = requestAnimationFrame(frame)
    }
  }
  // dragging the scrollbar, touch, keys and any other scroll source cancel the glide
  const cancel = () => raf && stop()

  node.addEventListener('wheel', wheel, { passive: false })
  node.addEventListener('pointerdown', cancel)
  node.addEventListener('touchstart', cancel, { passive: true })
  node.addEventListener('keydown', cancel)
  return {
    destroy() {
      stop()
      node.removeEventListener('wheel', wheel)
      node.removeEventListener('pointerdown', cancel)
      node.removeEventListener('touchstart', cancel)
      node.removeEventListener('keydown', cancel)
    },
  }
}
