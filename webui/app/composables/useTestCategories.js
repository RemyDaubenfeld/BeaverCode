import {
  CodeBracketIcon,
  ChatBubbleLeftRightIcon,
  LightBulbIcon,
  ListBulletIcon,
  DocumentTextIcon,
  CodeBracketSquareIcon,
  TagIcon,
  ChartBarIcon,
  LanguageIcon,
  WrenchScrewdriverIcon,
  CommandLineIcon,
  EyeIcon,
  CircleStackIcon,
  PuzzlePieceIcon,
  ShieldCheckIcon,
  PaintBrushIcon,
  PhotoIcon,
  QuestionMarkCircleIcon,
  AcademicCapIcon,
  DocumentMagnifyingGlassIcon,
} from '@heroicons/vue/24/outline'

// Métadonnées d'affichage des catégories de test du benchmark — partagées
// entre BenchmarkRunner.vue (sélection de tests) et TestsManagerModal.vue
// (CRUD de la banque de tests), pour ne pas dupliquer ces tables des deux
// côtés. Les catégories elles-mêmes sont fixes côté backend (voir
// KNOWN_CATEGORIES dans webui/server/services/testsBank.service.ts) — créer
// une nouvelle catégorie nécessite d'ajouter une entrée ici ET côté serveur.

export const categoryLabels = {
  code: 'Code',
  chat: 'Chat',
  reasoning: 'Raisonnement',
  instruction_following: "Suivi d'instructions",
  summarization: 'Résumé',
  structured_extraction: 'Extraction structurée',
  classification: 'Classification',
  data_analysis: 'Analyse de données',
  translation: 'Traduction',
  security: 'Sécurité',
  code_style: 'Style de code',
  tool_calling: "Appel d'outils",
  vision: 'Vision',
  thinking: 'Problèmes à réflexion',
  rag: 'Recherche documentaire (RAG)',
}

// Capacité de modèle associée à chaque catégorie de test — mêmes 6 capacités
// que celles affichées en colonnes dans ModelList.vue (completion, tools,
// thinking, vision, embedding, insert). Une catégorie absente de cette table
// tombe dans le groupe "Autres".
export const categoryCapability = {
  code: 'completion',
  chat: 'completion',
  // énigmes et plans en texte normal, que tout modèle peut résoudre : classés en complétion pour que les
  // modèles sans mode thinking soient comparables (le groupe « thinking » a ses propres tests, catégorie « thinking »)
  reasoning: 'completion',
  instruction_following: 'completion',
  summarization: 'completion',
  structured_extraction: 'completion',
  classification: 'completion',
  data_analysis: 'completion',
  translation: 'completion',
  security: 'completion',
  code_style: 'completion',
  tool_calling: 'tools',
  vision: 'vision',
  thinking: 'thinking',
  rag: 'completion',
}

export const capabilityGroupLabels = {
  completion: 'Completion',
  tools: "Appel d'outils",
  thinking: 'Raisonnement (thinking)',
  vision: 'Vision',
  embedding: 'Embedding',
  insert: 'Insertion (FIM)',
}
export const capabilityOrder = ['completion', 'tools', 'thinking', 'vision', 'embedding', 'insert']

// Icône par groupe de capacité (distinct de categoryIcons, qui est indexé par
// catégorie de test — code/chat/reasoning/... — pas par capacité).
export const capabilityGroupIcons = {
  completion: CommandLineIcon,
  tools: WrenchScrewdriverIcon,
  thinking: LightBulbIcon,
  vision: EyeIcon,
  embedding: CircleStackIcon,
  insert: PuzzlePieceIcon,
}

// Catégories acceptées à la création/modification d'un test (voir
// KNOWN_CATEGORIES côté serveur — tenu en synchro manuellement).
export const knownCategories = [
  'code',
  'chat',
  'reasoning',
  'instruction_following',
  'summarization',
  'structured_extraction',
  'classification',
  'data_analysis',
  'translation',
  'security',
  'code_style',
  'tool_calling',
  'vision',
  'thinking',
  'rag',
]

// Icône par catégorie de test — repérer le type de test en un coup d'œil
// dans la liste de sélection (BenchmarkRunner.vue) et dans la gestion des
// tests (TestsManagerModal.vue).
export const categoryIcons = {
  code: CodeBracketIcon,
  chat: ChatBubbleLeftRightIcon,
  reasoning: LightBulbIcon,
  instruction_following: ListBulletIcon,
  summarization: DocumentTextIcon,
  structured_extraction: CodeBracketSquareIcon,
  classification: TagIcon,
  data_analysis: ChartBarIcon,
  translation: LanguageIcon,
  security: ShieldCheckIcon,
  code_style: PaintBrushIcon,
  tool_calling: WrenchScrewdriverIcon,
  vision: PhotoIcon,
  thinking: AcademicCapIcon,
  rag: DocumentMagnifyingGlassIcon,
}
export const defaultCategoryIcon = QuestionMarkCircleIcon

// Capacités RÉELLEMENT requises sur un modèle pour pouvoir lancer les tests
// d'une catégorie, vérifiées via `model.capabilities` — renvoyé nativement par
// `/api/tags` (completion, tools, thinking, vision, embedding, insert, voir
// ModelList.vue). Partagé entre BenchmarkRunner (sélection des tests) et
// BenchmarkComparisonView (« Compléter les tests manquants »). Différent de categoryCapability (qui ne sert qu'au
// regroupement visuel), même si les deux coïncident aujourd'hui : "reasoning"
// (énigmes en texte normal) ne demande que "completion" et est affiché sous
// Complétion. Sans ce garde-fou basé sur les vraies capacités, un modèle
// embedding-only (capabilities: ["embedding"]) tombait dans le fallback
// générique de l'heuristique par nom côté Python et se voyait proposer TOUS
// les tests, alors qu'il ne peut générer aucun texte.
export const categoryRequiredCapabilities = {
  code: ['completion'],
  chat: ['completion'],
  reasoning: ['completion'],
  instruction_following: ['completion'],
  summarization: ['completion'],
  structured_extraction: ['completion'],
  classification: ['completion'],
  data_analysis: ['completion'],
  translation: ['completion'],
  security: ['completion'],
  code_style: ['completion'],
  tool_calling: ['completion', 'tools'],
  vision: ['completion', 'vision'],
  // passés deux fois, réflexion activée puis coupée (voir run_thinking_test dans benchmark.py)
  thinking: ['completion', 'thinking'],
  // extraits de documents dans le message système, notés par règles (voir score_rag dans benchmark.py)
  rag: ['completion'],
}

// capacités exigées pour une catégorie (catégorie inconnue : simple complétion)
export function requiredCapabilities(category) {
  return categoryRequiredCapabilities[category] ?? ['completion']
}

export function useTestCategories() {
  return { categoryLabels, categoryCapability, capabilityGroupLabels, capabilityOrder, knownCategories, categoryIcons, capabilityGroupIcons, defaultCategoryIcon, categoryRequiredCapabilities, requiredCapabilities }
}
