<script>
  // The question under a queue row before work in progress is thrown away. The safe answer has the focus; Esc gives it.
  import Icon from './Icon.svelte'
  import { takeFocus } from './motion.js'

  let { question, keep, yes, onkeep, onyes } = $props() // keep, yes: the two answers' labels
  const answer = (e, run) => {
    e.stopPropagation()
    run()
  }
</script>

<div class="q-ask" role="group" aria-label={question} onkeydown={(e) => e.key === 'Escape' && answer(e, onkeep)}>
  <span>{question}</span>
  <button class="btn sm" use:takeFocus onclick={(e) => answer(e, onkeep)}>{keep}</button>
  <button class="btn sm danger armed" onclick={(e) => answer(e, onyes)}><Icon name="stop" />{yes}</button>
</div>
