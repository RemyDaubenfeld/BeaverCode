<template>
  <div>

    <!-- Comparatif -->
    <section>
      <div class="flex items-center gap-2 mb-3 flex-wrap">
        <h2 class="font-display text-sm font-semibold uppercase tracking-wide text-bc-text-secondary">Comparatif des modèles</h2>
        <button
          v-if="missingTotal"
          @click="completing = 'all'"
          :disabled="running"
          :title="running ? 'Un benchmark est déjà en cours' : 'Lancer, pour chaque modèle, les tests qu\'il peut passer mais qui manquent au comparatif'"
          class="ml-auto flex items-center gap-1.5 px-2.5 py-1 rounded-bc border-2 border-bc-border-strong bg-bc-green text-xs font-semibold text-bc-ink shadow-bc-hard-sm transition-transform duration-75 active:translate-x-0.5 active:translate-y-0.5 active:shadow-none disabled:border-bc-border disabled:bg-bc-surface-alt disabled:text-bc-text-muted disabled:shadow-none disabled:cursor-not-allowed cursor-pointer"
        >
          <PlusCircleIcon class="w-4 h-4" />
          Compléter {{ missingTotal }} test{{ missingTotal > 1 ? 's' : '' }} manquant{{ missingTotal > 1 ? 's' : '' }}
          ({{ missingModelCount }} modèle{{ missingModelCount > 1 ? 's' : '' }})
        </button>
        <div class="flex rounded-bc border-2 border-bc-border-strong overflow-hidden" :class="missingTotal ? '' : 'ml-auto'">
          <button
            @click="comparisonMode = 'global'"
            class="font-display px-3 py-1 text-xs cursor-pointer"
            :class="comparisonMode === 'global' ? 'bg-bc-orange text-bc-ink' : 'text-bc-text-secondary hover:bg-bc-surface-alt'"
          >
            Global
          </button>
          <button
            @click="comparisonMode = 'capability'"
            class="font-display px-3 py-1 text-xs cursor-pointer"
            :class="comparisonMode === 'capability' ? 'bg-bc-orange text-bc-ink' : 'text-bc-text-secondary hover:bg-bc-surface-alt'"
          >
            Par capacité
          </button>
        </div>
      </div>

      <!-- Confirmation avant de compléter : le plan peut représenter plusieurs heures -->
      <div v-if="completing && Object.keys(completionPlan).length" class="mb-3 rounded-bc border-2 border-bc-border-strong bg-bc-surface px-3 py-2.5 text-xs shadow-bc-hard">
        <p class="font-display mb-2 text-sm font-semibold text-bc-text-primary">
          Compléter {{ completionCount }} test{{ completionCount > 1 ? 's' : '' }}
          <span class="font-normal text-bc-text-secondary">— durée estimée ≈ {{ formatDuration(completionEstimate.total) }}<template v-if="completionEstimate.unknown">, plus {{ completionEstimate.unknown }} test{{ completionEstimate.unknown > 1 ? 's' : '' }} sans référence</template></span>
        </p>
        <table class="mb-2 w-full font-mono">
          <tbody>
            <tr v-for="(ids, model) in completionPlan" :key="model" class="border-t border-bc-border">
              <td class="py-1 pr-3 text-bc-text-secondary">{{ model }}</td>
              <td class="py-1 pr-3 text-bc-text-secondary whitespace-nowrap">{{ ids.length }} test{{ ids.length > 1 ? 's' : '' }}</td>
              <td class="py-1 pr-3 text-bc-text-secondary whitespace-nowrap">
                {{ completionEstimate.perModel[model] ? '≈ ' + formatDuration(completionEstimate.perModel[model]) : 'durée inconnue' }}
              </td>
              <td class="py-1 text-bc-text-secondary truncate max-w-md" :title="ids.join(', ')">{{ ids.join(', ') }}</td>
            </tr>
          </tbody>
        </table>
        <p class="mb-1 text-bc-text-secondary">
          Réglages par défaut (Paramétrage) : <span class="font-mono text-bc-text-secondary">{{ formatRunOptions(manifest?.default_options) }}</span>
          · juge : <span class="font-mono text-bc-text-secondary">{{ completionJudge ?? 'aucun (règles uniquement)' }}</span>
        </p>
        <p class="mb-2 text-bc-text-secondary">
          Estimation : durée moyenne des tests déjà passés par le modèle (même catégorie si possible), hors temps du juge.
          Les tests de réflexion imposent leurs propres limites (8192 tokens, contexte 9216, {{ thinkingLimitText }} par passage).
        </p>
        <BenchmarkPowerWarning class="mb-2" />
        <div class="flex justify-end gap-2">
          <button @click="completing = null" class="px-2.5 py-1 rounded-bc border-2 border-bc-border text-bc-text-secondary hover:bg-bc-surface-alt cursor-pointer">Annuler</button>
          <button
            @click="startCompletion"
            :disabled="running"
            class="px-2.5 py-1 rounded-bc border-2 border-bc-border-strong bg-bc-orange font-semibold text-bc-ink shadow-bc-hard-sm transition-transform duration-75 active:translate-x-0.5 active:translate-y-0.5 active:shadow-none disabled:border-bc-border disabled:bg-bc-surface-alt disabled:text-bc-text-muted disabled:shadow-none disabled:cursor-not-allowed cursor-pointer"
          >
            {{ running ? 'Benchmark en cours…' : 'Lancer' }}
          </button>
        </div>
      </div>

      <!-- Suggestions par usage (voir useModelSuggestions.js) : modèles installés seulement -->
      <div v-if="comparison.length > 0 && modelList" class="mb-5">
        <h3 class="font-display text-xs font-medium uppercase tracking-wide text-bc-text-secondary mb-2">Suggestions par usage</h3>
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-2">
          <div v-for="s in suggestions" :key="s.usage.id" class="rounded-bc border-2 border-bc-border-strong bg-bc-surface px-3 py-2 shadow-bc-hard-sm">
            <div class="font-display flex items-center gap-1.5 text-sm font-semibold text-bc-text-primary mb-1">
              <component :is="s.usage.icon" class="w-4 h-4 shrink-0 text-bc-orange" />
              {{ s.usage.label }}
            </div>
            <p v-if="!s.picks.length" class="text-xs text-bc-text-secondary">
              Aucun modèle installé n'a été testé pour cet usage<template v-if="s.tooSlow"> ({{ s.tooSlow }} écarté{{ s.tooSlow > 1 ? 's' : '' }}, trop lent{{ s.tooSlow > 1 ? 's' : '' }})</template>.
            </p>
            <ul v-else class="space-y-1">
              <li v-for="p in s.picks" :key="p.model" class="text-xs">
                <span class="block truncate font-mono text-bc-text-primary" :title="p.model">{{ p.model }}</span>
                <span class="block whitespace-nowrap font-mono text-bc-text-secondary">
                  <span v-if="p.score != null" :class="scoreColorClass(p.score)" class="font-medium">{{ p.score.toFixed(1) }}</span>
                  <template v-if="p.tps != null"> · {{ p.tps }} tok/s</template>
                  · {{ formatGo(p.size) }}
                </span>
              </li>
            </ul>
            <p class="mt-1 text-[11px] leading-snug text-bc-text-secondary" :title="usageTitle(s)">
              {{ weightsText(s.usage, categoryLabels) }}<template v-if="s.picks.length > 1"> — résultats proches</template>
            </p>
          </div>
        </div>
      </div>

      <div v-if="comparison.length > 0" class="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <div class="relative w-full max-w-xs">
          <MagnifyingGlassIcon class="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 w-4 h-4 text-bc-text-muted" />
          <input
            v-model="modelSearch"
            type="text"
            placeholder="Rechercher un modèle…"
            class="w-full pl-8 pr-2 py-1.5 text-sm rounded-bc border-2 border-bc-border-strong bg-bc-surface text-bc-text-primary placeholder:text-bc-text-muted focus:outline-none focus:border-bc-orange"
          />
        </div>
        <label v-if="uninstalledCount" class="flex items-center gap-1.5 text-xs text-bc-text-secondary cursor-pointer select-none">
          <input v-model="showUninstalled" type="checkbox" class="accent-bc-orange" />
          Afficher les modèles désinstallés ({{ uninstalledCount }})
        </label>
      </div>

      <div v-if="comparisonMode === 'capability' && allCapabilityGroups.length > 1" class="flex items-center gap-1.5 flex-wrap mb-3">
        <button
          @click="capabilityFilter = null"
          class="font-display flex items-center gap-1 px-2.5 py-1 text-xs rounded-bc border-2 cursor-pointer"
          :class="capabilityFilter === null ? 'border-bc-border-strong bg-bc-orange text-bc-ink' : 'border-bc-border text-bc-text-secondary hover:bg-bc-surface-alt'"
        >
          Toutes
        </button>
        <button
          v-for="id in allCapabilityGroups"
          :key="id"
          @click="capabilityFilter = id"
          class="font-display flex items-center gap-1 px-2.5 py-1 text-xs rounded-bc border-2 cursor-pointer"
          :class="capabilityFilter === id ? 'border-bc-border-strong bg-bc-orange text-bc-ink' : 'border-bc-border text-bc-text-secondary hover:bg-bc-surface-alt'"
        >
          <component :is="capabilityGroupIcons[id] ?? defaultCategoryIcon" class="w-3.5 h-3.5 shrink-0" />
          {{ capabilityGroupLabels[id] ?? id }}
        </button>
      </div>

      <!-- Sous-catégories de la capacité choisie (ex. Completion → RAG, Résumé…) : sans elles, une catégorie de
           quelques tests est noyée dans la moyenne des autres -->
      <div v-if="comparisonMode === 'capability' && subcategories.length > 1" class="flex items-center gap-1.5 flex-wrap mb-3">
        <span class="text-xs text-bc-text-secondary mr-1">Sous-catégorie :</span>
        <button
          @click="subcategoryFilter = null"
          class="flex items-center gap-1 px-2 py-0.5 text-xs rounded-bc border-2 cursor-pointer"
          :class="subcategoryFilter === null ? 'border-bc-border-strong bg-bc-orange text-bc-ink' : 'border-bc-border text-bc-text-secondary hover:bg-bc-surface-alt'"
        >
          Toutes
        </button>
        <button
          v-for="id in subcategories"
          :key="id"
          @click="subcategoryFilter = id"
          class="flex items-center gap-1 px-2 py-0.5 text-xs rounded-bc border-2 cursor-pointer"
          :class="subcategoryFilter === id ? 'border-bc-border-strong bg-bc-orange text-bc-ink' : 'border-bc-border text-bc-text-secondary hover:bg-bc-surface-alt'"
        >
          <component :is="categoryIcons[id] ?? defaultCategoryIcon" class="w-3.5 h-3.5 shrink-0" />
          {{ categoryLabels[id] ?? id }}
        </button>
      </div>

      <p v-if="loadingComparison" class="text-sm text-bc-text-secondary">Chargement…</p>
      <p v-else-if="comparisonError" class="text-sm text-bc-danger">{{ comparisonError }}</p>
      <p v-else-if="comparison.length === 0" class="text-sm text-bc-text-secondary">Pas encore de modèle testé.</p>
      <p v-else-if="filteredComparison.length === 0" class="text-sm text-bc-text-secondary">Aucun modèle ne correspond à « {{ modelSearch }} ».</p>

      <div v-else class="max-h-[60vh] overflow-y-auto pr-1">
      <!-- Vue globale : une paire de barres (score, tok/s) par modèle -->
      <div v-if="comparisonMode === 'global'" class="space-y-3">
        <div v-for="m in filteredComparison" :key="m.model" class="rounded-bc border border-bc-border bg-bc-surface-alt px-3 py-2">
          <div class="flex items-center justify-between text-sm mb-1.5">
            <span class="flex min-w-0 items-center gap-2">
              <span class="font-mono text-bc-text-primary truncate" :title="m.model">{{ displayName(m.model) }}</span>
              <span class="shrink-0 rounded-bc border border-bc-border px-1.5 text-[11px] text-bc-text-secondary" :title="providerTitle(m)">{{ providerOf(m.model) }}</span>
              <span v-if="!isInstalled(m.model)" class="shrink-0 rounded-bc border border-bc-border px-1.5 text-[11px] text-bc-text-secondary" title="Supprimé d'Ollama : résultats gardés pour l'historique, plus de tests possibles">désinstallé</span>
            </span>
            <span class="flex items-center gap-2">
              <span :class="scoreColorClass(m.avg_score)" class="text-xs font-medium">
                {{ m.avg_score }}/5 — {{ m.verdict }}
                <span class="text-bc-text-secondary font-normal">({{ m.total_tests }} test{{ m.total_tests > 1 ? 's' : '' }})</span>
              </span>
              <button
                v-if="missingByModel[m.model]"
                @click="completing = m.model"
                :disabled="running"
                :title="`Compléter ${missingByModel[m.model].length} test${missingByModel[m.model].length > 1 ? 's' : ''} manquant${missingByModel[m.model].length > 1 ? 's' : ''}`"
                class="flex items-center gap-0.5 p-1 rounded-md text-bc-green hover:text-bc-text-primary hover:bg-bc-surface disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
              >
                <PlusCircleIcon class="w-4 h-4" />
                <span class="font-mono text-xs">{{ missingByModel[m.model].length }}</span>
              </button>
              <button @click="viewingTestsModel = m.model" title="Voir le détail des tests" class="p-1 rounded-md text-bc-text-secondary hover:text-bc-text-primary hover:bg-bc-surface cursor-pointer">
                <ListBulletIcon class="w-4 h-4" />
              </button>
              <button @click="removeModelFromComparison(m.model)" :disabled="deletingModel === m.model" title="Retirer du comparatif" class="p-1 rounded-md text-bc-danger/80 hover:text-bc-danger hover:bg-bc-surface disabled:opacity-40 cursor-pointer">
                <TrashIcon class="w-4 h-4" />
              </button>
            </span>
          </div>
          <div class="flex items-center gap-2 mb-1">
            <span class="w-14 shrink-0 text-xs text-bc-text-secondary">Score</span>
            <div class="h-2 flex-1 rounded-full bg-bc-surface-alt border border-bc-border overflow-hidden">
              <div class="h-full rounded-full" :class="scoreBarBg(m.avg_score)" :style="{ width: (m.avg_score / 5) * 100 + '%' }" />
            </div>
          </div>
          <div class="flex items-center gap-2">
            <span class="w-14 shrink-0 text-xs text-bc-text-secondary">Tok/s</span>
            <div class="h-2 flex-1 rounded-full bg-bc-surface-alt border border-bc-border overflow-hidden">
              <div class="h-full rounded-full bg-bc-info" :style="{ width: tokensBarWidth(m.avg_tokens_per_sec) + '%' }" />
            </div>
            <span class="w-16 shrink-0 text-right text-xs text-bc-text-secondary font-mono">{{ m.avg_tokens_per_sec }} tok/s</span>
          </div>
        </div>
      </div>

      <!-- Vue par capacité : un groupe de barres (une par modèle) pour chaque capacité,
           filtrable sur une seule capacité via capabilityFilter -->
      <div v-else class="space-y-5">
        <p v-if="filteredCapabilityBreakdown.length === 0" class="text-sm text-bc-text-secondary">Pas de résultat pour cette capacité.</p>
        <div v-for="group in filteredCapabilityBreakdown" :key="group.id">
          <h3 class="font-display flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-bc-text-secondary mb-1.5">
            <component :is="capabilityGroupIcons[group.id] ?? defaultCategoryIcon" class="w-4 h-4 shrink-0" />
            {{ capabilityGroupLabels[group.id] ?? group.id }}
            <template v-if="group.subcategory">· {{ categoryLabels[group.subcategory] ?? group.subcategory }}</template>
          </h3>
          <div class="space-y-2">
            <div v-for="entry in group.entries" :key="entry.model" class="rounded-bc border border-bc-border bg-bc-surface-alt px-3 py-1.5">
              <div class="flex items-center justify-between gap-2 text-xs mb-1">
                <span class="flex min-w-0 items-center gap-2">
                  <span
                    class="shrink-0 w-6 text-right font-mono"
                    :class="entry.rank === 1 ? 'font-semibold text-bc-orange-light' : 'text-bc-text-secondary'"
                    :title="entry.rank === 1 ? `Meilleur modèle en ${group.label}` : `${entry.rank}e en ${group.label}`"
                  >#{{ entry.rank }}</span>
                  <span class="truncate font-mono text-bc-text-secondary" :title="entry.model">{{ displayName(entry.model) }}</span>
                  <span class="shrink-0 rounded-bc border border-bc-border px-1.5 text-[11px] text-bc-text-secondary" :title="providerTitle(comparisonByName[entry.model])">{{ providerOf(entry.model) }}</span>
                  <span v-if="!isInstalled(entry.model)" class="shrink-0 rounded-bc border border-bc-border px-1.5 text-[11px] text-bc-text-secondary">désinstallé</span>
                </span>
                <span class="shrink-0 whitespace-nowrap flex items-center gap-1.5">
                  <span :class="scoreColorClass(entry.avgScore)" class="font-medium">{{ entry.avgScore.toFixed(1) }}/5</span>
                  <span class="text-bc-text-secondary font-mono">
                    — {{ entry.avgTokensPerSec.toFixed(1) }} tok/s ({{ entry.testCount }} test{{ entry.testCount > 1 ? 's' : '' }})
                  </span>
                  <button @click="viewingTestsModel = entry.model" title="Voir le détail des tests" class="p-1 rounded-md text-bc-text-secondary hover:text-bc-text-primary hover:bg-bc-surface cursor-pointer">
                    <ListBulletIcon class="w-3.5 h-3.5" />
                  </button>
                  <button @click="removeModelFromComparison(entry.model)" :disabled="deletingModel === entry.model" title="Retirer du comparatif" class="p-1 rounded-md text-bc-danger/80 hover:text-bc-danger hover:bg-bc-surface disabled:opacity-40 cursor-pointer">
                    <TrashIcon class="w-3.5 h-3.5" />
                  </button>
                </span>
              </div>
              <div class="h-1.5 w-full rounded-full bg-bc-surface border border-bc-border overflow-hidden">
                <div class="h-full rounded-full" :class="scoreBarBg(entry.avgScore)" :style="{ width: (entry.avgScore / 5) * 100 + '%' }" />
              </div>
            </div>
          </div>
        </div>
      </div>
      </div>
    </section>

    <BenchmarkModelTestsModal
      v-if="viewingTestsData"
      :model="viewingTestsData.model"
      :tests="viewingTestsData.tests"
      :avg-score="viewingTestsData.avg_score"
      :avg-tokens-per-sec="viewingTestsData.avg_tokens_per_sec"
      :verdict="viewingTestsData.verdict"
      @close="viewingTestsModel = null"
    />
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { TrashIcon, ListBulletIcon, MagnifyingGlassIcon, PlusCircleIcon } from '@heroicons/vue/24/outline'
import BenchmarkModelTestsModal from './BenchmarkModelTestsModal.vue'
import BenchmarkPowerWarning from './BenchmarkPowerWarning.vue'
import { computeSuggestions, weightsText } from '~/composables/useModelSuggestions'

const { scoreColorClass, formatDuration, formatRunOptions } = useBenchmarkFormat()
const { categoryCapability, categoryLabels, categoryIcons, knownCategories, capabilityGroupLabels, capabilityOrder, capabilityGroupIcons, defaultCategoryIcon, requiredCapabilities } = useTestCategories()
const { modelList } = useModels()
const { running, runBenchmark } = useBenchmarkRun()

const viewingTestsModel = ref(null)
const viewingTestsData = computed(() => comparison.value.find((m) => m.model === viewingTestsModel.value) ?? null)

const comparison = ref([])
const loadingComparison = ref(true)
const comparisonError = ref('')
const comparisonMode = ref('global')
const capabilityFilter = ref(null)
const subcategoryFilter = ref(null)
// une sous-catégorie n'a de sens que dans sa capacité : on la remet à zéro quand la capacité change
watch(capabilityFilter, () => { subcategoryFilter.value = null })
const modelSearch = ref('')
// modèles supprimés d'Ollama : gardés au comparatif pour l'historique, masqués par défaut
const showUninstalled = ref(false)
// Fournisseur d'un résultat : les modèles testés dans llama.cpp s'appellent « llama.cpp/<preset> » (benchmark.py
// --backend llamacpp) ; tout le reste vient d'Ollama. Le nom est affiché sans ce préfixe, le badge le remplace.
const LLAMACPP_PREFIX = 'llama.cpp/'
const isLlamacpp = (name) => name.startsWith(LLAMACPP_PREFIX)
const providerOf = (name) => (isLlamacpp(name) ? 'llama.cpp' : 'Ollama')
const displayName = (name) => (isLlamacpp(name) ? name.slice(LLAMACPP_PREFIX.length) : name)
const comparisonByName = computed(() => Object.fromEntries(comparison.value.map((m) => [m.model, m])))
function providerTitle(m) {
  if (!m || !isLlamacpp(m.model)) return 'Testé dans Ollama'
  const preset = m.backend?.preset ?? {}
  const parts = [`Testé dans llama.cpp${m.backend?.version ? ` ${m.backend.version}` : ''}`]
  if (preset['n-cpu-moe']) parts.push(`n-cpu-moe ${preset['n-cpu-moe']}`)
  if (preset['ctx-size']) parts.push(`contexte ${preset['ctx-size']}`)
  if (m.ollama_model) parts.push(`même modèle dans Ollama : ${m.ollama_model}`)
  return parts.join(' · ')
}
// Un preset llama.cpp lit le fichier d'un modèle d'Ollama (ollama_model) : il est « installé » tant que ce
// modèle l'est. Sans modèle jumeau connu (GGUF hors d'Ollama), on ne peut pas savoir : considéré installé.
const isInstalled = (name) => {
  if (!modelList.value) return true
  if (isLlamacpp(name)) {
    const twin = comparisonByName.value[name]?.ollama_model
    return !twin || modelList.value.some((m) => m.name === twin)
  }
  return modelList.value.some((m) => m.name === name)
}
const uninstalledCount = computed(() => comparison.value.filter((m) => !isInstalled(m.model)).length)

const suggestions = computed(() => computeSuggestions(comparison.value, modelList.value))
const formatGo = (bytes) => `${(bytes / 1e9).toFixed(1)} Go`
function usageTitle(s) {
  const parts = [`${s.candidates} modèle${s.candidates > 1 ? 's' : ''} installé${s.candidates > 1 ? 's' : ''} classé${s.candidates > 1 ? 's' : ''}`]
  if (s.usage.minTps) parts.push(`vitesse minimale ${s.usage.minTps} tok/s${s.tooSlow ? ` (${s.tooSlow} trop lent${s.tooSlow > 1 ? 's' : ''})` : ''}`)
  if (s.picks.some((p) => p.partial)) parts.push('certaines catégories de cet usage manquent à un modèle proposé')
  return parts.join(' · ')
}
const deletingModel = ref(null)


async function loadComparison() {
  loadingComparison.value = true
  comparisonError.value = ''
  try {
    comparison.value = await $fetch('/api/benchmark/comparison')
  } catch (e) {
    comparisonError.value = e.data?.statusMessage ?? 'Erreur lors du chargement du comparatif'
  } finally {
    loadingComparison.value = false
  }
}

onMounted(() => {
  loadComparison()
  loadManifest()
})

// fin d'un benchmark (lancé d'ici ou de l'onglet Tests) : le comparatif a changé
watch(running, (now, before) => {
  if (before && !now) loadComparison()
})

// --- Compléter les tests manquants
// Pour chaque modèle du comparatif encore installé : les tests de la banque qu'il PEUT passer (capacités Ollama
// réelles, même règle que l'onglet Tests) mais qui n'y figurent pas. Les tests en erreur, exclus du comparatif,
// en font donc partie, comme les tests ajoutés à la banque depuis son dernier run.
const manifest = ref(null)
// plafond de durée d'un passage de test « thinking » (THINKING_TIME_LIMIT_SEC, lib/config.py)
const thinkingLimitText = computed(() => {
  const s = manifest.value?.thinking_time_limit_sec
  return s ? `${Math.round(s / 60)} min` : '5 min'
})

async function loadManifest() {
  try {
    manifest.value = await $fetch('/api/benchmark/manifest')
  } catch {
    manifest.value = null // pas de manifest : pas de bouton, le reste du comparatif reste utilisable
  }
}

const testCategoryById = computed(() => {
  const map = {}
  for (const c of manifest.value?.categories ?? []) for (const t of c.tests) map[t.id] = c.id
  return map
})

const missingByModel = computed(() => {
  const out = {}
  if (!manifest.value || !modelList.value) return out
  for (const m of comparison.value) {
    const caps = modelList.value.find((x) => x.name === m.model)?.capabilities
    if (!caps) continue // supprimé d'Ollama depuis : impossible à relancer
    const done = new Set(m.tests.map((t) => t.test_id))
    const ids = manifest.value.categories
      .filter((c) => requiredCapabilities(c.id).every((cap) => caps.includes(cap)))
      .flatMap((c) => c.tests.map((t) => t.id))
      .filter((id) => !done.has(id))
    if (ids.length) out[m.model] = ids
  }
  return out
})

const missingTotal = computed(() => Object.values(missingByModel.value).reduce((n, ids) => n + ids.length, 0))
const missingModelCount = computed(() => Object.keys(missingByModel.value).length)

const completing = ref(null) // null | 'all' | nom d'un modèle

const completionPlan = computed(() => {
  if (completing.value === 'all') return missingByModel.value
  const ids = missingByModel.value[completing.value]
  return ids ? { [completing.value]: ids } : {}
})
const completionCount = computed(() => Object.values(completionPlan.value).reduce((n, ids) => n + ids.length, 0))

// Durée estimée d'un test manquant : moyenne des tests de la même catégorie déjà passés par ce modèle, sinon
// moyenne de tous ses tests. Une catégorie jamais passée (ex. les tests de réflexion, passés deux fois)
// peut donc être sous-estimée : l'ordre de grandeur compte plus que la précision.
const completionEstimate = computed(() => {
  const perModel = {}
  let total = 0
  let unknown = 0
  const avg = (tests) => tests.reduce((s, t) => s + (t.elapsed_sec ?? 0), 0) / tests.length
  for (const [model, ids] of Object.entries(completionPlan.value)) {
    const tests = comparison.value.find((m) => m.model === model)?.tests ?? []
    let sec = 0
    for (const id of ids) {
      const sameCategory = tests.filter((t) => t.category === testCategoryById.value[id])
      if (sameCategory.length) sec += avg(sameCategory)
      else if (tests.length) sec += avg(tests)
      else unknown++
    }
    perModel[model] = sec
    total += sec
  }
  return { perModel, total, unknown }
})

// juge par défaut (Paramétrage), s'il est installé ; sinon notation par règles seule
const completionJudge = computed(() => {
  const judge = manifest.value?.default_judge
  return judge && modelList.value?.some((m) => m.name === judge) ? judge : null
})

function startCompletion() {
  runBenchmark({
    plan: completionPlan.value,
    judgeModel: completionJudge.value,
    options: manifest.value?.default_options,
  })
  completing.value = null // la progression s'affiche dans la fenêtre du run en cours
}

// le modèle visé a disparu du plan (tests complétés, modèle supprimé) : on referme la confirmation
watch(completionPlan, (plan) => {
  if (completing.value && !Object.keys(plan).length) completing.value = null
})

const filteredComparison = computed(() => {
  const q = modelSearch.value.trim().toLowerCase()
  return comparison.value.filter((m) =>
    (showUninstalled.value || isInstalled(m.model)) && (!q || m.model.toLowerCase().includes(q)))
})

async function removeModelFromComparison(model) {
  if (!confirm(`Retirer « ${model} » du comparatif ?`)) return
  deletingModel.value = model
  comparisonError.value = ''
  try {
    await $fetch(`/api/benchmark/comparison/${encodeURIComponent(model)}`, { method: 'DELETE' })
    if (viewingTestsModel.value === model) viewingTestsModel.value = null
    await loadComparison()
  } catch (e) {
    comparisonError.value = e.data?.statusMessage ?? 'Erreur lors de la suppression du modèle'
  } finally {
    deletingModel.value = null
  }
}



function scoreBarBg(score) {
  const map = { 1: 'bg-bc-danger', 2: 'bg-bc-orange', 3: 'bg-bc-warning', 4: 'bg-bc-green', 5: 'bg-bc-green-dark' }
  return map[Math.round(score)] ?? 'bg-bc-border'
}

const maxTokensPerSec = computed(() => Math.max(1, ...comparison.value.map((m) => m.avg_tokens_per_sec)))
function tokensBarWidth(tps) {
  return Math.min(100, (tps / maxTokensPerSec.value) * 100)
}

// Pour chaque modèle du comparatif, regroupe ses tests par capacité (via
// categoryCapability) et calcule le score/tok-s moyen par groupe — même
// principe que le regroupement de sélection des tests dans BenchmarkRunner,
// mais appliqué aux résultats plutôt qu'au manifest.
// `subcategory` : ne garder que les tests de cette catégorie (ex. « rag ») dans sa capacité.
// Tests en erreur exclus, comme dans la note globale du modèle (mesures manquantes, pas des 0/5).
function breakdown(subcategory = null) {
  const byGroup = {}
  for (const m of filteredComparison.value) {
    const perGroupTests = {}
    for (const test of m.tests) {
      if (test.error || (subcategory && test.category !== subcategory)) continue
      const groupId = categoryCapability[test.category] ?? 'other'
      ;(perGroupTests[groupId] ??= []).push(test)
    }
    for (const [groupId, tests] of Object.entries(perGroupTests)) {
      const avgScore = tests.reduce((s, t) => s + t.score, 0) / tests.length
      const avgTokensPerSec = tests.reduce((s, t) => s + t.tokens_per_sec, 0) / tests.length
      ;(byGroup[groupId] ??= []).push({ model: m.model, avgScore, avgTokensPerSec, testCount: tests.length })
    }
  }
  // Classement PROPRE à chaque capacité : par note dans cette capacité (et non par note globale, qui
  // plaçait par ex. un modèle à 3,7/5 en raisonnement devant un autre à 4,0/5), puis à égalité par vitesse.
  // Les notes sont comparées arrondies au dixième, comme elles sont affichées : deux modèles affichés
  // « 4.0/5 » sont départagés par leur vitesse, pas par une différence invisible.
  const byScoreThenSpeed = (a, b) =>
    Math.round(b.avgScore * 10) - Math.round(a.avgScore * 10) || b.avgTokensPerSec - a.avgTokensPerSec
  return [...capabilityOrder, 'other']
    .filter((id) => byGroup[id]?.length)
    .map((id) => ({
      id,
      subcategory,
      label: subcategory ? categoryLabels[subcategory] ?? subcategory : capabilityGroupLabels[id] ?? id,
      entries: [...byGroup[id]].sort(byScoreThenSpeed).map((e, i) => ({ ...e, rank: i + 1 })),
    }))
}

// Pour chaque modèle du comparatif, regroupe ses tests par capacité (via
// categoryCapability) et calcule le score/tok-s moyen par groupe — même
// principe que le regroupement de sélection des tests dans BenchmarkRunner,
// mais appliqué aux résultats plutôt qu'au manifest.
const capabilityBreakdown = computed(() => breakdown())

const allCapabilityGroups = computed(() => capabilityBreakdown.value.map((g) => g.id))

// sous-catégories présentes dans les résultats pour la capacité choisie, dans l'ordre de la banque de tests
const subcategories = computed(() => {
  if (!capabilityFilter.value) return []
  const present = new Set(
    filteredComparison.value.flatMap((m) => m.tests)
      .filter((t) => !t.error && (categoryCapability[t.category] ?? 'other') === capabilityFilter.value)
      .map((t) => t.category),
  )
  return [...knownCategories.filter((c) => present.has(c)), ...[...present].filter((c) => !knownCategories.includes(c))]
})

const filteredCapabilityBreakdown = computed(() => {
  if (!capabilityFilter.value) return capabilityBreakdown.value
  const groups = subcategoryFilter.value ? breakdown(subcategoryFilter.value) : capabilityBreakdown.value
  return groups.filter((g) => g.id === capabilityFilter.value)
})
</script>
