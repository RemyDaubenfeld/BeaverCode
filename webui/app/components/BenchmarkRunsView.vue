<template>
  <div>
    <!-- Historique des runs -->
    <section>
      <h2 class="font-display text-sm font-semibold uppercase tracking-wide text-bc-text-secondary mb-2">Runs enregistrés</h2>

      <p v-if="loadingRuns" class="text-sm text-bc-text-secondary">Chargement…</p>
      <p v-else-if="runsError" class="text-sm text-bc-danger">{{ runsError }}</p>
      <p v-else-if="runs.length === 0" class="text-sm text-bc-text-secondary">Aucun run enregistré pour l'instant — lance un benchmark depuis l'onglet Tests.</p>

      <div v-else class="max-h-[75vh] overflow-y-auto rounded-bc border-2 border-bc-border-strong bg-bc-surface shadow-bc-hard divide-y divide-bc-border">
        <div v-for="run in runs" :key="run.id" class="flex items-center justify-between gap-3 px-3 py-2 text-sm">
          <div class="min-w-0">
            <span class="text-bc-text-primary">{{ formatDate(run.generated_at) }}</span>
            <span class="ml-2 text-xs text-bc-text-secondary font-mono">
              {{ run.models.length }} modèle{{ run.models.length > 1 ? 's' : '' }} — {{ run.models.map((m) => m.name).join(', ') }}
            </span>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button @click="viewingRunId = run.id" title="Voir les résultats" class="p-1.5 rounded-md text-bc-text-secondary hover:text-bc-text-primary hover:bg-bc-surface-alt cursor-pointer">
              <EyeIcon class="w-4 h-4" />
            </button>
            <button @click="removeRun(run.id)" :disabled="deletingId === run.id" title="Supprimer le fichier" class="p-1.5 rounded-md text-bc-danger/80 hover:text-bc-danger hover:bg-bc-surface-alt disabled:opacity-40 cursor-pointer">
              <TrashIcon class="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>
      <p v-if="deleteError" class="mt-2 text-sm text-bc-danger">{{ deleteError }}</p>
    </section>

    <BenchmarkRunViewModal v-if="viewingRunId" :id="viewingRunId" @close="viewingRunId = null" />
  </div>
</template>

<script setup>
// Onglet « Runs » de la page Benchmark : historique des fichiers de run (benchmark_tool/results/), consultation
// d'un run (BenchmarkRunViewModal : détail, relance des tests ratés, téléchargement) et suppression
import { ref, onMounted, watch } from 'vue'
import { EyeIcon, TrashIcon } from '@heroicons/vue/24/outline'
import BenchmarkRunViewModal from './BenchmarkRunViewModal.vue'

const { running } = useBenchmarkRun()

const runs = ref([])
const loadingRuns = ref(true)
const runsError = ref('')
const deletingId = ref(null)
const deleteError = ref('')
const viewingRunId = ref(null)

async function loadRuns() {
  loadingRuns.value = true
  runsError.value = ''
  try {
    runs.value = await $fetch('/api/benchmark/results')
  } catch (e) {
    runsError.value = e.data?.statusMessage ?? 'Erreur lors du chargement des runs'
  } finally {
    loadingRuns.value = false
  }
}

async function removeRun(id) {
  if (!confirm('Supprimer ce fichier de résultats ?')) return
  deletingId.value = id
  deleteError.value = ''
  try {
    await $fetch(`/api/benchmark/results/${id}`, { method: 'DELETE' })
    await loadRuns()
  } catch (e) {
    deleteError.value = e.data?.statusMessage ?? 'Erreur lors de la suppression'
  } finally {
    deletingId.value = null
  }
}

function formatDate(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('fr-FR', { dateStyle: 'medium', timeStyle: 'short' })
}

onMounted(loadRuns)

// fin d'un benchmark : un nouveau run est apparu
watch(running, (now, before) => {
  if (before && !now) loadRuns()
})
</script>
