<script>
  // The question under a queue row, a card or a plan status before work in progress is stopped or removed. The safe answer has the focus; Esc gives it.
  import Icon from './Icon.svelte'
  import { takeFocus } from './motion.js'

  let { question, keep, yes, icon = 'stop', onkeep, onyes } = $props() // keep, yes: the two answers' labels; icon: stop or remove
  const answer = (e, run) => {
    e.stopPropagation()
    run()
  }
  const esc = (e) => e.key === 'Escape' && answer(e, onkeep)
</script>

<div class="q-ask" role="group" aria-label={question}>
  <span>{question}</span>
  <button class="btn sm" use:takeFocus onclick={(e) => answer(e, onkeep)} onkeydown={esc}>{keep}</button>
  <button class="btn sm danger armed" onclick={(e) => answer(e, onyes)} onkeydown={esc}><Icon name={icon} />{yes}</button>
</div>
