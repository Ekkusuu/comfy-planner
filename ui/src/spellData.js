// The spelling checker and the US English dictionary: a chunk and a file of their own, fetched only when spell.js asks.
// The files are named by path because dictionary-en exports only a loader that reads them from disk.
import NSpell from 'nspell'
import affUrl from '../node_modules/dictionary-en/index.aff?url'
import dicUrl from '../node_modules/dictionary-en/index.dic?url'

async function read(url) {
  const res = await fetch(url)
  if (!res.ok) throw new Error(`${url}: ${res.status}`)
  return res.text()
}

export default async () => new NSpell(...(await Promise.all([read(affUrl), read(dicUrl)])))
