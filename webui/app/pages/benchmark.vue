<template>
  <div class="px-6 py-4">
    <div class="flex gap-1.5 mb-4 border-b-2 border-bc-border-strong">
      <button
        @click="tab = 'tests'"
        class="px-4 py-2.5 text-sm font-mono -mb-0.5 cursor-pointer rounded-t-bc border-2 border-b-0"
        :class="tab === 'tests' ? 'border-bc-border-strong bg-bc-bg text-bc-orange-light relative top-0.5' : 'border-transparent text-bc-text-secondary hover:text-bc-text-primary'"
      >
        Tests
      </button>
      <button
        @click="tab = 'comparatif'"
        class="px-4 py-2.5 text-sm font-mono -mb-0.5 cursor-pointer rounded-t-bc border-2 border-b-0"
        :class="tab === 'comparatif' ? 'border-bc-border-strong bg-bc-bg text-bc-orange-light relative top-0.5' : 'border-transparent text-bc-text-secondary hover:text-bc-text-primary'"
      >
        Comparatif
      </button>
      <button
        @click="tab = 'runs'"
        class="px-4 py-2.5 text-sm font-mono -mb-0.5 cursor-pointer rounded-t-bc border-2 border-b-0"
        :class="tab === 'runs' ? 'border-bc-border-strong bg-bc-bg text-bc-orange-light relative top-0.5' : 'border-transparent text-bc-text-secondary hover:text-bc-text-primary'"
      >
        Runs
      </button>
    </div>

    <BenchmarkRunner v-if="tab === 'tests'" />
    <BenchmarkComparisonView v-else-if="tab === 'comparatif'" />
    <BenchmarkRunsView v-else />
  </div>
</template>

<script setup>
import { ref } from 'vue'
import BenchmarkRunner from '~/components/benchmark/BenchmarkRunner.vue'
import BenchmarkComparisonView from '~/components/benchmark/BenchmarkComparisonView.vue'
import BenchmarkRunsView from '~/components/benchmark/BenchmarkRunsView.vue'

const tab = ref('tests')
</script>
