// Spelling for the request box: which words are misspelled and what they could be. No Svelte, no page access.
// The checker and its dictionary are loaded on demand (spellData.js), once per session.
import { scan } from './mentions.js'

const KEY = 'spell.words' // the words you added to the dictionary
const MOST = 5 // suggestions offered
const LONGEST = 32 // a longer word gets none: working them out would stall the window

// words of image prompting that the English dictionary does not have
const EXTRA = new Set('backlit bokeh chibi comfyui lora loras mecha nsfw photorealism photorealistic pixelart upscaled upscaler upscaling'.split(' '))

const TOKENS = [/__[^_\s][^\n]*?__/g, /\{[^{}]*\|[^{}]*\}/g] // wildcard syntax, as the planner reads it
const ADDRESS = /\\|:\/\/|^\W*www\.|[\p{L}\p{N}_]\.[\p{L}\p{N}_]{2}/u // a link, a path or a file name
const AT = /(?<![\p{L}\p{N}_@])@+[^\s,;:()[\]{}|]*/gu // a LoRA mention, or an artist or style tag
const CHUNK = /[\p{L}\p{M}\p{N}_'’-]+/gu
const WORD = /\p{L}[\p{L}\p{M}]*(?:['’-]\p{L}[\p{L}\p{M}]*)*/gu
const GOES_ON = /[\p{L}\p{M}\p{N}_'’-]/u

let checker = null
let loading
let mine = null
let vocabulary = new Set()
const ignored = new Set()
const looked = new Map() // word -> what the dictionary said
const offered = new Map() // word -> suggestions

const straight = (word) => word.replace(/’/g, "'")
const plain = (word) => straight(word).toLowerCase()

/** Fetch the checker and the dictionary. `read` imports a module whose default export builds the checker. */
export function load(read = () => import('./spellData.js')) {
  loading ??= read()
    .then(async (m) => { checker = await m.default() })
    .catch((e) => {
      loading = undefined // the next focus tries again
      throw e
    })
  return loading
}

function added() {
  if (!mine) {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY))
      mine = new Set(Array.isArray(saved) ? saved.filter((w) => typeof w === 'string') : [])
    } catch {
      mine = new Set()
    }
  }
  return mine
}
export function addWord(word) {
  added().add(plain(word))
  try {
    localStorage.setItem(KEY, JSON.stringify([...mine]))
  } catch {}
}
export const ignore = (word) => void ignored.add(plain(word))

/** The names the app knows (LoRA files, trigger words, wildcard lists): none of their words is a mistake. */
export function setVocabulary(names) {
  const words = new Set()
  for (const name of names) {
    for (const text of [name, name.replace(/(\p{Ll})(\p{Lu})/gu, '$1 $2')]) { // InkWash also gives ink and wash
      for (const [word] of text.matchAll(WORD)) {
        words.add(plain(word))
        for (const part of word.split('-')) words.add(plain(part))
      }
    }
  }
  vocabulary = words
}

function good(word) {
  const low = plain(word)
  const bare = low.replace(/'s$/, '')
  if ([low, bare].some((w) => EXTRA.has(w) || vocabulary.has(w) || ignored.has(w) || added().has(w))) return true
  const asWritten = straight(word)
  let ok = looked.get(asWritten)
  // the dictionary has cafe but not café
  if (ok === undefined) looked.set(asWritten, (ok = checker.correct(asWritten) || checker.correct(asWritten.normalize('NFD').replace(/\p{M}/gu, ''))))
  return ok
}
// golden-hour and rim-light are right when their parts are
const right = (word) => good(word) || (word.includes('-') && word.split('-').every((part) => part.length <= 2 || good(part)))

const blank = (s) => ' '.repeat(s.length)

/** The text with everything that is not prose turned into spaces, so that positions stay the same. */
function prose(text, keys) {
  for (const m of scan(text, keys).reverse()) text = text.slice(0, m.start) + ' '.repeat(m.end - m.start) + text.slice(m.end)
  for (const token of TOKENS) {
    let before
    do {
      before = text
      text = text.replace(token, blank) // again for {a|{b|c}}
    } while (text !== before)
  }
  return text.replace(/\S+/g, (chunk) => (ADDRESS.test(chunk) ? blank(chunk) : chunk)).replace(AT, blank)
}

/** [{ start, end, word }] of the misspelled words, in order. `keys` are LoRA file names. Empty until loaded. */
export function misspelled(text, keys = []) {
  if (!checker) return []
  const found = []
  for (const chunk of prose(text ?? '', keys).matchAll(CHUNK)) {
    if (/[\p{N}_]/u.test(chunk[0])) continue // 1girl, long_hair
    for (const m of chunk[0].matchAll(WORD)) {
      const word = m[0]
      if (word.replace(/[^\p{L}]/gu, '').length <= 2) continue
      if (word === word.toUpperCase() || /^\p{Lu}{2,}s$/u.test(word)) continue // DSLR, LEDs
      if (/[^\p{Script=Latin}\p{M}'’-]/u.test(word)) continue // not something an English dictionary can judge
      if (right(word)) continue
      const start = chunk.index + m.index
      found.push({ start, end: start + word.length, word })
    }
  }
  return found
}

function nearest(word) {
  const found = checker.suggest(word)
  if (found.length || !word.includes('-')) return found
  const parts = word.split('-')
  const wrong = parts.findIndex((part) => part.length > 2 && !good(part))
  return wrong < 0 ? [] : checker.suggest(parts[wrong]).map((s) => parts.with(wrong, s).join('-'))
}

/** Up to five replacements, best first, in the word's own capitalisation. */
export function suggest(word) {
  if (!checker || word.length > LONGEST) return []
  let out = offered.get(word)
  if (!out) {
    const first = word[0].toLowerCase()
    const capital = /^\p{Lu}/u.test(word)
    const other = (s) => (s[0].toLowerCase() === first ? 0 : 1) // the first letter is rarely the wrong one
    out = nearest(straight(word))
      .sort((a, b) => other(a) - other(b))
      .map((s) => (capital ? s[0].toUpperCase() + s.slice(1) : s))
      .map((s) => (word.includes('’') ? s.replace(/'/g, '’') : s))
    out = [...new Set(out)].slice(0, MOST)
    offered.set(word, out)
  }
  return out
}

/** After an edit from `from` to `to`: the marks that still hold, moved to where their words are now. */
export function carry(marks, from, to) {
  if (!marks.length || from === to) return marks
  const most = Math.min(from.length, to.length)
  let head = 0
  while (head < most && from[head] === to[head]) head++
  let tail = 0
  while (tail < most - head && from[from.length - 1 - tail] === to[to.length - 1 - tail]) tail++
  const moved = to.length - from.length
  const alone = (i) => i < 0 || i >= to.length || !GOES_ON.test(to[i])
  const kept = []
  for (const m of marks) {
    if (m.end <= head && alone(m.end)) kept.push(m)
    else if (m.start >= from.length - tail && alone(m.start + moved - 1)) kept.push({ ...m, start: m.start + moved, end: m.end + moved })
  }
  return kept
}
