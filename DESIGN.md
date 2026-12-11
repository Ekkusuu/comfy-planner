# Design system

Source of truth: `ui/src/tokens.css` (tokens) and `ui/src/app.css` (shared styles). This file says how they are used. Dark only, mint accent, monochrome surfaces so the images are the colour.

## Principles

- One mint (primary) button per view. Mint also means "yours": locked values, your tags, favourites, the chosen item.
- Amber only where you need to act. An optional part that is off, or an unsure guess, is grey (`.dot.wait`, `--faint`). Red is failed or destructive.
- Reuse the tokens, classes and components below before writing new ones. Keep text low-density, and show state with the lock and dot language, not with new colours.

## Tokens

Components take every colour, size and radius from here. A new value belongs in `tokens.css` first.

| Colour token | Value | Use |
|---|---|---|
| `--bg` | `#0a0a0b` | page, field and code boxes |
| `--surface` | `#111113` | cards, request box, rows |
| `--raised` | `#1a1a1d` | chips, hover fill, progress track |
| `--float` | `#232327` | popovers, menus, toasts, tooltips, save bar |
| `--line` / `--line2` / `--line3` | white 7% / 12% / 24% | hairlines / control borders / a control or cover under the pointer |
| `--hover` | white 7% | hover fill on a raised or floating surface |
| `--text` / `--text-soft` | `#ededef` / `#c9c9cf` | text / prompt text |
| `--muted` / `--faint` | `#8e8e96` / `#7c7c86` | secondary text (5.7:1) / quiet icons (≥4.5:1 on surface) |
| `--mint` `--mint-hover` `--mint-ink` | `#6ee7b7` `#86eec4` `#062a1e` | accent, primary button, text on mint |
| `--mint-dim` / `--mint-line` | mint 10% / 38% | locked fill / locked border, focus glow |
| `--mint-wash` / `--mint-pulse` | mint 16% / 45% | hover on a mint-dim fill / the working pulse |
| `--mint-select` | mint 32% | selected text; the words keep their own colour |
| `--amber` (+ `-dim`, `-line`) | `#f5b451` | needs attention, ComfyUI offline |
| `--red` (+ `-dim`, `-line`) | `#ff8a80` | failed, destructive |
| `--overlay` / `--overlay-control` | near-black 78% / raised 85% | labels on pictures / controls over the viewer's picture |
| `--ring` | white 55% | an empty check mark on a picture |
| `--veil` / `--veil-foot` | gradients | words over a cover: a description / a folder's title |
| `--ph-glow` | gradient | a cover that is missing |
| `--scrim` / `--scrim-strong` | near-black 60% / 82% | behind a side sheet or dialog / behind the image viewer |

| Other token | Value | Use |
|---|---|---|
| `--fs-xs` | 11.5px | badges, counts, key hints, row numbers |
| `--fs-sm` | 12.5px | secondary and status text, chips, segmented and small buttons, hints, mono |
| `--fs-md` | 13.5px | body, buttons, fields, prompts (line height 1.55), row titles, menu rows |
| `--fs-lg` | 15px | section, card and dialog titles; the request box |
| `--fs-xl` | 22px | page title (600, -0.02em) |
| `--r-xs` | 4px | what sits inside a chip or a tag |
| `--r-sm` `--r-md` `--r-lg` | 6 / 8 / 9px | tags and badges / chips and inputs / buttons |
| `--r-xl` `--r-2xl` | 12 / 14px | popovers and rows / cards |
| `--r-pill` | 99px | switches, progress, round buttons |
| `--dot` / `--knob` / `--step` | 6 / 14 / 24px | the state dot / the switch knob / a step number circle |
| `--ease` | `cubic-bezier(.16,1,.3,1)` | every transition (JS twin: `ease` in `motion.js`) |
| `--shadow-pop` / `--shadow-overlay` | `0 8px 24px /.45` / `0 24px 64px /.6` | popovers / sheets, dialog, viewer, save bar |

A corner inside a rounded box follows it: outer radius minus the gap (`calc(var(--r-md) - 3px)`). Weights are 400, 500 and 600. Headings wrap balanced and paragraphs avoid a lone last word (`text-wrap`). Fonts: Geist (UI) and Geist Mono (numbers, seeds, sizes, paths), self-hosted through `@fontsource-variable/*`; `font-variant-numeric: tabular-nums` on `body`.

## Layout

- Shell: left rail (52px icons under 1000px, 200px with labels from 1000px), content scrolls. Rail items: Plan, Queue (mint dot while jobs are queued or running; the count when wide), Gallery, Library; How it works (question mark) and Settings pinned to the bottom. On the icon rail each name shows in a bubble beside its icon on hover and keyboard focus.
- `.page`: padding 28/24 (32 from 1000px), 28px gap, max width 1280. `.page.with-side` adds a 280px sticky Queue column (Plan only). `.page.narrow` (860px) is for pages read top to bottom: How it works, Settings, Setup. Settings keeps its 860px column and the section list sits beside it.
- Everything works down to 720 CSS px with no sideways scrolling: heads, card headers and toolbars wrap.
- Spacing runs on even pixels: 4, 8, 12, 16, 20, 24, 32 between and around things (28 between a page's parts), and 2, 6, 10, 14, 18 inside controls and rows. No odd values (5, 7, 9, 11, 13) except a 1px optical nudge that lines text up with a button. Related things sit 4–8px apart, separate groups 24px or more, and there is more room above a heading than below it.
- Page head (`.head`): 32px tall on every page, so the title sits at the same height. Title left, then the page's own control (the Library switcher; on Plan the model picker), actions, and the ComfyUI status last on the right (`ComfyStatus`, a `.state`: mint dot ready, amber dot offline, with the play-icon "Start ComfyUI" button). It is on Plan, Queue, Gallery, Library and Settings. The button is left out where the page itself offers it (the Queue banner, the Library's import panel); the whole status is left out while the app is out of reach. A head never repeats an action its empty state offers.
- Sticky parts (`.sticks`: the Library head, Plan's Jobs head; also the Settings section list and the LoRA tag bar) sit at `--stick-top`, the height of the "can't reach" banner while it shows. What the focus or "Show jobs" scrolls to stops below a sticky head and above a save bar.
- Places: a page opens at its top and sets the window title. The Gallery and each Library section come back scrolled to where they were left (`restorePlace` in the store); a Gallery folder opens at its top, and a Gallery that was left filtered starts at the top, its filters empty.
- Names (`names.js`, `displayName()`): a workflow reads as a name and the variant that tells it apart ("Name - variant" or "Name (variant)"), on two lines where there is room, as "name · variant" where there is one; a LoRA reads as its file name without folder and extension, underscores and dashes as spaces. The full title or file name is in the tooltip. A reason or note starts with a capital (`sentence()`) unless it opens with a file name. A LoRA kind reads from one map (`kindLabel()`: "Style", never the raw `style`). A request's own words are never recoded: where they stand as a title they are quoted, in their own case. Dates: group heads say Today, Yesterday or the day ("December 7"); an exact time uses the viewer's form ("Dec 9, 2026, 7:55 AM"); a duration reads "6 min". One separator in names: the middle dot.

## Words

One verb per action, kept through the flow (button, question, toast):

| Verb | Means |
|---|---|
| Delete | gets rid of an image, workflow, LoRA or wildcard list (files go to the Recycle Bin) |
| Remove | takes a job, batch or plan off Plan and Queue, whatever its state (the × icon; finished images stay in the Gallery); also takes one thing out of a list: a tag, a job's LoRA, a filter, an image of a request, a waiting plan |
| Clear | takes every done row off the Queue list ("Clear done"), or empties filters or a selection |
| Stop | ends work in progress and keeps the job: the running job or batch (the filled `stop` icon, asks under the row), or "Stop planning" |
| Cancel | in a question, backs out; also stops an update that waits or downloads |
| Plan / Plan next | send a request to the LLM; "next" while another plan is running |
| Run / Run all (N images) | queue one job / every ready job on Plan or in a batch |
| Re-plan, Re-generate | have the LLM do a job or a card again |
| Retry | try a failed thing again |
| Update | install a newer version, which restarts the app (Update now, Update when the queue is idle) |
| Rescan | look at the disk again (workflows' model files, LoRA folders) |
| Import / Re-import | copy a workflow or wildcard folder in / again |
| Save changes, Discard | keep or drop an edited form (a chip's one value: Save) |
| Select / Done | enter and leave a Select mode; never mint |
| Connect / Disconnect | add or remove a hosted language model provider (Settings); Connect opens the dialog of ways to connect |
| Sign in | the browser way of connecting a provider (a subscription login), and what a login that ran out asks for; never "Log in" |
| Use an environment variable instead | the fold of the API key method that reads the key from a Windows user variable |

## Components

- **Buttons**: `.btn` 32px (`.sm` 28, `--fs-sm`), 1px `--line2` border, hover `--raised`, `:active` scale .97; `.primary` mint; `.danger` red on hover, `.armed` red at rest (the answering button of a delete, stop or remove question). `.icon-btn` 32px ghost (`.sm` 28). `.text-btn` is the small button of words under or beside what it acts on (Show less, Clear filters, Show the full error). Disabled = 45% opacity; a disabled `.primary` is neutral instead (`--raised` fill, `--muted` text, no hover change). A button that is done with leaves (an approved card has no Approve button). Actions the LLM carries out (Plan, Build card) carry the filled `spark` icon; other buttons have an icon only where it names the action.
- **Mint button per view**: Plan "Run all (N images)", else Plan, else the next step; Queue "Resume queue" while paused, "Go to Plan" when empty; Gallery empty "Go to Plan", viewer "Use as new job"; Library an empty section's Import (in the offline import panel, Start ComfyUI); card sheet Build card, Use re-generated or Approve, and Save changes alone while edits wait; Settings Save changes, or an update's next step while nothing waits to be saved; Setup the next thing to do.
- **Fields**: `.field`, `.select`, `.textarea` on `--bg` with a mint focus ring, `--fs-md` text, placeholder in `--faint`, a number field's spin buttons only while it is hovered or focused; `.mono` only for code-like values (paths, addresses, commands), never for words. `.field.num` (110px, `.mini` 84px) for a number; `.stepper` rings as one field; `.switch` 34×20.
- **Segmented control** (`.seg`): one choice of a few; the chosen segment is `--raised`, never mint. `.seg.lg` is the one larger size, for a page's own switcher (the Library): 30px segments in `--fs-md` on `--surface`, the chosen one `--float` with a medium weight and an inset hairline, no shadow. The switcher is the only place it appears.
- **Disclosure** (`.disclose`): every show or hide uses one pattern: a 14px chevron before the words, turning 90° when open, `--fs-sm` muted. `<summary class="disclose">` inside `<details>` (`.fold` adds the hairline above), or a button with `aria-expanded` and a `.turn` icon. "Show all N", "Show the full error", "Why these prompts" and "Settings and reasons" all use it.
- **State** (`.state`): a flat 6px `.dot` (no ring around it) and a word, for ready, offline, missing and failed (`.warn` amber, `.err` red). Not a pill, not a bare coloured word. Notes that only inform are muted, not amber; amber means act.
- **Step number** (`.step-num`, `--step`): a 24px circle, neutral; `.done` is mint with a check. Setup and How it works use it.
- **Targets**: every control takes a pointer on at least 24×24. A smaller one (switch, info button, lock, tag remove) widens it with an invisible pseudo-element, never by growing.
- **Chip** (`FieldChip.svelte`): 30px, `--raised`. Locked = `--mint-dim` fill + `--mint-line` border + a lock button on the right (click unlocks); padding animates when locking. Hover tooltip (`.tip`, 250ms delay) says who set the value. `.add` = dashed. A click opens a popover (`.pop`, 264px): editor, a Lock switch (on: saving locks), Save.
- **Tag input** (`TagInput.svelte`): chips and a text field in one box; Enter or a comma adds, a drawn × removes, tags in use elsewhere are offered below (dashed, with a plus). `mine` (your LoRA tags): mint chips, lower case. `draft` (Settings lists): leaving the box adds what was typed and Backspace takes the last chip off.
- **Search box** (`SearchBox.svelte`, `.search-box`): magnifier inside a 9px-radius field. Used by the Gallery, the LoRA toolbar and both lists a LoRA is picked from.
- **Popovers and menus**: `.pop`, `.menu`, `--float` with `--line2` and `--shadow-pop`. `Menu.svelte` (`.menu.up` opens above) opens on its first item, takes arrows, Home, End, Esc (back to its button) and Tab (leaves), rings the focused item in mint, and may show an item's key. `FilterMenu.svelte` is a list button with check marks and counts (248px, 184px for Sort, 340px wide for workflow names; Tags scrolls inside 284px); the button shows how many are chosen. `dismissable` closes on an outside press or Esc.
- **Model picker** (`LlmModelPicker.svelte`, a single `FilterMenu`, with `LlmThinking.svelte` beside it, wrapped for the Plan head by `LlmSwitcher.svelte`): the model in use as "Provider · model" in the Plan head (Local shows the bare model name), and the same picker as "Model in use" under Settings. The list holds the models of every connected provider, grouped under a muted heading each, from the providers' own lists; a search box shows when there are more than ten; a provider whose list failed shows one disabled amber row with the reason. A model is only ever chosen, never typed. Next to it the thinking control: a `.seg` (a `FilterMenu` in the head) with only the levels this model supports, in the provider's own words, plus Default when the provider's own default is unknown; it is left out when the model has no thinking setting. A footer link ("Connect a provider") opens Settings at the language model part. A refused switch (planning or a card build runs) is an error toast with the app's own words.
- **Privacy line** (`LlmNotice.svelte`): one muted line with a cloud icon, "Requests, workflow notes and card text are sent to X.", under the Plan head and under the model in use in Settings, only while the model in use sends them off this PC. Never amber: nothing needs doing.
- **Toolbar** (`.toolbar`): search first, then filters, 32px controls on an 8px gap; a toolbar holds search, the segmented status and `FilterMenu` buttons, never a native `.select` (`.select` is for choosing one of a few inside a form); while something is filtered a quiet line says "Showing N of M" with Clear filters.
- **LoRA rows** (`.lora-row` + `LoraRow.svelte`): cover, name, a short word on the right. The @ menu and a job's "+ LoRA" popover (`.pop.wide`, `LoraChooser.svelte`): search (arrows move the choice from it), the approved LoRAs of the workflow's family, then folded "Without an approved card" and "Other families" (open while searching). It works with ComfyUI off.
- **Spelling** (`SpellCheck.svelte`, request box): our own 1px wavy `--amber` underline on a copy of the text behind the textarea (native spellcheck off once ours has loaded). A click on a marked word, or Ctrl+., opens a `.float-list` under it, shared with the @ menu: up to five replacements, a divider, Add to dictionary, Ignore. The @ menu wins keys while open.
- **On a cover**: `CoverBadge.svelte` is every label on a picture (card status, "Image edit", a folder's count, the favourite star). A card status is shown only while something is open: Draft, No card or Writing; an approved card says nothing on its cover (a screen reader still hears it, and the status filter has it); `SelectMark.svelte` is the round check mark (empty ring until chosen in a Select mode; in the workflow picker only on the chosen tile). The mark is always top left, badges and tile actions take the right.
- **Info button** (`InfoTip.svelte`): a 14px "i" in `--faint`. Opens on hover (140ms), keyboard focus and tap; Esc closes; `aria-describedby` points at the fixed-position bubble (260px max, optional bold title). Use it only where the effect isn't obvious from the label; otherwise a one-line hint, or nothing. Never inside another button.
- **Save bar** (`SaveBar.svelte`, `.savebar`): at the foot of Settings or a card sheet while something is unsaved: what waits, Discard, Save changes (mint). Ctrl+S saves Settings. A refused save says which fields. Closing a card sheet with edits asks in the bar ("Discard your changes?" Keep editing / Discard). Unsaved edits stay while you visit other pages; the rail marks Settings with the mint dot.
- **Banner** (`.banner`): amber for ComfyUI unreachable, queue paused or held, a missing language model; red (`.err`) for a failure. Only the banner's own icon is tinted; it carries the recovery button.
- **App out of reach**: one red banner ("Can't reach Comfy Planner.", Retry), sticky above whatever page is open. While it shows, empty states, skeletons and empty-list sentences are held back, what was loaded stays, and background loads raise no toast. Everything loads again when the app answers.
- **Empty state** (`.empty`): dashed border, icon tile, a heading that names what is missing ("No jobs yet", "No LoRAs yet"; a filter with no match says "No images match"), one sentence, one button. It starts straight under the head, at the same offset on every page, and its button is the page's only mint one. **Skeleton** while loading.
- **Toast**: bottom centre, `--float`, optional mint action. Errors stay until closed (at most three, no repeats); others leave by themselves but wait while the pointer or focus is on them.
- **Overlays** (side sheets, image viewer, delete dialog, the connect dialog): all use `use:modal` (`modal.js`): the rest of the app is inert and does not scroll, Tab stays inside (toasts included), Esc reaches the top one only, focus returns to the opener. `data-focus` marks what is focused on opening.
- **Questions**: deleting, stopping and removing work in progress ask in place (Library items in the delete dialog), the safe answer focused (the viewer, where Delete is also a key, focuses the answering Delete), Esc keeping things as they are. Native `confirm()` is never used. Remove asks only when it stops work (a job being generated or planned). Removing a card or batch card that is not being worked on does not ask: it goes at once with a "Job removed · Undo" toast, and the server is told when the toast goes. Removing a queue row does not ask either.
- **Delete dialog** (`DeleteDialog.svelte`, for LoRAs, workflows and wildcard lists): every file that goes to the Recycle Bin with its size, each name above what is said about it, model files kept and why, jobs affected; Cancel focused.
- **Update notice** (`UpdateNotice.svelte`): bottom right (380px), above the save bar when there is one. It offers a version found by the check at start, then follows an update that runs or has failed, on every page but Settings. Its × puts away an offer (that version is not offered again) or a failure; a running update has Cancel instead.
- **Update state** (`UpdateState.svelte`, in the notice and under Settings, About): a sentence, a muted line where one helps, then the buttons of the next step. Offered: Update now and Open the release page (a copy that can't update itself keeps only the link and says why). Work going on: what it is, then Update when the queue is idle or Cancel (Esc). Downloading: the 3px bar and the megabytes in mono. Waiting: what it waits for, Cancel. Installing: no buttons. Failed: the reason and what to do in red, Retry and the release page. The words are a live status; the numbers are not. A button that is done with hands the focus to the next one. The notice leads with the state's icon (amber only for the question) and has no mint button; under About the next step is mint while the save bar is away.
- **Brand mark** (`Logo.svelte`, `ui/public/logo.svg`): very dark green tile (#010A07), mint "C" ring with a mint dot in its opening (the earlier mint-tile mark with its colours swapped); the mark has no outline. `launcher/make_icons.py` draws the same geometry into every PNG, `favicon.ico`, `launcher/icon.ico` (the exe, window, tray and taskbar icon) and `assets/brand/` (SVG and 256/512/1024 PNGs for anything outside the app). `launcher/make_wordmark.py` draws the README header (the mark beside "Comfy Planner" in Outfit 600 from `assets/brand/fonts`, text as outlines) as `assets/brand/comfy-planner-wordmark-dark.svg` and `-light.svg`, one per GitHub theme. In the sidebar a 1px `--line2` ring (CSS, not part of the mark) lifts the dark tile off the dark background.
- **Icons**: `Icon.svelte`, inline SVG, 24px grid, stroke 1.6, round caps, `currentColor` (`spark` and `starred` filled). No emoji or glyph icons. One size per role: 12px inside a line of text, a badge, a chip or a remove button; 14px in a button, a menu row, a chevron or a small round control; 16px on its own; 20–24px in an empty state or a missing cover. The sparkle marks only what the LLM does for you (Plan, Build card), never a reason or a heading.

## Plan

- **Request box** (`RequestBox.svelte`): `--surface` panel, `--fs-lg` text, mint caret, mint focus ring (`--mint-line` border + 4px `--mint-dim` glow). It starts with the workflow choice: until one is chosen "Choose a workflow" and the tiles are open; afterwards one 36px line (cover, name, chevron, info) that unfolds the tiles. A hairline separates the text from the bar: Add image (image-edit workflows), `Ctrl+Enter` ("Choose a workflow to plan with" while none is chosen), Plan (mint when no job is ready to run). A running plan never disables the box: the button reads "Plan next" and the request waits in line. Images and LoRAs named with @ are chips under the text; a LoRA that won't be used says why.
- **Workflow picker** (`WorkflowPicker.svelte`): one snapping row of 228px tiles, a radio group with arrow, Home and End keys and a roving tab stop. Arrows move the choice and keep the row open; a click, Enter or Space picks and folds it; Esc folds back to the workflow line. Tile = 4:3 cover (an image or wand icon when none), "Image edit" badge, name, variant and what it is best for; the description fades in over the cover on hover and focus. Selected = 2px mint ring and the check mark; focus adds a soft mint halo. Edge fades and chevrons only when the row overflows. The wheel scrolls the row sideways (`wheelScroll.js`, also on a card's slots table) and goes back to the page where the row ends. Only workflows the planner can use are listed in the request box; a quiet line says how many are left out.
- **Next step** (`PlanStart.svelte`): with no workflow the planner can use, an empty state stands in for the request box (`.compact` above existing cards) with the one step that is missing (import a workflow, see what is missing, review the card, open the card), a job by hand when possible, and a link to How it works.
- **Plan status** (`PlanStatus.svelte`): five points on a hairline (queued, waiting, loading, planning, done); finished steps are mint, the current one pulses; a cancelled plan is neutral, only a failure is red. While it runs: "Stop planning" keeps what was planned, "Remove" (asks) stops at once and takes the plan's jobs; a removed plan leaves no status. Done: mint border, what was left out or what happens next, "Show jobs"; it fades after 15 s unless the pointer or focus is on it. Failed: red tint, the reason (a file path on its own mono line), Retry, Open Settings or Open Library where that fixes it; it stays until dismissed. With parallel planning on, a plan whose jobs go one by one says why in a muted line ("One job at a time: not enough graphics memory"); nothing is added when it works. Plans waiting in the line are one-line rows below (`QueuedPlan.svelte`) with "Next" or "N ahead" and an × that removes them.
- **Jobs head**: stays in view while the list scrolls: info (which also explains grey and mint chips), Re-plan all, Add job by hand, Run all (N images).
- **Add job panel** (`.composer`): revealed under the head: the picker, input images for edit workflows, the image stepper, Create job. A new card (by hand, duplicated, or from a Gallery image) is scrolled to, enters, and its first prompt takes the focus.
- **Issues** on a job card are one line each, led by a bold kind label ("Prompts", "LoRAs", "Planning"); a card shows one amber line, the most important, and the rest sit behind its details. A chip with no value reads label and a muted dash.
- **Job card** (`.job`): header = the job's description as title (the workflow when it has none), under it the workflow and the image count; "Needs attention" badge, Re-plan, Run and the "…" menu (Duplicate, Remove; only Remove, which asks, while the card is being planned) on the right, wrapping under the title when narrow. "You asked" only when it says more than the title or the batch. "Why these prompts" opens reasons, tag checks, wildcard notes and the scene line; "Settings and reasons" sits above what it opens.
- **Prompt row** (`.p`): more than four prompts show three and "Show all N" (unwritten ones are never tucked away). Two lines of text; a click on a cut prompt shows all of it, a click on a whole one or the pencil edits it (Enter saves, Shift+Enter newline, Esc cancels, said under the field). Saving a change locks it; closing it unchanged saves nothing. Pencil and lock appear on hover and focus. A prompt with only the card's quality prefix counts as unwritten: the prefix in faint text, then "Write a prompt".
- **Reasons** (`WhyLine.svelte`): `--fs-sm` muted one-liners with a 12px icon: a quiet 4px dot = the LLM or the workflow, mint padlock = locked, amber = clamp note or issue.
- **Locks**: a locked chip is mint; `.lock-mini` is the small padlock beside each field in the details; a locked prompt has a mint bar at its left edge. A chip with a clamp note or issue has an amber dot.
- **Busy card** (`.job.busy`): unlocked chips and prompts fade to 40%, a mint line runs along the top edge, the header says "Re-planning around your locks".
- **Need** (`.need`): amber text with dashed `.pick` buttons for what keeps a job from running ("4 images have no prompt yet").
- **Batch card** (`BatchCard.svelte`): the request as a title that opens compact rows (a workflow column only when jobs differ); Run all (N images), Remove (asks only while planning), Re-plan failed. A long closed list scrolls in a 640px box; with a row open the list takes its full height.
- **Queue beside the jobs**: from 1000px the 280px column lists what runs and waits. Below that it drops under the jobs, and one line under the page head (`RunSummary.svelte`) says what runs and how much waits, and opens the Queue.

## Queue

- **Rows** (`QueueRow.svelte`, `BatchRow.svelte`): 44×56 thumbnail (the live step preview while generating), title, state line, 3px mint progress (indeterminate until the first report), actions. Running = mint border. A batch is one row that lists its jobs and draws its track only once work has started. Queued rows reorder by arrows or drag. Every row has × (Remove), and so has each job in a batch's list; the running job or batch also has Stop (the filled `stop` icon), which keeps it as cancelled for Retry. Stop, and Remove on a running one, ask under the row (`CancelQuestion.svelte`). A batch row on Queue removes its queued, running and finished jobs; cards of the same request stay on Plan, and a batch card there leaves the queue alone. A request used as a title is quoted. A failed row keeps the workflow on its state line and shows two lines of the error with "Show the full error" (mono box with copy, `ErrorDetails.svelte`). Section heads: "Clear done", "Retry all failed" (cancelled jobs are left alone). Deleted images are said ("Images deleted", or how many are kept).
- **Running row** (`.q.stage`): the live picture leads it (`LivePreview.svelte`), up to 52vh and half the width, long side at most 512px (ComfyUI's preview size), the last frame at 50% between images, a small box saying what it waits for until the first one. Beside it (`RunStatus.svelte`): title and workflow; two labelled bars with their value right after them ("Step x of y", the image count); elapsed time and an estimate; the prompt being made (three lines, expandable); along the picture's lower edge the finished images (open the Gallery) and, for a batch, its job list. Under 620px it stacks, with a lower picture.
- Pause queue sits in the page head while something runs or waits.

## Gallery

- **Grid**: justified rows (flex-grow = aspect ratio) of WebP thumbnails, 12px radius, an inset line that turns mint on hover and focus, grouped under day names. A request with several images is a folder: stacked cards, its title on the cover, an image count. A favourite carries a mint star. 100 entries at a time, the next page as the end nears, with a "Load more" button.
- **Filters**: search over prompts, descriptions and requests, Workflow, All or Favourites; filtered, matching images are listed without folders. A folder or a job opened from the Queue has an "All images" button and its request in a panel.
- **Select**: tiles become toggles (check mark top left, mint outline); the Select button is the same 32px as its neighbours; deleting asks in the page head, leaving tiles shrink so neighbours close the gap.
- **Delete folder**: asks beside the button. While jobs of the folder are still being planned, waiting or running, deleting it removes them first, and the question says so under the panel (`CancelQuestion.svelte`: "Stop the work in progress and delete this folder?", the safe answer "Keep running" or "Keep planning"); the question for selected folders says the same.
- **Viewer** (`ImageViewer.svelte`): picture left, recipe (360px) right; stacked under 900px. Under the picture "3 of 8" and Fit / 100% (a click switches too; at 100% drag or arrows pan, Esc returns to Fit). Arrows, Home, End and the wheel step. Head: favourite star, close. One row of actions: Use as new job (mint), Copy recipe, and More (Use as workflow cover, Use as LoRA cover, Open folder, Delete). Delete asks; a second Delete answers; key repeats and answers within 400 ms are ignored.

## Library

- **Sections**: Workflows, LoRAs, Wildcards, one at a time, each with its own address, chosen with a `.seg.lg` of links with counts in the sticky head; all three stay mounted. A section head holds a status line (with its info button beside it, never alone) and its actions in one order: Build (if any), Import, Select, Rescan.
- **Workflows**: Import (a panel of the workflows saved in ComfyUI, each Import or Re-import) and Rescan (says why when ComfyUI is off). Card: 4:3 cover (the pinned image, else the newest), card status badge, name and variant in full, kind, ready or missing. It opens a side sheet with what is missing and the card.
- **LoRAs** (`LoraCatalogue.svelte`): tiles with a cover and a status badge; hover and focus show the description, a tag button and a delete button. Toolbar: search, status (All, Approved, Draft, No card), Kind, Family, Tags, Sort; one row from 1120px of content width, otherwise search and status above the rest. Head: Build N missing cards, Select (tag several at once, in a sticky bar), Rescan.
- **Wildcards** (`Wildcards.svelte`): folders of lists with a role, a switch, what each feeds and how that was decided, and its entries. Roles read as the part of a picture they feed (camera, lighting, mood). Head: Re-import, Import folder. Empty, the folder form is the empty state.
- **Card sheet** (`.sheet`, `CardEditor.svelte`, `LoraEditor.svelte`): status badge, Re-generate or Build card, Approve while it is a draft; one line saying what the planner does with the card; labelled fields with info only where needed; a re-generated card waits above as a diff (Keep current / Use re-generated).

## Settings, How it works, Setup

- **Language model** (`LlmProviders.svelte`): the first part after Jobs. A card of rows: Local (built in, always connected, no button) and the connected providers first, then a muted "Not connected" group. A row is the name and a `.state` (dot and muted text: "API key", "Signed in as …", "Environment variable X"; amber when a sign-in ran out) with a 28px Disconnect that asks in place (Keep, then a red Disconnect) or a 28px Connect. Connect opens the dialog (`LlmConnect.svelte`, `use:modal`, one `pop` card): a chooser of the ways the provider can be connected (ChatGPT Plus/Pro or Google sign-in, API key), skipped when there is only one. The key way (`LlmKey.svelte`) is a password field and a primary Connect, with the "Use an environment variable instead" fold, and an address field first for Custom; the sign-in way (`LlmLogin.svelte`) is Sign in, a waiting line with Stop waiting, and "Signing in from another PC?" folded. Connecting checks the provider by fetching its model list; a failure is shown inline in red with the provider's words and nothing is saved. Below the card, a row "Model in use" holds the model picker and the thinking control, then the privacy line, then the Local model settings. There is no temperature, no longest-reply field and no model name field anywhere.
- **Settings** (`Settings.svelte`, `SettingRow.svelte`): a section list that stays in view (a right column from 1200px, a row under the head below that) and marks the section in view; choosing one scrolls there and focuses its heading. Groups are cards of rows: label left, control right, then a hint or a red error. An edited row has a mint dot. Advanced model settings fold away. An address like `#/settings?part=llm` scrolls to that part. The model how-to is an amber banner while the model file is missing and the local model is the one in use, otherwise folded under "Add another model". The settings file path and the update check, with the update's state, are under About.
- **How it works** (`Guide.svelte`): four numbered steps (`.step-num`, neutral) joined by a hairline, "In more detail" as folded `.fold` topics each with an example, and a list of words.
- **Setup** (`Setup.svelte`): four numbered steps. ComfyUI folders found on the computer are rows with "Use this folder". In the app window the folder and model fields have Browse (the Windows picker, `native.js`, `AppWindow.cs`). Exactly one button is mint, the next thing to do. A ComfyUI that is only switched off counts as set up.

## Motion

- Job cards enter with `.arrive` (opacity and a 6px rise, .5s, staggered by 110ms), as a `backwards` fill so the resting state is the visible one. It is the one scheduled entrance; everything else that appears does so because you asked for it.
- Popovers, menus, toasts, the viewer: opacity + translate (+ scale .97–.98), 240–320ms (`pop` in `motion.js`). A leaving card fades and collapses (`leave`).
- Chip lock, switches, progress, disclosures, hover fills: 150–450ms on `--ease`.
- On hover: background and border fades; Gallery tiles and Library workflow covers zoom their picture by 3%; workflow picker and LoRA tiles fade their description in. Nothing else moves under the pointer.
- `prefers-reduced-motion`: animations and transitions collapse to nothing (global rule in `app.css`; JS transitions return duration 0; smooth scrolls become jumps). The unknown-progress bar is a still, faint full bar.
- Esc closes the innermost thing: a popover or menu, then the panel, sheet, viewer or Select mode.

## Craft floor

Selection themed (`--mint-select` under the text's own colour), mint caret, thin dark scrollbars, mint 2px `:focus-visible` rings (on a tile or row where the control itself can't show one), `color-scheme: dark` for native controls. Every list has loading, empty and error states. Live regions announce a status sentence, never a ticking clock. Contrast: body and muted text ≥4.5:1 on `--bg` and `--surface`; amber and red text ≥7:1.
