# CLAUDE.md

Ce fichier fournit des instructions à Claude Code (claude.ai/code) pour travailler dans ce dépôt.

## Présentation

BeaverCode est une stack IA locale construite autour d'[Ollama](https://ollama.com) : une WebUI Nuxt pour gérer des modèles locaux et les benchmarker, plus un outil de benchmark en Python. Un harnais d'agent de codage (forké depuis OpenFox) est prévu mais pas encore intégré.

**Important :** `docs/`, `harnais/`, `mcp/` et `.claude/` sont tous dans `.gitignore` — ils existent sur le disque mais ne sont **pas suivis par git**. Font partie du dépôt : `webui/`, `benchmark_tool/` (code, clients des moteurs dans `client/`, banque de tests, images de vision — **mais pas** ses données locales `results/` et `leaderboard*.json`, ignorées), `CLAUDE.md`, `README.md` et `.gitignore` (le dossier `Llama.cpp/` — conteneur llama-server et ses presets — est ignoré). À garder en tête en raisonnant sur "ce qui a changé" via git — ces dossiers n'apparaîtront jamais dans les diffs ni le `git log`.

## Commandes

Toutes les commandes webui s'exécutent depuis `webui/` :

```bash
npm run dev       # serveur de dev sur http://localhost:3000
npm run build     # build de production
npm run generate  # génération statique
npm run preview   # prévisualisation du build de production
```

Aucune suite de tests ni linter n'est actuellement configuré pour `webui/`.

L'outil de benchmark se lance directement, pas via npm :

```bash
python benchmark_tool/benchmark.py --models qwen2.5-coder:7b gemma3:4b
python benchmark_tool/benchmark.py --list-models
python benchmark_tool/benchmark.py --manifest        # manifest JSON des tests disponibles, utilisé par la WebUI
python benchmark_tool/benchmark.py --models qwen3:8b --temperature 0.7 --num-ctx model --num-predict 2048 --seed 42  # options de génération (« model » = réglage du modelfile ; pour --seed : aléatoire)
python benchmark_tool/benchmark.py --plan '{"qwen3:8b": ["chat_explain"], "gemma4:12b": ["code_fizzbuzz"]}'  # tests propres à chaque modèle (relance des tests ratés)
python benchmark_tool/benchmark.py --backend llamacpp --models qwen4-35b-a3b-q3ks  # modèles testés dans llama-server (presets de Llama.cpp/models.ini), juge dans Ollama
```

En ligne de commande, sans `--tests` ni `--plan`, **tous les tests** sont lancés (ceux dont le modèle n'a pas la capacité sont écartés) ; les options et le juge par défaut sont ceux de la WebUI (Paramétrage → Benchmark, `webui/.data/settings.json`), sinon `lib/config.py` ; sans `--output`, le run est écrit dans `benchmark_tool/results/run_<date UTC>.json` (visible dans l'onglet Runs) et fusionné au comparatif à la fin (`sync_leaderboard()`, portage de `mergeModelResult()` de `results.service.ts` — garder les deux identiques). La WebUI passe toujours `--output` et fait sa propre fusion.

Il nécessite `httpx` (`pip install httpx --break-system-packages`) et parle directement à Ollama, pas via le code TypeScript de la WebUI.

## Architecture

**Deux backends indépendants derrière un seul frontend Nuxt**, pas de bridge partagé :

- La **gestion des modèles** (bibliothèques Ollama et HuggingFace/pull, import GGUF local, modification/copie/renommage, presets, suppression) est 100% TypeScript dans `webui/server/`, qui appelle l'API HTTP d'Ollama (`localhost:11434`) directement. Il n'y a volontairement aucun bridge Python ici — `benchmark_tool/client/ollama_client.py` n'est *pas* utilisé pour ça.
- Le **benchmark** est piloté par `webui/server/services/benchmark.service.ts`, qui fait un `spawn()` de `benchmark_tool/benchmark.py` en sous-processus (variable d'env `PYTHON_BIN`, défaut `python3`) et stream son stdout (NDJSON, un événement JSON par ligne — voir `--stream-json`) vers le client. `benchmark_tool/client/ollama_client.py` (déplacé de la racine le 14/12 : il ne sert qu'au benchmark) est un client minimal, exposant `list_models()` et `chat()` (dont le dernier morceau porte les durées d'Ollama : génération, chargement, lecture du prompt — utilisées pour le tok/s et le TTFT) (avec un paramètre `images=` réservé pour une catégorie de benchmark `vision` pas encore écrite).

**Second moteur, llama.cpp** (pour comparer, en ligne de commande pour l'instant) : `llama-server` en mode routeur dans Docker (`Llama.cpp/`, port 11435, `LLAMACPP_BASE_URL`), un preset par modèle dans `models.ini`, pointant vers les blobs d'Ollama (montés en lecture seule : pas de copie — supprimer le modèle dans Ollama casse le preset). Intérêt : `n-cpu-moe` (experts des MoE en RAM, attention et cache KV sur le GPU), qu'Ollama ne propose pas. `client/llamacpp_client.py` a la même interface qu'`client/ollama_client.py` et traduit le format OpenAI (réflexion dans `reasoning_content`, coupée par `chat_template_kwargs.enable_thinking`, appels d'outils reçus en morceaux à recoller, durées dans `timings`, chargement mesuré via `/props?model=…` qui charge le preset). Avec `--backend llamacpp`, le **juge reste dans Ollama**, les résultats s'appellent `llama.cpp/<preset>` et portent `backend` (version, réglages du preset) et `ollama_model` (même blob dans Ollama) — gardés au comparatif à côté du résultat Ollama du même modèle ; le Comparatif affiche le fournisseur en badge (nom sans le préfixe) et considère un preset installé tant que son `ollama_model` l'est ; un renommage dans la WebUI met aussi à jour les `ollama_model`. Le contexte est celui du preset (`ctx-size`), pas celui de la requête.

Cette séparation (Nitro → Ollama direct pour la gestion des modèles, Nitro → spawn Python pour le benchmark) est une divergence volontaire par rapport à un plan initial faisant tout passer par `ollama_client.py` ; ne pas réintroduire de bridge Python pour la gestion des modèles.

### Structure de `webui/` (Nuxt 4 + Vue 3 + Tailwind v4)

- `app/pages/` — pages routées : `webui.vue` (chat manuel), `models.vue`, `benchmark.vue`, `settings.vue`, `plugins.vue` (MCP / Agents / Skills / Commandes du harnais, onglets vides en attendant l'étape 8), `logs.vue` (le monitoring est dans la barre globale `Monitoring.vue`, visible sur toutes les pages)
- `app/components/` — composants UI, **rangés par page** dans `benchmark/`, `chat/`, `models/` et `layout/` (barre latérale, monitoring), `Modal.vue` (cadre commun des fenêtres) et `Tabs.vue` (onglets des pages Benchmark et Paramétrage, navigation au clavier ; l'onglet courant est dans l'adresse, `?tab=…`, via `useTabQuery.js`) à la racine. `nuxt.config.ts` règle `pathPrefix: false` : un composant garde son nom de fichier quel que soit son dossier (`<LibrarySearchModal>`, pas `<ModelsLibrarySearchModal>`) — deux fichiers ne peuvent donc pas porter le même nom. On y trouve notamment la famille du benchmark — page en trois onglets Tests (`BenchmarkRunner.vue`) / Comparatif (`BenchmarkComparisonView.vue`, avec les suggestions par usage de `useModelSuggestions.js`) / Runs (`BenchmarkRunsView.vue`) — et ses modales (`BenchmarkResultsModal.vue`, `BenchmarkRunViewModal.vue`, `BenchmarkModelTestsModal.vue`, `TestsManagerModal.vue`) et les modales de gestion de modèles (`LibrarySearchModal.vue` pour la bibliothèque Ollama, `HuggingFaceModal.vue` + `HuggingFaceRepo.vue` + `GgufImport.vue` pour HuggingFace et l'import de GGUF local, `ModelDetailsModal.vue` + `ModelParametersEditor.vue` pour la fiche d'un modèle — modification des paramètres, copie, renommage, presets —, `LoadedModelsModal.vue`) et celles du chat (`ChatMessage.vue`, `ChatSettings.vue`, `ChatConversationList.vue`)
- `app/composables/` — logique réactive partagée (`useModels.js`, `useChat.js`, `useBenchmarkRun.js`, `useBenchmarkFormat.js`, `useTestCategories.js`, `useHardware.js`, `useSystem.js`)
- `server/api/` — endpoints HTTP Nitro, groupés par domaine (`benchmark/`, `chat/`, `import/`, `library/`, `model/`, `modelfiles/`)
- `server/services/` — la logique réelle derrière chaque groupe d'API (`ollama.service.ts`, `chat.service.ts`, `benchmark.service.ts`, `import.service.ts`, `library.service.ts`, `modelfile.service.ts`, `logs.service.ts`, `results.service.ts`, `testsBank.service.ts`)
- `server/types/` — types TS partagés (`benchmark.ts`, `library.ts`)
- Réglages de la WebUI, page Paramétrage en trois onglets — Général (URL d'Ollama, modèle de chat par défaut de la page WebUI), Benchmark (juge et options par défaut), Ollama (configuration du serveur, lecture seule) ; chaque onglet n'enregistre que ses champs, un point signale ceux qui ont des modifications non enregistrées : `server/services/settings.service.ts`, fichier `webui/.data/settings.json` (non suivi par git). **Toujours appeler Ollama via `getOllamaUrl('/api/…')`**, jamais une URL `localhost:11434` en dur ; le benchmark Python la reçoit par `OLLAMA_BASE_URL`

Le **chat** (page WebUI) : `POST /api/chat` relaie vers `/api/chat` d'Ollama et renvoie son flux NDJSON tel quel ; l'état vit dans `useChat.js` (niveau module, survit à un changement de page) ; chaque conversation est enregistrée en entier après chaque réponse dans `webui/.data/conversations/<id>.json` (non suivi par git). Le Markdown des réponses passe par `app/utils/markdown.js` (`markdown-it` avec `html: false` — le HTML écrit par un modèle n'est jamais interprété, ne pas l'activer : le rendu part dans un `v-html` — et `highlight.js`).

**Pause d'un benchmark** : Ollama ne sait pas suspendre une génération, donc pause = noter les tests restants (le serveur suit le plan du run qu'il a lancé et les `test_result` reçus) dans `webui/.data/paused-run.json` puis arrêter le script ; `benchmark.py` enregistre le run après **chaque test** (`on_progress`), seul le test en cours est perdu. Reprise = `POST /api/benchmark/run` avec `resume: true` (plan, réglages et juge relus dans le fichier), même après un redémarrage.

Les endpoints qui streament (progression du pull de modèle, lancement de benchmark, chat) utilisent du NDJSON sur POST avec `fetch().body.getReader()` côté client, pas SSE/`EventSource`. Pour détecter une annulation côté serveur, écouter `event.node.res.on('close')`, **jamais** `req.on('close')` (émis dès la lecture du corps de la requête, avant l'annulation).

### Particularités de l'API Ollama à connaître

`/api/create` (constaté sous Ollama 0.31.1) n'accepte ni `from: "<chemin disque arbitraire>"` ni un `modelfile:` en texte brut. Le flux qui fonctionne : hash SHA256 du GGUF → upload en tant que blob (`POST /api/blobs/sha256:<digest>`) → appel à `/api/create` avec `files: {"model.gguf": "sha256:<digest>"}` pour l'import GGUF, ou `from: "<modèle existant>"` + `parameters`/`system` structurés pour modifier/copier/renommer un modèle (Ollama **fusionne** les paramètres envoyés avec ceux du modèle : impossible d'en supprimer un par cette voie). Les modèles HuggingFace se tirent directement avec `/api/pull` sur `hf.co/<user>/<repo>:<quant>`. HuggingFace refuse : les GGUF découpés, les noms de quantification hors llama.cpp (`Q3_K`/`Q4_K`/`Q5_K` sans `_S`/`_M`, `Q4_K_L`…`Q6_K_L` de bartowski), et tout tag qui ne désigne qu'un fichier annexe (`mmproj`, `imatrix`, brouillons `dflash-`/`dspark-`/`mtp-`) — règles dans `getHfRepo()` (`library.service.ts`), qui marque ces quantifications `unavailable` avec la raison. Ollama enregistre un nom de modèle avec la partie avant « : » en minuscules (« Qwen4:35b-Q4_K_S » → « qwen4:35b-Q4_K_S ») : après création/renommage, relire le nom réel dans `/api/tags` (`storedName()` dans `modelfile.service.ts`) avant de s'en servir comme clé (comparatif).

### Configuration d'Ollama sur cette machine

Ollama tourne dans **Docker** (conteneur `ollama`, d'où les chemins `/root/.ollama/…` et les fichiers appartenant à root dans `~/.ollama`). Sa configuration (variables `OLLAMA_*`) est lue par `server/services/ollamaConfig.service.ts` (`docker inspect`, sinon systemd) et affichée dans Paramétrage. Points qui comptent : `OLLAMA_KV_CACHE_TYPE=q8_0` + `OLLAMA_FLASH_ATTENTION=1` (KV cache deux fois plus petit qu'en f16 — pris en compte par l'estimation mémoire), `OLLAMA_KEEP_ALIVE=30m`. L'environnement du conteneur contient aussi des secrets d'autres services : ne jamais en exposer d'autres variables que la liste fixe du service.

### Système de design

Le travail UI doit suivre la charte graphique BeaverCode (palette sombre et chaude, couleurs de marque orange/vert, bordures avec ombre dure 2px style "sticker", typographie à trois rôles — Space Grotesk/Inter/JetBrains Mono). La spec est appliquée par le sous-agent `beavercode-design` — à utiliser pour tout travail sous `webui/app/components/` ou `webui/app/pages/`. Les tokens de marque sont câblés dans le bloc `@theme` de `webui/app/assets/css/main.css`, et l'UI n'utilise plus aucune couleur Tailwind par défaut (passe globale du 19/11). Règles issues de cette passe : le focus clavier passe par **une seule** règle `:focus-visible` globale dans `main.css` (ne pas ajouter de classes `focus-visible:outline-*` par élément) ; `text-bc-text-muted` (~2,9:1, sous le seuil AA) est réservé au décoratif (placeholders, états désactivés, icônes, séparateurs) — tout texte à lire est au moins en `text-bc-text-secondary`.

### Outil de benchmark (`benchmark_tool/`, Python, suivi par git sauf `results/` et `leaderboard*.json`)

- `benchmark.py` — point d'entrée CLI et logique de scoring ; `client/` — clients HTTP d'Ollama et de llama-server (importés en `client.ollama_client`, `client.llamacpp_client`) (règles + juge LLM optionnel via `benchmark-judge:latest`, surchargeable avec `BENCHMARK_JUDGE`)
- `lib/config.py` — réglages par défaut surchargeables par variable d'env (`OLLAMA_BASE_URL`, `BENCHMARK_TEMPERATURE`, `BENCHMARK_NUM_CTX`, `BENCHMARK_NUM_PREDICT`, `BENCHMARK_SEED`, `BENCHMARK_THINKING_TIME_LIMIT`) ; les quatre options de génération sont aussi surchargeables en CLI (`--temperature`, `--num-ctx`, `--num-predict`, `--seed`, passés par la WebUI) et enregistrées avec chaque résultat (`options` du run, du modèle et de chaque test). Le juge garde des réglages fixes (`JUDGE_OPTIONS`). Chaque test enregistre aussi les conditions de mesure (`with_conditions()`) : le profil d'alimentation (`power`, `power_state()`) — les tok/s ne se comparent qu'à profil égal (~25 % de moins en `low-power`) — et la version d'Ollama (`ollama_version`, lue une fois par run ; absente des tests d'avant le 25/11, tous en 0.31.1 ; Ollama est passé en 0.40.18 ce jour-là), et la mémoire vive (`ram`, `memory_state()` : total, barrettes et fréquence lues sans root via `udevadm info -e` ; absente des tests d'avant le 12/12, tous faits avec 24 Go (16 + 8 Go, tout à 2400 MT/s, 8 Go en simple canal) — passage ce jour-là à 2 × 16 Go DDR4-3200, qui accélère les MoE et les modèles plus gros que la VRAM)
- **`tool_calls` arrive sur le morceau du flux qui contient l'appel, pas sur le chunk final** (vide) : toujours les cumuler sur tout le flux (`run_prompt()`)
- `lib/tests_bank.py` — charge `lib/tests_bank.json`, les cas de test par catégorie (code, chat, reasoning, security, code_style, tool_calling, vision, thinking, rag…), aussi édités depuis la WebUI (« Gérer les tests »). Les tests `thinking` (modèles ayant la capacité) sont vérifiés exactement sur la ligne `ANSWER:` (`expected_answer`, sans juge) et passés deux fois, réflexion activée puis coupée (`think` d'Ollama, `run_thinking_test()`), chaque passage plafonné à 5 min après le premier token (`time_limit_sec` de `run_prompt()`). Les tests `rag` envoient des extraits de documents **inventés** (`passages`) dans le message système au format d'AnythingLLM (`[CONTEXT n]:` … `[END CONTEXT n]`, précédés des consignes de `gemma4-rag`, `RAG_SYSTEM_PROMPT`) et sont notés par règles sans juge (`score_rag()`) : faits attendus (`checks.rules`, « a|b » = l'un ou l'autre), faits inventés ou du mauvais extrait (`checks.forbidden`), refus attendu (`expect_refusal`, phrase « Je ne trouve pas cette information »). Un test d'une autre catégorie peut aussi être noté par règles seules (`rules_only`, `score_rules_only()`, mêmes règles « a|b » que le RAG) : c'est le cas des 4 tests de vision ajoutés le 14/12 (capture de terminal, de code, de formulaire, facture scannée — images générées, contenu inventé), où le juge, qui ne voit pas l'image, notait faux. Les mots-clés ne doivent pas contenir de virgule : le formulaire « Gérer les tests » les découpe aux virgules
- `lib/metrics.py`, `lib/exports.py` — scoring/métriques et export des résultats
- Le juge `benchmark-judge:latest` est construit sur le **blob de qwen2.5:3b** avec `num_gpu 0` : Ollama ne gardant qu'un runner par blob, qwen2.5:3b testé est rechargé sur le CPU après chaque passage du juge — ses tok/s sont faussés (pas ses notes).
- Le modèle juge doit être texte seul — un juge multimodal (ex. basé sur `gemma4:e4b`) plante lors de l'offload CPU du projecteur vision (bug connu llama.cpp/Ollama).

## Notes issues du contexte précédent

- La gestion des modèles (import/création/suppression) est volontairement TypeScript uniquement ; ne pas suggérer de la passer en Python pour "cohérence de stack" — c'est déjà tranché.
- Il n'y a pas de dossier `models/` — supprimé ; les modèles HuggingFace se téléchargent depuis la fenêtre HuggingFace de la WebUI (pull direct `hf.co/…`), les GGUF locaux s'importent depuis cette même fenêtre (`GgufImport.vue`) vers `~/.ollama/gguf/`. `~/.ollama/modelfiles/` contient des presets de paramètres (sans `FROM`) chargés depuis la fiche d'un modèle.
