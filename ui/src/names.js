// How a workflow or a LoRA is called on screen, the same on every page. Display only: ids, keys and file names stay as they are,
// and the full name belongs in the tooltip.
import { stem } from './mentions.js'

const FILE = /\.(safetensors|ckpt|pt)$/i
const OPENS_WITH_FILE = /^\S*(\.(safetensors|ckpt|pt|gguf|txt|json)\b|_)/i

/** A reason or a note written as a sentence: a capital first letter, unless it opens with a file name, which keeps its own. */
/** A LoRA's kind as it reads on screen (the card keeps the lower-case word). */
export const kindLabel = (kind) => (kind ? kind[0].toUpperCase() + kind.slice(1) : '')
export const sentence = (text) => (!text || OPENS_WITH_FILE.test(text) ? text : text[0].toUpperCase() + text.slice(1))

/** A workflow title or a LoRA file name as a person reads it: { name, variant, label }.
 *  "Anima Turbo - T2I + hires" and "Cabin (low memory)" give a name and the variant that tells it apart; `label` holds both for
 *  places with one line. A LoRA file loses its folder and extension, and its underscores and dashes read as spaces. */
export function displayName(raw) {
  const text = String(raw ?? '')
  if (FILE.test(text)) {
    const name = stem(text).replace(/[-_]+/g, ' ')
    return { name, variant: '', label: name }
  }
  let t = text.replace(/(\d)_(\d)/g, '$1.$2').replace(/_/g, ' ').replace(/\s+/g, ' ').trim()
  if (t === t.toLowerCase()) t = t.charAt(0).toUpperCase() + t.slice(1) // file-name style titles
  const split = t.match(/^(.+?)\s+[-–—]\s+(.+)$/) ?? t.match(/^(.+?)\s+\((.+)\)$/)
  const [name, variant] = split ? [split[1], split[2]] : [t, '']
  return { name, variant, label: variant ? `${name} · ${variant}` : name }
}
