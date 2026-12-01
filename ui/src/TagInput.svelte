<script>
  // A list of short tags edited in one box: Enter or a comma adds what was typed, the button on a tag takes it off, and tags
  // used elsewhere can be offered under the box. The list belongs to the caller: onadd(list) and onremove(tag) change it
  // (either may return a promise).
  import Icon from './Icon.svelte'

  // all: tags to offer. off: nothing to tag yet. busy: a change is being saved.
  // mine: your own tags on LoRAs: mint, lower case, one space between words.
  // draft: the list is saved later with its form, so leaving the box adds what was typed, and Backspace on an empty box takes
  // the last tag off.
  let { tags = [], onadd, onremove, all = [], label = 'Tags', placeholder = 'Add a tag, press Enter', id, invalid = false, busy = false,
    off = false, mine = false, draft = false } = $props()

  let text = $state('')
  let box
  const clean = (t) => (mine ? t.replace(/\s+/g, ' ').trim().toLowerCase() : t.trim())
  const offered = $derived.by(() => {
    const typed = clean(text).toLowerCase()
    return all.filter((t) => !tags.includes(t) && (!typed || t.includes(typed))).slice(0, 8)
  })

  async function add(raw) {
    let list = [...new Set(raw.split(',').map(clean).filter(Boolean))]
    if (draft) list = list.filter((t) => !tags.includes(t))
    text = ''
    if (list.length) await onadd(list)
  }
  function key(e) {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault()
      add(text)
    } else if (draft && e.key === 'Backspace' && !text && tags.length) onremove(tags.at(-1))
  }
  function paste(e) {
    const pasted = e.clipboardData.getData('text')
    if (!pasted.includes(',')) return
    e.preventDefault()
    add(text + pasted)
  }
  function remove(e, tag) {
    e.stopPropagation()
    box.focus() // the button goes with its tag
    onremove(tag)
  }
</script>

<div class="tag-input" class:mine>
  <!-- a click beside the tags goes to the box: a shortcut for the pointer only -->
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="tags" class:invalid class:off onclick={() => box.focus()}>
    {#each tags as tag (tag)}
      <span class="tag"><span>{tag}</span><button type="button" class="x" aria-label="Remove tag {tag}" disabled={busy || off} onclick={(e) => remove(e, tag)}><Icon name="x" /></button></span>
    {/each}
    <input bind:this={box} bind:value={text} {id} {placeholder} aria-label={label} maxlength={mine ? 80 : undefined} autocomplete="off" spellcheck="false" disabled={off}
      onkeydown={key} onpaste={paste} onblur={() => draft && add(text)} />
  </div>
  {#if offered.length}
    <ul class="offered" aria-label="Tags already in use">
      {#each offered as t (t)}
        <li><button type="button" class="offer" aria-label="Add tag {t}" disabled={busy || off} onclick={() => add(t)}><Icon name="plus" /><span>{t}</span></button></li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .tag-input { display: grid; gap: 8px; min-width: 0; width: 100%; }
  .tags { display: flex; flex-wrap: wrap; gap: 6px; padding: 5px; min-height: 36px; background: var(--bg); border: 1px solid var(--line2); border-radius: var(--r-md); cursor: text; transition: border-color 0.2s var(--ease), box-shadow 0.2s var(--ease); }
  .tags:focus-within { border-color: var(--mint-line); box-shadow: 0 0 0 3px var(--mint-dim); }
  .tags.invalid { border-color: var(--red-line); }
  .tags.off { opacity: 0.45; cursor: default; }
  .tag { height: 24px; max-width: 100%; padding: 0 1px 0 8px; border-radius: var(--r-sm); background: var(--raised); border: 1px solid transparent; display: inline-flex; align-items: center; gap: 2px; font-size: var(--fs-sm); color: var(--text-soft); }
  .tag > span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mine .tag { background: var(--mint-dim); border-color: var(--mint-line); color: var(--text); }
  .x { position: relative; flex: none; width: 20px; height: 20px; border-radius: var(--r-xs); color: var(--muted); display: grid; place-items: center; transition: color 0.2s var(--ease), background 0.2s var(--ease); }
  .x::after { content: ''; position: absolute; inset: -2px; } /* a 24px target */
  .x:hover:not(:disabled) { color: var(--text); background: var(--hover); }
  .x :global(svg.i) { width: 12px; height: 12px; }
  input { flex: 1; min-width: 110px; height: 24px; background: none; border: 0; outline: none; color: var(--text); font: inherit; font-size: var(--fs-md); padding: 0 4px; }
  input::placeholder { color: var(--faint); }
  input:disabled { cursor: default; }
  .offered { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .offered li { min-width: 0; }
  .offer { height: 24px; max-width: 100%; padding: 0 8px 0 6px; border-radius: var(--r-sm); border: 1px dashed var(--line2); color: var(--muted); font-size: var(--fs-sm); display: inline-flex; align-items: center; gap: 4px; transition: color 0.2s var(--ease), border-color 0.2s var(--ease); }
  .offer > span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .offer :global(svg.i) { width: 12px; height: 12px; }
  .offer:hover:not(:disabled) { color: var(--text); border-color: var(--mint-line); }
  .offer:disabled { opacity: 0.45; }
</style>
