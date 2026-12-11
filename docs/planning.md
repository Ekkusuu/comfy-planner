# Planning

A request becomes jobs. You review the jobs and queue them.

## From request to images

1. On **Plan**, choose a workflow. Only workflows that can run and have a usable [card](library.md#cards) are listed.
2. For an image-edit workflow, add the input images with **Add image**.
3. Describe what you want and press **Plan** (Ctrl+Enter).
4. Review each job. Change what you like.
5. Press **Run** on a job, or **Run all**.
6. Follow progress on **Queue**. Finished images are in the **Gallery**.

One request is planned at a time. While one is running, the button reads **Plan next** and new requests wait in line.

## Words

| Term | Meaning |
| --- | --- |
| Job | One workflow with its settings, LoRAs and one prompt per image. |
| Batch | The jobs of one request, when there are two or more. |
| Recipe | The exact values one image was made with. |
| Lock | A value that a re-plan keeps. |

## Request symbols

```
for all the images use @InkWash === a knight at a mountain pass --- an empty cabin at night --- 5 dragons
```

| Symbol | Meaning |
| --- | --- |
| `---` | Splits the request into parts that are planned separately. Use three or more hyphens with a space on both sides. |
| `===` | Text before it applies to every part. |
| `@name` | Picks a LoRA. It is used at its recommended weight. Other `@` text is left alone. |

The planner does not guess a LoRA name it cannot match. To allow other LoRAs next to a picked one, say so in words. To use none, write "no LoRAs".

## Spelling

The request box underlines words it does not know. Click one, or put the caret in it and press Ctrl+., to see up to five replacements, **Add to dictionary** or **Ignore**. Arrow keys move, Enter applies, Esc closes, and Ctrl+Z undoes a replacement. LoRA names and trigger words, wildcard list names, `@` text, wildcard syntax, tags with digits or underscores and words in capitals are never underlined. Added words are kept on this PC; ignored words only until the app restarts.

## What the planner decides

The language model first splits the request into jobs. Then, for each job, it:

1. Chooses LoRAs.
2. Chooses wildcard lists.
3. Plans the scene.
4. Writes one prompt per image.
5. Chooses settings.

Each choice comes with a short reason (**Why this prompt**, **Settings and reasons**).

Code checks every answer before it is used. For example, LoRAs must be ones ComfyUI lists and match the workflow's model family, and numbers are kept within limits. A content setting is also applied.

The planner reads cards, not workflow files. It also sees prompts of your favourite images for the same workflow, as examples of what you like.

## Several jobs at once

By default the jobs of a request are planned one after another. **Settings**, **Language model**, **Plan jobs in parallel** plans several at the same time; **At most** sets how many (2 to 8). Reading the request and writing ideas for many images still happen one step at a time, and the jobs keep their order.

- **A hosted model** takes as many as you allow. When the provider answers with a rate limit, the app waits, asks again and plans fewer at once for the rest of that request.
- **The local model** runs several only if the graphics card has room. Each extra job needs its own context memory (`llama-server` slot, sized by **Context size**), and 1.5 GB must stay free once the model runs. The app estimates this from the model file, checks again once the model is loaded, and otherwise plans one at a time. The plan then says why. It needs an NVIDIA card, whose free memory the app can read. Extra options that set `--parallel` or `--ctx-size` turn this off.

Jobs planned side by side do not see each other, so their scenes may resemble one another a little more than when planned in turn. When you let the planner add LoRAs as it sees fit, those are still chosen one job at a time, so they stay spread over the images.

## What you control

- **The workflow.** The language model never chooses it. Changing the workflow of a job plans that job again.
- **Any value in a job.** Grey values were chosen by the planner or are defaults. A value you change turns mint, gets a lock and is kept. Click the lock to hand it back.
- **Single prompts.** Each prompt is locked on its own. Enter saves and locks, Esc cancels.
- **Limits.** **Images per job, at most**, **Images per request, at most** and **LoRAs per job, at most** are under **Settings**, **Jobs**.

## Re-plan

**Re-plan** on a job, or **Re-plan all**, plans again everything that is not locked. The job's scene plan is kept.

## Tweaks

A tweak changes a job with a short instruction, such as "darker" or "fewer steps". Locked values are not touched.

There is no tweak control in the app window. Tweaks are available to [agents](ai-agents.md) with the `tweak_job` tool.

## Jobs by hand

**Add job by hand** creates a job from your own values, without the language model.

In the Gallery viewer, **Use as new job** makes a new job with an image's workflow and settings.

## Wildcards

Wildcards are word lists. Import your folder in the **Library** under **Wildcards**. The app copies the lists and does not change the originals.

The planner can offer ideas from the lists for the parts of a picture your request leaves open. It does not replace your own words. The switches are under **Settings**, **Wildcards**.

You can also type wildcard syntax in a request:

| Syntax | Meaning |
| --- | --- |
| `__name__`, `__folder/name__` | One entry from a list. |
| `{a\|b\|c}` | One of the options. |
| `{2$$a\|b\|c}` | Two of the options. |
| `{3::a\|1::b}` | Weighted options. |

## Weights and artist tags

On workflows that read prompt weights, you can ask for one, such as `(red scarf:1.4)`. On workflows that do not, such as natural-language models, the point is stressed in words and a typed weight is removed with a note. Artist tags are added only when you ask.

## When something fails

- A job that cannot be completed stays as a draft marked **Needs attention** and says why. Other jobs continue.
- **Stop planning** keeps the finished jobs. The rest become drafts that you can re-plan.
- **Remove** on a plan that is running stops it at once and removes its jobs.
- A failed run offers **Retry**. A batch offers **Re-plan failed**.

## The queue

The queue makes one image at a time. You can reorder, pause, stop, remove and retry. **Retry** makes only the missing images.

**Remove** works on a job, a batch or a plan in any state:

| The job is | Remove |
|---|---|
| a draft or ready card | deletes it. The page offers Undo for a few seconds. |
| queued | takes it out of the queue and deletes it |
| being planned | stops the planner and deletes it. Other jobs of the plan continue. |
| being generated | stops it in ComfyUI and takes it off the list |
| done, failed or cancelled | takes it off the list |

Finished images always stay in the Gallery; an image that is only half made is dropped. Remove asks first when it would stop work in progress. **Stop** ends a running job but keeps it in the list, so that **Retry** can make the rest.

If ComfyUI cannot be reached, the image goes back to waiting and the queue continues when ComfyUI answers.

With a local language model, the model and ComfyUI take turns on the graphics card. The queue pauses between two images while planning runs, then continues.
