<script>
  // The prompts of a job, one row per image, cut to two lines. A click on a cut prompt shows all of it; a click on a whole one,
  // or the pencil, edits it. Saving a change locks it; closing it unchanged saves nothing. The padlock locks a single prompt,
  // and a re-plan then keeps it word for word. A long job shows its first three prompts until you ask for all of them.
  // With `why` on, each prompt says why it reads as it does.
  import { tick } from 'svelte'
  import Icon from './Icon.svelte'
  import { autogrow, clamped } from './motion.js'
  import { isUnwritten } from './store.svelte.js'

  // onchange(prompts, locks): you edited a prompt. onlock(index, locked): you toggled one padlock.
  // prefix: the workflow's quality tags; a prompt holding nothing else is still to be written.
  let { prompts, locks, items = [], prefix = '', why = false, onchange, onlock } = $props()

  let editing = $state(-1)
  let draft = $state('')
  let original = '' // the prompt as it was when the editor opened
  let cut = $state({}) // index -> two lines don't hold the whole prompt
  let whole = $state({}) // index -> shown in full
  let root
  const flag = (i) => !!locks[i]

  const FIRST = 3
  const long = $derived(prompts.length > FIRST + 1) // hiding a single one would save nothing
  let all = $state(false)
  // a prompt still to be written is never tucked away (and stays shown once it is written)
  $effect(() => {
    if (prompts.some((p, i) => i >= FIRST && isUnwritten(p, prefix))) all = true
  })
  const rows = $derived(long && !all ? prompts.slice(0, FIRST) : prompts)
  async function showAll(e) {
    const button = e.currentTarget
    all = !all
    await tick()
    if (!all) button.scrollIntoView({ block: 'nearest' }) // the list above it got shorter
  }

  const HOW = { llm: 'chosen by the LLM', phrase: 'your request mentions it', meaning: 'close in meaning to your request', keyword: 'matches your request', slot: 'an open part of the picture' }
  // The tooltip of "From your wildcards": which lists the ideas came from and why.
  const listsNote = (ideas) => ['Ideas drawn from your wildcard lists that this prompt uses.',
    ...(ideas.lists ?? []).map((l) => `${l.list}: ${HOW[l.by] ?? l.by}${l.by === 'llm' && l.why ? ` (${l.why})` : ''}`)].join('\n')

  // The tag check's changes for one prompt, as one calm line: "`1old man` → `old man`, removed `solo`".
  const tagLine = (recs) => recs.map((r) => (r.from && r.to ? `\`${r.from}\` → \`${r.to}\`` : r.to ? `added \`${r.to}\`` : r.from ? `removed \`${r.from}\`` : r.why)).join(', ')
  const tagWhy = (recs) => recs.map((r) => r.why).filter(Boolean).join('\n')

  const hidden = (i) => cut[i] && !whole[i] && !isUnwritten(prompts[i], prefix) // there is more to read than is showing
  function startEdit(i) {
    editing = i
    draft = original = prompts[i]
  }
  function commit() {
    if (editing < 0) return
    const i = editing
    editing = -1
    if (draft === original || draft === prompts[i]) return // read, not changed: nothing is saved and no lock is set
    onchange(prompts.map((p, j) => (j === i ? draft : p)), prompts.map((_, j) => (j === i ? true : flag(j))))
  }
  /** Enter and Esc close the editor and leave the focus on the prompt (a click elsewhere keeps the focus where it went). */
  async function back(i) {
    await tick()
    root.querySelector(`[data-prompt="${i}"]`)?.focus()
  }
  const focusEnd = (node) => {
    node.focus()
    node.setSelectionRange(node.value.length, node.value.length)
  }
  function key(e) {
    const i = editing
    if (e.key === 'Escape') {
      e.preventDefault()
      editing = -1
      back(i)
    } else if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      commit()
      back(i)
    }
  }
</script>

<div class="prompts" bind:this={root}>
  {#each rows as text, i}
    <div class="p" class:locked={flag(i)} class:editing={editing === i}>
      <span class="n">{i + 1}</span>
      <div class="pb">
        {#if editing === i}
          <textarea rows="1" aria-label="Prompt {i + 1}" aria-describedby="prompt-keys" bind:value={draft} use:autogrow use:focusEnd onblur={commit} onkeydown={key}></textarea>
          <span class="keys" id="prompt-keys">Enter saves and locks · Esc cancels</span>
        {:else}
          <button class="t" class:blank={isUnwritten(text, prefix)} class:all={whole[i]} data-prompt={i} use:clamped={{ text, report: (v) => (cut[i] = v) }}
            aria-expanded={hidden(i) ? false : undefined} title={hidden(i) ? 'Show the whole prompt' : 'Edit this prompt'}
            onclick={() => (hidden(i) ? (whole[i] = true) : startEdit(i))}>{#if isUnwritten(text, prefix)}{#if text.trim()}<span class="pre">{text.trim()}</span>{' '}{/if}<span class="ph">Write a prompt</span>{:else}{text}{/if}</button>
          {#if whole[i]}<button class="text-btn" onclick={() => { whole[i] = false; back(i) }}>Show less</button>{/if}
        {/if}
        {#if why}
          {#if items[i]?.reason}<span class="r">{items[i].reason}</span>{/if}
          {#if items[i]?.tagcheck?.length}<span class="tagcheck-line" title={tagWhy(items[i].tagcheck)}><Icon name="check" />Tag check: {tagLine(items[i].tagcheck)}</span>{/if}
          {#if items[i]?.ideas?.used?.length}<span class="wc-from" title={listsNote(items[i].ideas)}><Icon name="book" />From your wildcards: {items[i].ideas.used.join(', ')}</span>{/if}
        {/if}
      </div>
      <span class="pa">
        <button class="editbtn" onclick={() => startEdit(i)} disabled={editing === i} title="Edit this prompt" aria-label="Edit prompt {i + 1}"><Icon name="pencil" /></button>
        <button class="lockbtn" onmousedown={(e) => e.preventDefault()} onclick={() => onlock(i, !flag(i))} aria-pressed={flag(i)}
          title={flag(i) ? 'Locked: a re-plan keeps this prompt as it is. Click to unlock.' : 'Lock this prompt so a re-plan keeps it as it is.'}
          aria-label="{flag(i) ? 'Unlock' : 'Lock'} prompt {i + 1}"><Icon name={flag(i) ? 'lock' : 'unlock'} /></button>
      </span>
    </div>
  {/each}
  {#if long}
    <button class="disclose all" aria-expanded={all} onclick={showAll}><Icon name="chevright" />{all ? `Show the first ${FIRST}` : `Show all ${prompts.length}`}</button>
  {/if}
</div>

<style>
  .all { margin-left: 28px; } /* in line with the prompts' text */
  .wc-from { display: flex; align-items: flex-start; gap: 6px; color: var(--muted); font-size: var(--fs-sm); line-height: 1.4; }
  .tagcheck-line { display: flex; align-items: flex-start; gap: 6px; color: var(--muted); font-size: var(--fs-sm); line-height: 1.4; overflow-wrap: anywhere; }
  .tagcheck-line :global(svg.i) { width: 12px; height: 12px; margin-top: 2.5px; flex: none; }
  .wc-from :global(svg.i) { width: 12px; height: 12px; margin-top: 2.5px; flex: none; }
</style>
