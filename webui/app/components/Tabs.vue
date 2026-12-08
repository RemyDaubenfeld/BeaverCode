<template>
  <!-- Onglets d'une page (Benchmark, Paramétrage). Motif ARIA « tabs » : role tablist/tab, un seul onglet atteignable
       par Tab (les autres en tabindex -1), flèches gauche/droite + Début/Fin pour passer de l'un à l'autre.
       La page enveloppe chaque contenu dans un role="tabpanel" d'id `${idPrefix}-panel-${id}`. -->
  <div role="tablist" :aria-label="label" class="flex gap-1.5 mb-4 border-b-2 border-bc-border-strong" @keydown="onKeydown">
    <button
      v-for="t in tabs"
      :id="`${idPrefix}-tab-${t.id}`"
      :key="t.id"
      ref="buttons"
      type="button"
      role="tab"
      :aria-selected="t.id === modelValue"
      :aria-controls="`${idPrefix}-panel-${t.id}`"
      :tabindex="t.id === modelValue ? 0 : -1"
      class="px-4 py-2.5 text-sm font-mono -mb-0.5 cursor-pointer rounded-t-bc border-2 border-b-0 inline-flex items-center gap-1.5"
      :class="t.id === modelValue ? 'border-bc-border-strong bg-bc-bg text-bc-orange-light relative top-0.5' : 'border-transparent text-bc-text-secondary hover:text-bc-text-primary'"
      @click="emit('update:modelValue', t.id)"
    >
      {{ t.label }}
      <!-- point orange : modifications non enregistrées dans cet onglet -->
      <span v-if="t.dot" class="size-1.5 rounded-full bg-bc-orange" aria-hidden="true" />
      <span v-if="t.dot" class="sr-only">(modifications non enregistrées)</span>
    </button>
  </div>
</template>

<script setup>
const props = defineProps({
  tabs: { type: Array, required: true }, // [{ id, label, dot? }]
  modelValue: { type: String, required: true },
  label: { type: String, required: true }, // nom du groupe d'onglets, lu par les lecteurs d'écran
  idPrefix: { type: String, required: true },
})
const emit = defineEmits(['update:modelValue'])
const buttons = ref([])

function onKeydown(e) {
  const i = props.tabs.findIndex((t) => t.id === props.modelValue)
  const last = props.tabs.length - 1
  const next = { ArrowRight: i === last ? 0 : i + 1, ArrowLeft: i === 0 ? last : i - 1, Home: 0, End: last }[e.key]
  if (next === undefined) return
  e.preventDefault()
  emit('update:modelValue', props.tabs[next].id)
  buttons.value[next]?.focus()
}
</script>
