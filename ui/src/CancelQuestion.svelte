<script>
  // The question under a queue row before work in progress is thrown away. The safe answer has the focus; Esc gives it.
  import Icon from './Icon.svelte'
  import { takeFocus } from './motion.js'

  let { question, keep, yes, onkeep, onyes } = $props() // keep, yes: the two answers' labels
  const answer = (e, run) => {
    e.stopPropagation()
    run()
  }
  const esc = (e) => e.key === 'Escape' && answer(e, onkeep)
</script>

<div class="q-ask" role="group" aria-label={question}>
  <span>{question}</span>
  <button class="btn sm" use:takeFocus onclick={(e) => answer(e, onkeep)} onkeydown={esc}>{keep}</button>
  <button class="btn sm danger armed" onclick={(e) => answer(e, onyes)} onkeydown={esc}><Icon name="stop" />{yes}</button>
</div>
