// Language model profiles: the list, the active one, and switching. Shared by Settings and the switcher on the Plan page.
// The profiles come from /api/llm/profiles. They hold no secrets: a key is only ever sent to the app, never read back.
import { api } from './api.js'
import { live, toast, toastError } from './store.svelte.js'

export const llm = $state({
  profiles: [], // each: id, name, provider, provider_label, kind (local | api_key | login), model, thinking, thinking_levels, key / login, ready ...
  active: 'local',
  sendsOff: false, // the active profile sends requests off this PC
  providers: [], // what a profile can be (for the add form)
  loaded: false,
  failed: false, // the list could not be loaded
})

export async function refreshLlm() {
  try {
    const r = await api.llmProfiles()
    llm.profiles = r.profiles
    llm.active = r.active
    llm.sendsOff = r.sends_off_pc
    llm.loaded = true
    llm.failed = false
  } catch {
    llm.failed = !llm.loaded
  }
}
export async function loadProviders() {
  if (llm.providers.length) return
  try {
    llm.providers = await api.llmProviders()
  } catch {}
}
export const activeProfile = () => llm.profiles.find((p) => p.id === llm.active)

/** The provider's name without its fine print: "ChatGPT subscription", "Custom". */
export const providerName = (p) => p.provider_label.replace(/\s*\(.*\)$/, '')

/** Where requests go, as one short name: the provider without its fine print, or the host of a custom address. */
export function destination(p) {
  if (p.provider === 'custom') {
    try {
      return new URL(p.base_url).host
    } catch {
      return p.name
    }
  }
  return providerName(p)
}

/** What the profile's row says about it: a word, and whether it needs the user to act (amber). */
export function stateOf(p) {
  if (p.kind === 'local') return p.ready ? { word: 'Ready' } : { word: 'Model missing', warn: true }
  if (p.kind === 'login' && !p.login?.signed_in) return { word: p.login?.needs_login ? 'Login expired' : 'Sign in needed', warn: true }
  if (p.kind === 'api_key' && p.provider !== 'custom' && p.key?.source === 'none') return { word: 'Needs key', warn: true }
  if (!p.model) return { word: 'Choose a model', warn: true }
  return p.ready ? { word: 'Ready' } : { word: 'Needs setup', warn: true }
}

/** Make this profile the active one. Applies at once. Returns true when it worked; a refusal (planning is running) is said. */
export async function switchProfile(id) {
  try {
    const r = await api.setActive(id)
    llm.active = r.active
    llm.sendsOff = r.sends_off_pc
    live.config = { ...live.config, llm_active: r.active, llm_sends_data_off_pc: r.sends_off_pc }
    refreshLlm()
    toast(`Using ${r.profile.name}`)
    return true
  } catch (e) {
    toastError(e) // a 409 is planning or a card build running: the message says when to switch
    return false
  }
}

// ----- thinking levels -----
export const LEVELS = ['off', 'low', 'medium', 'high']
export const levelLabel = (level) => level.charAt(0).toUpperCase() + level.slice(1)
/** The level a model can do that is nearest to the one asked for (the same rule the app applies when it calls). */
export function nearest(levels, level) {
  if (levels.includes(level)) return level
  const i = LEVELS.indexOf(level)
  return [...levels].sort((a, b) => Math.abs(LEVELS.indexOf(a) - i) - Math.abs(LEVELS.indexOf(b) - i) || LEVELS.indexOf(a) - LEVELS.indexOf(b))[0] ?? level
}
