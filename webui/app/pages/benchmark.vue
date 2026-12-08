<template>
  <div class="px-6 py-4">
    <Tabs v-model="tab" :tabs="TABS" label="Benchmark" id-prefix="bench" />

    <div :id="`bench-panel-${tab}`" role="tabpanel" :aria-labelledby="`bench-tab-${tab}`">
      <BenchmarkRunner v-if="tab === 'tests'" />
      <BenchmarkComparisonView v-else-if="tab === 'comparatif'" />
      <BenchmarkRunsView v-else />
    </div>
  </div>
</template>

<script setup>
const TABS = [
  { id: 'tests', label: 'Tests' },
  { id: 'comparatif', label: 'Comparatif' },
  { id: 'runs', label: 'Runs' },
]
const tab = useTabQuery(TABS.map((t) => t.id))
</script>
