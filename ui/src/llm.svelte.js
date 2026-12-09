// Language models: the providers and how each is connected, the model in use, and the models of the connected providers.
// Shared by Settings and the model picker on the Plan page. Nothing here holds a key: a key is only ever sent to the app, never read back.
import { api } from './api.js'
import { toast, toastError } from './store.svelte.js'

export const llm = $state({
  providers: [], // each: id, label, blurb, built_in, connected, connection {method, detail, problem, ready ...}, methods [{kind, label, provider ...}]
  active: { provider: 'local', provider_label: 'Local', model: '', thinking: '', label: '', sends_off_pc: false, destination: 'this PC' },
  groups: [], // the models of every connected provider: each {id, label, models: [{id, name, thinking}], message, error}
  loaded: false,
  failed: false, // the list could not be loaded
  modelsLoaded: false,
})

function take(r) {
  llm.providers = r.providers
  llm.active = r.active
  llm.loaded = true
  llm.failed = false
}

export async function refreshLlm() {
  try {
    take(await api.llm())
  } catch {
    llm.failed = !llm.loaded
  }
}

/** The models of every connected provider (kept five minutes by the app; `refresh` asks the providers again). */
export async function loadModels(refresh = false) {
  try {
    const r = await api.llmModels(refresh)
    llm.groups = r.groups
    llm.active = r.active
    llm.modelsLoaded = true
  } catch {}
}

/** A change in the providers (connected, disconnected, signed in again): the list and the models are read again. */
export const refreshAll = () => Promise.all([refreshLlm(), loadModels(true)])

export const connectedProviders = () => llm.providers.filter((p) => p.connected)

/** The thinking control of a model: {levels, default} in the provider's own words, or null when it has none. */
export const thinkingOf = (provider, model) => llm.groups.find((g) => g.id === provider)?.models.find((m) => m.id === model)?.thinking ?? null

/** The model in use, as one short name for a button: "Local · qwen3", "OpenAI · gpt-5.2". */
export const activeName = () => (llm.active.model ? `${llm.active.provider_label} · ${llm.active.model}` : llm.active.provider_label)

/** The level in effect: the one chosen, else the provider's own default (which may be unknown: ''). */
export const levelInUse = (control, chosen) => (chosen && control?.levels.includes(chosen) ? chosen : control?.default || '')

export const levelLabel = (level) => (level === 'xhigh' ? 'XHigh' : level.charAt(0).toUpperCase() + level.slice(1))

/** Use this model of this provider, with this thinking level ('' = the provider's default). Applies at once. Returns true when it worked;
 * a refusal (planning is running, the provider's list changed) is said in a toast. */
export async function chooseModel(provider, model, level = '') {
  try {
    const r = await api.setActive(provider, model, level)
    llm.active = r.active
    toast(`Using ${r.active.label}`)
    return true
  } catch (e) {
    toastError(e) // a 409 is planning or a card build running: the message says when to switch
    return false
  }
}

/** Choose another thinking level for the model in use. */
export const chooseLevel = (level) => chooseModel(llm.active.provider, llm.active.model, level)
