<script>
  import Icon from '../Icon.svelte'

  const steps = [
    { n: 1, icon: 'library', name: 'Library', route: 'library', lead: 'Teach the app what you have.',
      lines: ['Import workflows you built in ComfyUI.', 'The LLM writes a card for each workflow and each LoRA.', 'You check the cards and approve the ones you trust.'] },
    { n: 2, icon: 'plan', name: 'Plan', route: 'plan', lead: 'Decide what to make.',
      lines: ['Choose the workflow, describe what you want and press Plan (Ctrl+Enter).', 'The LLM makes the jobs on your workflow: LoRAs, settings and a different prompt per image, with its reasons.', 'Change anything, lock what you like, Re-plan the rest. Or add a job by hand.'] },
    { n: 3, icon: 'queue', name: 'Queue', route: 'queue', lead: 'ComfyUI draws.',
      lines: ['Jobs run one at a time, in order.', 'Reorder or cancel them, pause the queue, retry the ones that failed.', 'The running job shows its picture as it forms.'] },
    { n: 4, icon: 'gallery', name: 'Gallery', route: 'gallery', lead: 'Keep it and reuse it.',
      lines: ['Every image keeps its full recipe.', 'Search your images and mark favourites.', 'Reuse a recipe as a new job, pick a cover for its workflow, or delete what you don’t want.'] },
  ]

  // The rest, folded: a short account and one example each.
  const topics = [
    { title: 'Writing a request',
      text: [
        'You choose the workflow; the LLM never does. It splits your request into jobs on that workflow, picks LoRAs and settings from your approved cards, writes a different prompt for each image and says why. Change a value and it locks; Re-plan redoes everything you did not lock. Run sends the finished jobs to the queue.',
      ],
      example: 'four moody portraits in the rain' },
    { title: 'Many images at once',
      text: [
        'Ask for as many images as you like, up to the limit in Settings (200 by default). Each one gets its own idea, LoRAs, prompt and settings, as if it were its own job. They are planned one after another, about 15 to 20 seconds each, and you can stop and keep what is done.',
        'A request that gives two or more images is a batch: one card on Plan, one row in the Queue and one folder in the Gallery.',
      ],
      example: '100 unique cyberpunk scenes' },
    { title: 'Separate parts and shared rules',
      text: [
        'Put --- between things that must not mix: each part is planned as a request of its own. Three or more hyphens with a space on both sides count; hyphens inside words or wildcard tokens do not.',
        'What applies to every part goes first and ends with ===. Every job gets it as a demand it has to keep.',
      ],
      example: 'for all the images use the ink LoRA === a knight --- a cabin --- 5 dragons' },
    { title: 'Choosing LoRAs',
      text: [
        'Type @ and pick a LoRA from the list: it is always used, at its recommended weight, on the images that text applies to. Anything else after an @, like an artist tag, is left alone.',
        'You can also say it in words. “Use @JADE” and “without @JADE” are different things. “You can use the other LoRAs as you wish” lets the planner add the ones that fit each picture and say why it passed on the others; “no LoRAs” means none. If a name matches nothing or several LoRAs, or none fits, the card says so; the planner never guesses. When your request lists several, the plan’s message and the first card say which were used and why the others were not (ruled out, card not approved, over the image limit).',
      ],
      example: '3 images per style lora, skip mixed styles' },
    { title: 'Scenes, wildcards and variety',
      text: [
        'Before the prompts, the planner writes a scene plan for each job: people, clothing, pose, action, expression, camera angle, gaze, place, light and mood, the concrete words you used, and a content rating. That is how “surprise me” or “very complex” becomes things an image model can draw.',
        'For the parts you left open it offers random ideas from your wildcard lists, and a fresh pick of tags each run, so the same vague request gives different pictures. What you wrote is never replaced. A request for nsfw images is planned as adult scenes from the first description on. “A different angle each time” gives every image its own entry from your camera wildcard lists, never repeated in the batch while others are left.',
      ],
      example: 'six pictures of a lighthouse, a different angle each time' },
    { title: 'Tags the planner checks',
      text: [
        'On tag workflows (Anima) the LLM is shown real Danbooru tags for each part of the scene plan, and the app then checks what it wrote against a local tag list. A phrase becomes real tags when all of it can be covered, your concrete words are added back, a very complex request gets at least 35 content tags, and the rating tag is written into the prompt. What you typed is left as typed. Changes that matter, and the scene plan with its rating, show under “Why these prompts” on the job.',
        'For a vague word such as “cozy”, “intricate” or “rainy”, the app searches the tag library and your wildcard lists by meaning and offers the real tags that come out; the optional reranking model orders the best matches more carefully. A cautious check, on by default, removes one of two alternative tags for the same thing (such as blue eyes and brown eyes) in a picture of one person. It catches few cases and does nothing without co-occurrence counts you download and build yourself.',
        'config/concepts.toml is a small file you can edit. It holds no tag lists: only the words that set the least rating a request asks for (with the words that raise it a level), the cute appearance words left out at the nsfw and explicit ratings, and the ending that marks a light tag.',
      ],
      example: '1old man → old man · 3 friends → 3girls, multiple girls' },
    { title: 'Stressing something',
      text: [
        'On the Anima workflows the LLM can stress a thing, sparingly: at most three per prompt, never on quality or style tags. Krea-2 and Qwen read those characters as text, so there it stresses with wording and word order instead. A weight you type yourself stays as typed; on Krea-2 and Qwen it is removed and the card says so.',
      ],
      example: '(red scarf:1.4)' },
    { title: 'Artists and LoRA names',
      text: [
        'An artist or @style tag is written only when you named one, asked for artists, or a chosen LoRA needs its style tag; otherwise it is removed, and artist wildcard lists are not offered unless you ask. An artist list gives one name, or the number you asked for.',
        'A LoRA never describes itself in the prompt: a tag copied word for word from its card’s description is removed, and a mention is written as “the chosen LoRA”, so a name word like paint cannot reach a prompt.',
      ],
      example: 'a harbour at night, use @JADE' },
    { title: 'The LLM and your graphics card',
      text: [
        'The planning LLM runs on your PC, with no cloud. It reads your request and the approved card of the workflow you chose; the app checks every suggestion before anything is queued, and the LLM never runs anything itself. It also writes the draft cards in the Library.',
        'Your graphics card can run the LLM or ComfyUI, not both at once. So the app plans first, unloads the LLM, then lets ComfyUI draw.',
      ],
      example: 'The Queue says “Paused for planning” while the LLM has the card.' },
  ]

  const concepts = [
    ['Job', 'One workflow, a number of images and a prompt for each. A job is what you run.'],
    ['Workflow', 'A recipe you built in ComfyUI: which models to load and how to draw. The app keeps its own copy and never changes yours.'],
    ['Card', 'A short note about a workflow or a LoRA: what it is for, how to prompt it, safe settings. The planner reads cards, not raw workflows. A card is a draft until you approve it.'],
    ['LoRA', 'A small add-on model that gives a style, a character or a pose. It is never part of a workflow: a job can use none, one or several LoRAs, each at its own weight, on any workflow of the same family. Its card lists trigger words and a good weight, and can list negative tags to remove from the negative prompt of any job that uses it.'],
    ['Batch', 'The jobs that came from one request when it gives two or more images. Plan, Queue and Gallery each show it as one group.'],
    ['Recipe', 'Everything used to make one image: prompt, seed, size, steps, LoRAs and workflow. Copy it or turn it back into a job.'],
    ['Lock', 'A mint lock on a setting or prompt means “keep this”. When the LLM plans or re-plans, it won’t change anything you locked.'],
  ]
</script>

<main class="page guide">
  <div class="head"><h1>How it works</h1></div>

  <p class="lede">Comfy Planner turns what you want to see into ComfyUI images. A local LLM does the planning, ComfyUI does the drawing, and you can change anything in between.</p>

  <ol class="flow" aria-label="The four steps">
    {#each steps as s}
      <li class="step">
        <div class="mk"><span class="num">{s.n}</span><span class="line"></span></div>
        <div class="body">
          <h2><Icon name={s.icon} />{s.name}</h2>
          <p class="lead">{s.lead}</p>
          <ul>{#each s.lines as l}<li>{l}</li>{/each}</ul>
          <a class="go" href="#/{s.route}">Open {s.name}</a>
        </div>
      </li>
    {/each}
  </ol>

  <section class="stack">
    <h2>In more detail</h2>
    <div class="topics">
      {#each topics as t}
        <details class="fold">
          <summary>{t.title}</summary>
          <div class="topic">
            {#each t.text as paragraph}<p>{paragraph}</p>{/each}
            <p class="eg"><span>Example</span><span class="mono">{t.example}</span></p>
          </div>
        </details>
      {/each}
    </div>
  </section>

  <section class="stack">
    <h2>Words you will see</h2>
    <dl class="terms">
      {#each concepts as [term, text]}
        <div><dt>{term}</dt><dd>{text}</dd></div>
      {/each}
    </dl>
  </section>

  <p class="foot">Hover the <span class="i-hint"><Icon name="info" /></span> next to a setting or button anywhere in the app for a short explanation.</p>
</main>

<style>
  .guide { max-width: 1000px; gap: 36px; }
  .lede { font-size: var(--fs-lg); line-height: 1.6; color: var(--text-soft); max-width: 62ch; margin-top: -14px; }
  h2 { font-size: var(--fs-lg); font-weight: 600; letter-spacing: -0.005em; color: var(--text); }
  p { color: var(--muted); font-size: var(--fs-md); line-height: 1.6; max-width: 66ch; }

  .flow { list-style: none; margin: 0; padding: 0; display: grid; gap: 14px; grid-template-columns: minmax(0, 1fr); }
  .step { display: grid; gap: 12px; align-content: start; grid-template-rows: auto 1fr; }
  .mk { display: flex; align-items: center; gap: 10px; }
  .num { width: 24px; height: 24px; border-radius: 50%; background: var(--raised); border: 1px solid var(--line2); color: var(--text-soft); display: grid; place-items: center; font-size: var(--fs-xs); font-weight: 600; flex: none; }
  .line { display: none; flex: 1; height: 1px; background: var(--line2); }
  .body { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-2xl); padding: 16px 18px 14px; display: grid; gap: 8px; align-content: start; }
  .body h2 { display: flex; align-items: center; gap: 8px; }
  .body h2 :global(svg.i) { color: var(--muted); }
  .lead { color: var(--text); font-size: var(--fs-md); }
  .body ul { margin: 0; padding: 0; list-style: none; display: grid; gap: 7px; color: var(--muted); font-size: var(--fs-md); line-height: 1.5; }
  .body li { position: relative; padding-left: 14px; }
  .body li::before { content: ''; position: absolute; left: 1px; top: 8px; width: 4px; height: 4px; border-radius: 50%; background: var(--faint); }
  .go { position: relative; margin-top: 4px; width: fit-content; color: var(--text-soft); font-size: var(--fs-sm); border-bottom: 1px solid var(--line2); transition: color 0.2s var(--ease), border-color 0.2s var(--ease); }
  .go:hover { color: var(--text); border-color: var(--text-soft); }
  .go::after { content: ''; position: absolute; inset: -3px 0; } /* a 24px target */

  /* one hairline list, like the words under it */
  .topics { border-bottom: 1px solid var(--line); }
  .topics .fold { padding-top: 0; }
  .topics summary { height: 44px; gap: 8px; font-size: var(--fs-md); font-weight: 500; color: var(--text); }
  .topic { display: grid; gap: 10px; padding: 0 0 16px 18px; }
  .eg { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 12px; justify-self: start; padding: 8px 12px; border-radius: var(--r-md); background: var(--surface); border: 1px solid var(--line); font-size: var(--fs-sm); }
  .eg .mono { color: var(--text-soft); user-select: text; overflow-wrap: anywhere; }

  .terms { margin: 0; display: grid; grid-template-columns: minmax(0, 1fr); border-top: 1px solid var(--line); }
  .terms > div { display: grid; grid-template-columns: 110px minmax(0, 1fr); gap: 16px; padding: 12px 0; border-bottom: 1px solid var(--line); }
  .terms dt { font-weight: 500; }
  .terms dd { margin: 0; color: var(--muted); font-size: var(--fs-md); line-height: 1.55; max-width: 70ch; }

  .foot { font-size: var(--fs-sm); }
  .i-hint { display: inline-grid; vertical-align: -3px; color: var(--faint); }

  @media (min-width: 1000px) { .flow { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (min-width: 1360px) {
    .guide { max-width: 1180px; }
    .flow { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .line { display: block; }
    .step:last-child .line { display: none; }
  }
  @media (max-width: 600px) { .terms > div { grid-template-columns: 1fr; gap: 2px; } }
</style>
