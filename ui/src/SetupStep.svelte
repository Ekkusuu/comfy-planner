<script>
  // One numbered step of the setup page: a number (a check once the step is done), a title, a line of explanation and the step's content.
  import Icon from './Icon.svelte'

  let { n, title, done = false, lede = '', children } = $props()
</script>

<section class="step" aria-labelledby="setup-step-{n}">
  <span class="step-num" class:done aria-hidden="true">{#if done}<Icon name="check" />{:else}{n}{/if}</span>
  <div class="body">
    <div class="gh">
      <h2 id="setup-step-{n}">{title}{#if done}<span class="sr"> (done)</span>{/if}</h2>
      {#if lede}<p>{lede}</p>{/if}
    </div>
    {@render children()}
  </div>
</section>

<style>
  .step { display: grid; grid-template-columns: var(--step) minmax(0, 1fr); gap: 14px; align-items: start; }
  .step-num { margin-top: 1px; }
  .body { min-width: 0; display: grid; gap: 12px; align-content: start; }
  .gh { display: grid; gap: 3px; }
  .gh h2 { font-size: var(--fs-lg); font-weight: 600; line-height: 26px; }
  .gh p { color: var(--muted); font-size: var(--fs-sm); line-height: 1.5; max-width: 64ch; }
</style>
