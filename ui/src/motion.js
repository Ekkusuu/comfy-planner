// The sample's easing as a JS function (for Svelte transitions) plus small DOM actions.
function bezier(x1, y1, x2, y2) {
  const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx
  const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by
  const X = (t) => ((ax * t + bx) * t + cx) * t
  const Y = (t) => ((ay * t + by) * t + cy) * t
  const dX = (t) => (3 * ax * t + 2 * bx) * t + cx
  return (x) => {
    let t = x
    for (let i = 0; i < 8; i++) {
      const err = X(t) - x
      if (Math.abs(err) < 1e-5) break
      const d = dX(t)
      if (Math.abs(d) < 1e-6) break
      t -= err / d
    }
    return Y(Math.min(Math.max(t, 0), 1))
  }
}
export const ease = bezier(0.16, 1, 0.3, 1)

const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches

/** Opacity + small translate/scale; used by popovers, menus, toasts, overlays. */
export function pop(node, { duration = 240, y = -4, scale = 0.97 } = {}) {
  return {
    duration: reduced() ? 0 : duration,
    easing: ease,
    css: (t) => `opacity:${t};transform:translateY(${(1 - t) * y}px) scale(${scale + (1 - scale) * t})`,
  }
}
export function fade(node, { duration = 200 } = {}) {
  return { duration: reduced() ? 0 : duration, easing: ease, css: (t) => `opacity:${t}` }
}
/** Leave animation for a list item: fade and collapse. */
export function leave(node, { duration = 320 } = {}) {
  const h = node.getBoundingClientRect().height
  return {
    duration: reduced() ? 0 : duration,
    easing: ease,
    css: (t) => `opacity:${t};transform:translateY(${(1 - t) * -6}px);height:${h * t}px;margin-top:0;overflow:hidden;`,
  }
}

/** Leave animation for a flex tile: shrink its width to nothing so the neighbours close the gap. */
export function collapse(node, { duration = 380, gap = 8 } = {}) {
  const { flexGrow, flexBasis } = getComputedStyle(node)
  const grow = parseFloat(flexGrow), basis = parseFloat(flexBasis)
  return {
    duration: reduced() ? 0 : duration,
    easing: ease,
    css: (t) => `opacity:${t};transform:scale(${0.92 + 0.08 * t});flex-grow:${grow * t};flex-basis:${basis * t}px;margin-right:${-gap * (1 - t)}px;pointer-events:none;`,
  }
}

/** Run `fn` when a pointer goes down outside `node`, or Escape is pressed inside it. With `fn` null nothing is dismissed
 *  and Escape goes on to whoever else wants it (a closed menu inside an overlay). */
export function dismissable(node, fn) {
  const down = (e) => {
    if (!node.contains(e.target)) fn?.(e)
  }
  const key = (e) => {
    if (e.key === 'Escape' && fn) {
      e.stopPropagation()
      fn(e)
    }
  }
  addEventListener('pointerdown', down, true)
  node.addEventListener('keydown', key)
  return {
    update(next) { fn = next },
    destroy() {
      removeEventListener('pointerdown', down, true)
      node.removeEventListener('keydown', key)
    },
  }
}

/** Report whether a line-clamped element is cutting its text off, now and whenever its size or text changes:
 *  use:clamped={{ text, report: (cut) => … }} */
export function clamped(node, param) {
  const measure = () => param.report(node.scrollHeight > node.clientHeight + 1)
  const ro = new ResizeObserver(measure)
  ro.observe(node) // fires once at the start too
  return {
    update(next) { param = next; measure() },
    destroy: () => ro.disconnect(),
  }
}

/** Scroll an element that is not wholly in view (or sits behind a sticky head: see its scroll margin) so that it starts at
 *  the top. */
export function intoView(node) {
  const { top, bottom } = node.getBoundingClientRect()
  const clear = parseFloat(getComputedStyle(node).scrollMarginTop) || 0
  if (top < clear || bottom > innerHeight) node.scrollIntoView({ block: 'start', behavior: reduced() ? 'auto' : 'smooth' })
}

/** Play the .arrive entrance of an element again. */
export function arriveAgain(node) {
  node.classList.remove('arrive')
  node.style.animationDelay = '120ms'
  void node.offsetWidth // the browser has to see it without the class before the animation restarts
  node.classList.add('arrive')
}

/** Call `load` when the element comes within a screen of the bottom of the window (also if it is there already). */
export function nearEnd(node, load) {
  const io = new IntersectionObserver((seen) => seen.some((e) => e.isIntersecting) && load(), { rootMargin: '0px 0px 800px' })
  io.observe(node)
  return { destroy: () => io.disconnect() }
}

/** Give an element the focus when it appears: the safe answer of a question that just opened. */
export const takeFocus = (node) => node.focus({ preventScroll: true })

/** Textarea that grows with its content. */
export function autogrow(node) {
  const fit = () => {
    node.style.height = '0px'
    node.style.height = node.scrollHeight + 'px'
  }
  node.addEventListener('input', fit)
  fit()
  requestAnimationFrame(fit)
  let w = node.clientWidth
  const ro = new ResizeObserver(() => {
    if (node.clientWidth !== w) { w = node.clientWidth; fit() }   // refit on width change (window resize, details opening)
  })
  ro.observe(node)
  return { destroy: () => { node.removeEventListener('input', fit); ro.disconnect() } }
}
