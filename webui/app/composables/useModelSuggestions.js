import {
  CodeBracketIcon,
  MapIcon,
  DocumentMagnifyingGlassIcon,
  ChatBubbleLeftRightIcon,
  TableCellsIcon,
  EyeIcon,
  AcademicCapIcon,
  CursorArrowRaysIcon,
} from '@heroicons/vue/24/outline'

// Suggestions de modèles par usage, calculées sur le comparatif (BenchmarkComparisonView.vue).
//
// Chaque usage = capacités Ollama requises + catégories de tests pondérées (+ vitesse minimale pour les usages
// interactifs). Note d'usage = moyenne pondérée des notes moyennes par catégorie (tests en erreur exclus).
// Un modèle n'est classé que si ses tests couvrent au moins 60 % du poids de l'usage. On propose le meilleur,
// et le 2e si sa note est à moins de SUGGESTION_TIE (les catégories n'ont que 2 à 5 tests : un écart plus
// petit n'est pas significatif).
//
// Autocomplétion : aucun test (pas de catégorie FIM), on propose le plus léger des modèles qui savent compléter
// au milieu du code (capacité « insert ») — il doit répondre en quelques centaines de millisecondes.

export const SUGGESTION_TIE = 0.15
const MIN_COVERAGE = 0.6

export const USAGES = [
  {
    id: 'build', label: 'Build (harnais)', icon: CodeBracketIcon, caps: ['tools'],
    weights: { code: 3, tool_calling: 2, code_style: 1, security: 1 },
  },
  {
    id: 'plan', label: 'Plan (harnais)', icon: MapIcon, caps: ['tools'],
    weights: { reasoning: 2, instruction_following: 2, thinking: 1, tool_calling: 1 },
  },
  {
    id: 'rag', label: 'RAG (AnythingLLM)', icon: DocumentMagnifyingGlassIcon, caps: [],
    weights: { rag: 1 },
  },
  {
    id: 'chat', label: 'Chat (WebUI)', icon: ChatBubbleLeftRightIcon, caps: [], minTps: 10,
    weights: { chat: 2, instruction_following: 1, summarization: 1, translation: 1 },
  },
  {
    id: 'extraction', label: 'Extraction / classement (n8n)', icon: TableCellsIcon, caps: [], minTps: 10,
    weights: { structured_extraction: 2, classification: 2, data_analysis: 1 },
  },
  {
    id: 'vision', label: 'Vision', icon: EyeIcon, caps: ['vision'],
    weights: { vision: 1 },
  },
  {
    id: 'thinking', label: 'Problèmes difficiles', icon: AcademicCapIcon, caps: ['thinking'],
    weights: { thinking: 2, reasoning: 1 },
  },
  {
    id: 'autocomplete', label: 'Autocomplétion', icon: CursorArrowRaysIcon, caps: ['insert'],
    weights: null,
  },
]

function categoryMeans(tests) {
  const byCategory = {}
  for (const t of tests) {
    if (t.error) continue
    ;(byCategory[t.category] ??= []).push(t.score)
  }
  return Object.fromEntries(Object.entries(byCategory).map(([c, s]) => [c, s.reduce((a, b) => a + b, 0) / s.length]))
}

/**
 * @param comparison  résultats du comparatif (un objet par modèle, avec ses tests)
 * @param modelList   modèles installés (/api/model : name, size, capabilities)
 * @returns une entrée par usage : { usage, picks: [{ model, score, tps, size }], candidates, tooSlow }
 */
export function computeSuggestions(comparison, modelList) {
  const installed = new Map((modelList ?? []).map((m) => [m.name, m]))
  const tested = comparison.filter((m) => installed.has(m.model))

  return USAGES.map((usage) => {
    const hasCaps = (name) => usage.caps.every((c) => installed.get(name)?.capabilities?.includes(c))

    if (!usage.weights) {
      const picks = [...installed.values()]
        .filter((m) => hasCaps(m.name))
        .sort((a, b) => a.size - b.size)
        .slice(0, 1)
        .map((m) => ({ model: m.name, score: null, tps: null, size: m.size }))
      return { usage, picks, candidates: picks.length, tooSlow: 0 }
    }

    const totalWeight = Object.values(usage.weights).reduce((a, b) => a + b, 0)
    let tooSlow = 0
    const ranked = []
    for (const m of tested) {
      if (!hasCaps(m.model)) continue
      const means = categoryMeans(m.tests)
      let weighted = 0
      let covered = 0
      for (const [category, w] of Object.entries(usage.weights)) {
        if (means[category] == null) continue
        weighted += means[category] * w
        covered += w
      }
      if (covered / totalWeight < MIN_COVERAGE) continue
      if (usage.minTps && m.avg_tokens_per_sec < usage.minTps) {
        tooSlow++
        continue
      }
      ranked.push({ model: m.model, score: weighted / covered, tps: m.avg_tokens_per_sec, size: installed.get(m.model).size,
        partial: covered < totalWeight })
    }
    // note arrondie au dixième (comme affichée), puis vitesse
    ranked.sort((a, b) => Math.round(b.score * 10) - Math.round(a.score * 10) || b.tps - a.tps)
    const picks = ranked.slice(0, 1)
    if (ranked[1] && ranked[0].score - ranked[1].score <= SUGGESTION_TIE) picks.push(ranked[1])
    return { usage, picks, candidates: ranked.length, tooSlow }
  })
}

// « code ×3 · outils ×2 · … » : ce sur quoi repose la note d'un usage
export function weightsText(usage, categoryLabels) {
  if (!usage.weights) return 'aucun test d\'autocomplétion : le plus léger des modèles « insert »'
  return Object.entries(usage.weights)
    .map(([c, w]) => `${categoryLabels[c] ?? c}${w > 1 ? ` ×${w}` : ''}`)
    .join(' · ')
}
