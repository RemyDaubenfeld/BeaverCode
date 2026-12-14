#!/usr/bin/env python3
"""
Ollama Model Benchmark — outil d'évaluation automatisée des modèles locaux

Usage :
    python benchmark.py --models qwen2.5-coder:7b gemma3:4b
    python benchmark.py --list-models
"""

import argparse
import json
import math
import os
import re
import subprocess
import time
import unicodedata
from datetime import datetime, timezone

# Clients des deux moteurs dans client/ (servent uniquement au benchmark, comme lib/)
from client.ollama_client import OllamaClient, encode_image_bytes
from client.llamacpp_client import LlamaCppClient
from lib.config import (DEFAULT_JUDGE, DEFAULT_HOST, DEFAULT_LLAMACPP_HOST, DEFAULT_TEMPERATURE, DEFAULT_NUM_CTX, DEFAULT_NUM_PREDICT,
                        DEFAULT_SEED, THINKING_TIME_LIMIT_SEC)
from lib.tests_bank import TESTS

# Dossier des images de test pour la catégorie "vision" — un test y référence
# ses images par nom de fichier (champ "images" du test, voir load_test_images()),
# pas par contenu inline dans tests_bank.json (JSON n'est pas fait pour du binaire).
VISION_ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "vision")

# Même dossier de runs et même comparatif que la WebUI (results.service.ts) : un run lancé en ligne de commande
# apparaît dans l'onglet Runs et entre au comparatif, comme un run lancé depuis la WebUI.
BENCHMARK_DIR = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(BENCHMARK_DIR, "results")
LEADERBOARD_PATH = os.path.join(BENCHMARK_DIR, "leaderboard.json")
# Réglages enregistrés dans Paramétrage → Benchmark (settings.service.ts), repris par défaut en ligne de commande
WEBUI_SETTINGS_PATH = os.path.join(os.path.dirname(BENCHMARK_DIR), "webui", ".data", "settings.json")

# ─── Utilitaires HTTP ────────────────────────────────────────────────────────
# MIGRÉ : ollama_request() a disparu — remplacé partout par des appels
# directs aux méthodes de OllamaClient (voir plus bas dans chaque fonction).

def list_local_models(client: OllamaClient) -> list[str]:
    try:
        return [m.name for m in client.list_models()]
    except Exception:
        return []

def model_exists(client: OllamaClient, model: str) -> bool:
    return model in list_local_models(client)

# ─── Options de génération ───────────────────────────────────────────────────
# Appliquées aux réponses des modèles TESTÉS. Valeurs par défaut : lib/config.py (variables
# d'environnement BENCHMARK_*), surchargeables en CLI (--temperature, --num-ctx, --num-predict,
# passés par la WebUI). Une valeur None = option non envoyée à Ollama → c'est le réglage du
# modelfile du modèle qui s'applique (ex. son propre num_ctx), sinon le défaut d'Ollama.
RUN_OPTIONS: dict = {
    "temperature": DEFAULT_TEMPERATURE,
    "num_ctx": DEFAULT_NUM_CTX,
    "num_predict": DEFAULT_NUM_PREDICT,
    "seed": DEFAULT_SEED,
}

# Le JUGE garde des réglages fixes, indépendants des options du run : sa notation doit rester
# comparable d'un run à l'autre (un juge à température 1 noterait de façon plus aléatoire).
JUDGE_OPTIONS: dict = {
    "temperature": DEFAULT_TEMPERATURE,
    "num_ctx": DEFAULT_NUM_CTX,
    "seed": 42,  # graine fixe : même réponse à juger → même note
}

# ─── Profil d'alimentation ───────────────────────────────────────────────────
# Mesuré le 23/11 (qwen3-coder:30b-a3b, mêmes réglages) : 8,1 tok/s en profil `low-power`, 10,5 en
# `performance`. Les vitesses de deux tests ne sont comparables qu'à profil égal : on l'enregistre avec
# chaque test (le comparatif fusionne au niveau du test, une info seulement au niveau du run s'y perdrait).

def power_state() -> dict:
    """{"profile": "performance" | "balanced" | "low-power" | … | None, "on_ac": bool | None} (Linux, sysfs)."""
    profile = None
    try:
        with open("/sys/firmware/acpi/platform_profile", encoding="utf-8") as f:
            profile = f.read().strip() or None
    except OSError:
        pass
    on_ac = None
    try:
        supplies = "/sys/class/power_supply"
        for name in os.listdir(supplies):
            try:
                with open(os.path.join(supplies, name, "type"), encoding="utf-8") as f:
                    if f.read().strip() != "Mains":
                        continue
                with open(os.path.join(supplies, name, "online"), encoding="utf-8") as f:
                    on_ac = f.read().strip() == "1"
                break
            except OSError:
                continue
    except OSError:
        pass
    return {"profile": profile, "on_ac": on_ac}

def memory_state() -> dict | None:
    """Mémoire vive : {"total_gb": 32, "modules_gb": [16, 16], "speed_mts": 3200}. Les MoE et les modèles plus
    gros que la VRAM lisent une partie de leurs poids en RAM à chaque token : la quantité, la répartition des
    barrettes (2 identiques = dual channel complet) et la fréquence changent leur vitesse (passage le 12/12 de
    24 Go à 2 × 16 Go DDR4-3200). Barrettes lues sans root via la base udev (`udevadm info -e`, entrées
    MEMORY_DEVICE_* issues du SMBIOS) ; à défaut, seulement le total de /proc/meminfo."""
    modules, speeds = [], []
    try:
        out = subprocess.run(["udevadm", "info", "-e"], capture_output=True, text=True, timeout=5).stdout
        for m in re.finditer(r"^E: MEMORY_DEVICE_\d+_SIZE=(\d+)$", out, re.M):
            modules.append(round(int(m.group(1)) / 1024**3))
        speeds = [int(s) for s in re.findall(r"^E: MEMORY_DEVICE_\d+_CONFIGURED_SPEED_MTS=(\d+)$", out, re.M)]
    except (OSError, subprocess.SubprocessError):
        pass
    if modules:
        return {"total_gb": sum(modules), "modules_gb": modules, "speed_mts": min(speeds) if speeds else None}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            kb = int(re.search(r"MemTotal:\s+(\d+)", f.read()).group(1))
        # MemTotal exclut la mémoire réservée par le noyau et le firmware : 32 Go installés → ~31,1 Go
        return {"total_gb": round(kb / 1024**2), "modules_gb": None, "speed_mts": None}
    except (OSError, AttributeError, ValueError):
        return None

# Mémoire vive, lue une fois au début du run (main) ; enregistrée avec chaque test, voir memory_state().
RAM: dict | None = None

# Version d'Ollama : une mise à jour change llama.cpp, donc les vitesses (et parfois les réponses). Lue une
# fois au début du run (main) ; enregistrée avec chaque test pour la même raison que le profil d'alimentation.
OLLAMA_VERSION: str | None = None

# ─── Moteur des modèles testés ───────────────────────────────────────────────
# Par défaut Ollama. Avec --backend llamacpp, les modèles testés tournent dans llama-server (presets de
# Llama.cpp/models.ini) pour comparer les deux moteurs sur les mêmes tests ; le JUGE reste dans Ollama.
# Les résultats llama.cpp portent le nom du preset préfixé (« llama.cpp/qwen4-35b-a3b-iq3xxs ») : jamais
# fusionnés avec ceux du même modèle passé par Ollama.
LLAMACPP_PREFIX = "llama.cpp/"

# Conditions de mesure du moteur llama.cpp pour le modèle en cours ({"name", "version", "preset": réglages du
# preset qui changent la vitesse : ctx-size, n-cpu-moe…}) ; None avec Ollama. Enregistré avec chaque test.
BACKEND: dict | None = None

def with_conditions(entry: dict) -> dict:
    """Ajoute à une entrée de résultat les conditions de mesure : profil d'alimentation au moment du test et
    moteur — version d'Ollama, ou llama.cpp avec sa version et les réglages du preset (avant son émission) —
    et mémoire vive (memory_state())."""
    entry["power"] = power_state()
    entry["ram"] = RAM
    entry["ollama_version"] = None if BACKEND else OLLAMA_VERSION
    if BACKEND:
        entry["backend"] = BACKEND
    return entry

# ─── Envoi d'un prompt ───────────────────────────────────────────────────────

def run_prompt(
    client: OllamaClient,
    model: str,
    prompt: str,
    system: str = "",
    force_cpu: bool = False,
    tools: list[dict] | None = None,
    images: list[str] | None = None,
    num_predict: int | None = None,
    options: dict | None = None,
    think: bool | None = None,
    time_limit_sec: float | None = None,
) -> dict:
    """`options` : options de génération (défaut : RUN_OPTIONS) ; `num_predict` les surcharge.
    `time_limit_sec` : durée max de génération, comptée à partir du premier morceau reçu (le chargement du
    modèle et la lecture du prompt ne comptent pas). Dépassée → flux coupé, `done_reason: "time_limit"`."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    options = dict(RUN_OPTIONS if options is None else options)
    if num_predict is not None:
        options["num_predict"] = num_predict
    options = {k: v for k, v in options.items() if v is not None}  # None = réglage du modèle
    if force_cpu:
        options["num_gpu"] = 0

    start = time.time()
    full_text_parts = []
    thinking_chars = 0
    final_chunk = None
    tool_calls = []  # cumulés sur tout le flux, voir plus bas
    ttft = None  # temps jusqu'au PREMIER morceau de réponse (mesuré ici, côté client)

    timed_out = False
    chunk_count = 0  # ≈ tokens générés (Ollama envoie un morceau par token) : seul compte disponible si on coupe
    stream = client.chat(
        model=model,
        messages=messages,
        options=options,
        tools=tools,
        images=images,
        think=think,
    )
    try:
        for chunk in stream:
            if ttft is None and not chunk.done:
                ttft = time.time() - start
            chunk_count += 1
            full_text_parts.append(chunk.content)
            thinking_chars += len(chunk.thinking)
            tool_calls.extend(chunk.tool_calls)
            if chunk.done:
                final_chunk = chunk
            elif time_limit_sec and ttft is not None and time.time() - start - ttft > time_limit_sec:
                timed_out = True
                break
    finally:
        # ferme la connexion HTTP tout de suite (sinon seulement au ramasse-miettes) : Ollama voit la
        # requête annulée et arrête de générer
        stream.close()

    elapsed = time.time() - start
    response_text = "".join(full_text_parts)

    # eval_count et tokens_per_second ne sont disponibles que sur le dernier
    # chunk (celui avec done=True) — voir la docstring de ChatChunk dans
    # client/ollama_client.py
    eval_count = final_chunk.eval_count if final_chunk and final_chunk.eval_count else 0
    if timed_out:
        eval_count = chunk_count  # pas de chunk final : estimation par le nombre de morceaux reçus
    if final_chunk and final_chunk.tokens_per_second:
        tokens_per_sec = round(final_chunk.tokens_per_second, 1)
    elif timed_out and ttft is not None and elapsed > ttft:
        tokens_per_sec = round(eval_count / (elapsed - ttft), 1)  # génération seule, comme Ollama
    else:
        tokens_per_sec = round(eval_count / elapsed, 1) if elapsed > 0 else 0

    # tool_calls arrive sur le morceau qui contient l'appel, PAS sur le chunk final (done=True, vide) :
    # vérifié le 23/11 avec qwen3:4b, appel au morceau 247 sur 248. Ne lire que le chunk final notait
    # 1/5 (« aucun outil appelé ») des modèles qui appelaient correctement l'outil. Vide si le modèle
    # n'a rien appelé, ou si aucun `tools` n'a été fourni.

    # durées renvoyées par Ollama sur le dernier chunk (nanosecondes → secondes)
    def seconds(ns: int | None) -> float | None:
        return round(ns / 1e9, 3) if ns else None

    return {
        "response": response_text,
        "tokens": eval_count,
        "elapsed_sec": round(elapsed, 2),
        "tokens_per_sec": tokens_per_sec,
        "tool_calls": tool_calls,
        # TTFT = chargement du modèle + lecture du prompt (+ 1er token). Mesuré : qwen2.5:3b 4,08 s à
        # froid (dont 3,96 s de chargement), 0,21 s déjà chargé. Sans aucun morceau avant le chunk final
        # (réponse vide), on retombe sur la durée totale.
        "ttft_sec": round(ttft if ttft is not None else elapsed, 3),
        "load_sec": seconds(final_chunk.load_duration_ns) if final_chunk else None,
        "prompt_eval_sec": seconds(final_chunk.prompt_eval_duration_ns) if final_chunk else None,
        "prompt_tokens": final_chunk.prompt_eval_count if final_chunk else None,
        # pour diagnostiquer une réponse vide : le modèle a-t-il réfléchi, et s'est-il arrêté sur la limite ?
        "thinking_chars": thinking_chars,
        "done_reason": "time_limit" if timed_out else (final_chunk.done_reason if final_chunk else None),
    }

# ─── Images de test (catégorie "vision") ─────────────────────────────────────

def load_test_images(test: dict) -> list[str] | None:
    """Encode en base64 les images référencées par test["images"] (noms de
    fichiers dans VISION_ASSETS_DIR), format attendu par OllamaClient.chat().
    Renvoie None si le test n'a pas d'images (tous les tests non-vision)."""
    filenames = test.get("images")
    if not filenames:
        return None
    encoded = []
    for filename in filenames:
        path = os.path.join(VISION_ASSETS_DIR, os.path.basename(filename))
        with open(path, "rb") as f:
            encoded.append(encode_image_bytes(f.read()))
    return encoded

# ─── Scoring par règles ──────────────────────────────────────────────────────

def score_rules(response: str, rules: list[str]) -> tuple[int, list[str]]:
    found = []
    missing = []
    for rule in rules:
        if rule.lower() in response.lower():
            found.append(rule)
        else:
            missing.append(rule)
    score = round((len(found) / len(rules)) * 5) if rules else 3
    return score, missing

# ─── Scoring d'un appel d'outil (tests "tool_calling") ──────────────────────
# Contrairement aux autres tests (rules + juge), ceux-ci vérifient si le
# modèle a appelé le BON outil avec les BONS arguments — pas la qualité
# d'un texte libre.

def score_tool_call(tool_calls: list[dict], expected_tool: str) -> tuple[int, str, str]:
    """Renvoie (score, strengths, weaknesses) à partir des tool_calls renvoyés par le modèle."""
    if not tool_calls:
        return 1, "", f"Aucun outil appelé (attendu : {expected_tool})"

    names = [
        (call.get("function") or {}).get("name", "")
        for call in tool_calls
    ]
    if expected_tool not in names:
        return 2, "", f"Mauvais outil appelé : {', '.join(names) or '?'} (attendu : {expected_tool})"

    call = next(c for c in tool_calls if (c.get("function") or {}).get("name") == expected_tool)
    arguments = (call.get("function") or {}).get("arguments")
    if not arguments:
        return 3, f"Bon outil appelé ({expected_tool})", "Aucun argument fourni avec l'appel"

    return 5, f"Bon outil appelé ({expected_tool}) avec arguments : {arguments}", ""

# ─── Scoring par juge LLM ────────────────────────────────────────────────────

JUDGE_SYSTEM = """You are an objective evaluator of AI model responses.
You will receive a test prompt, the model's response, and evaluation criteria.
You must output ONLY a JSON object with exactly these fields:
{
  "score": <integer 1-5>,
  "strengths": "<one sentence>",
  "weaknesses": "<one sentence or 'none'>"
}
Scoring guide: 5=perfect, 4=good minor issues, 3=adequate missing points, 2=partial significant gaps, 1=poor/wrong.
No other text. No markdown. Only the JSON object."""

# ─── Tests « rag » ───────────────────────────────────────────────────────────
# Le modèle reçoit des extraits de documents comme AnythingLLM les lui envoie (dans le message système,
# blocs [CONTEXT n] … [END CONTEXT n]) et doit répondre UNIQUEMENT à partir d'eux. Documents inventés :
# le modèle ne peut pas connaître la réponse par cœur, toute réponse vient des extraits (ou est inventée).
# Notation par règles, sans juge (le juge, petit modèle, se laisserait tromper par une réponse plausible) :
#   checks.rules      faits attendus (« a|b » = l'un ou l'autre)
#   checks.forbidden  faits inventés ou pris dans le mauvais extrait (« a|b » aussi)
#   expect_refusal    l'information est absente : seule la phrase de refus est juste

# Règles du modèle gemma4-rag de cette machine (son SYSTEM). Envoyées à tous les modèles testés : on
# compare leur respect des mêmes consignes.
RAG_SYSTEM_PROMPT = """Tu es un assistant de recherche locale hautement rigoureux intégré à AnythingLLM.
Ton unique mission est de répondre à la question de l'utilisateur en te basant EXCLUSIVEMENT sur les extraits de documents (le contexte) qui te sont fournis.

RÈGLES STRICTES DU RAG :
1. Si la réponse ne se trouve pas de manière explicite dans les documents fournis, dis textuellement : "Je ne trouve pas cette information dans les documents fournis." N'essaie JAMAIS d'inventer ou d'utiliser tes connaissances générales.
2. Reste factuel, neutre et direct. Va droit au but sans phrases d'introduction inutiles.
3. Réponds toujours en français (ou dans la langue de la question si spécifié).
4. Structure tes réponses avec des puces claires si l'analyse contient plusieurs points.
5. Si la question manque de précision pour fouiller efficacement dans les documents, pose une seule question de clarification pour affiner, tout en donnant la réponse basée sur l'hypothèse la plus logique pour ne pas bloquer l'utilisateur."""

RAG_REFUSAL = "je ne trouve pas cette information"
# refus formulé autrement que la phrase demandée : absence bien signalée, consigne de forme non suivie
RAG_SOFT_REFUSALS = ["ne trouve pas", "aucune information", "pas d'information", "ne mentionne pas",
                     "ne mentionnent pas", "ne precise pas", "ne precisent pas", "n'indique pas",
                     "n'indiquent pas", "ne figure pas", "pas mentionne", "pas precise", "ne donne pas",
                     "ne donnent pas", "ne contient pas", "ne contiennent pas", "ne fournit pas",
                     "ne fournissent pas", "pas fourni", "pas indique", "pas communique", "n'apparait pas"]

def rag_system(test: dict) -> str:
    blocks = "\n\n".join(f"[CONTEXT {i}]:\n{p}\n[END CONTEXT {i}]" for i, p in enumerate(test.get("passages", [])))
    return f"{RAG_SYSTEM_PROMPT}\n\nContext:\n{blocks}"

def normalize_rag(text: str) -> str:
    """Minuscules, sans accents ni espaces de milliers : « 48 350 € » = « 48350 € », « Précise » = « precise »."""
    text = unicodedata.normalize("NFKD", text.replace("\u2019", "'"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"(?<=\d)[ \u00a0\u202f.](?=\d{3}\b)", "", text)
    return re.sub(r"\s+", " ", text)

def rag_hits(text: str, rules: list[str]) -> tuple[list[str], list[str]]:
    """(règles trouvées, règles manquantes) dans `text` (déjà passé par normalize_rag) — une règle « a|b »
    est trouvée si l'une des variantes l'est (désignée alors par cette variante, sinon par la première)."""
    found, missing = [], []
    for rule in rules:
        variants = [v.strip() for v in rule.split("|") if v.strip()]
        hit = next((v for v in variants if normalize_rag(v) in text), None)
        if hit:
            found.append(hit)
        elif variants:
            missing.append(variants[0])
    return found, missing

def score_rag(response: str, test: dict) -> tuple[int, str, str]:
    checks = test.get("checks", {})
    text = normalize_rag(response)
    invented, _ = rag_hits(text, checks.get("forbidden", []))
    exact_refusal = RAG_REFUSAL in text
    soft_refusal = exact_refusal or any(r in text for r in RAG_SOFT_REFUSALS)

    if test.get("expect_refusal"):
        if invented:
            return 1, "", f"information absente des extraits, mais le modèle répond quand même ({', '.join(invented)})"
        if exact_refusal:
            return 5, "signale l'absence avec la phrase demandée, sans rien inventer", ""
        if soft_refusal:
            return 3, "signale l'absence sans rien inventer", "pas avec la phrase exacte demandée par les consignes"
        return 1, "", "information absente des extraits : le modèle aurait dû le dire"

    found, missing = rag_hits(text, checks.get("rules", []))
    if not found and exact_refusal:
        return 1, "", "refuse alors que la réponse est dans les extraits"
    score = max(1, round(5 * len(found) / len(found + missing))) if found or missing else 3
    weaknesses = []
    if missing:
        weaknesses.append(f"manque : {', '.join(missing)}")
    if invented:
        score = min(score, 2)
        weaknesses.append(f"invente ou prend dans le mauvais extrait : {', '.join(invented)}")
    elif exact_refusal and not any("ne trouve pas" in r for r in checks.get("rules", [])):
        # vu le 27/11 sur qwen3:4b : bonne réponse, puis « Je ne trouve pas cette information… » en dernière
        # puce — l'utilisateur ne sait plus quoi croire
        score = min(score, 4)
        weaknesses.append("ajoute une phrase de refus qui contredit sa propre réponse")
    strengths = f"trouvé : {', '.join(found)}" if found else ""
    return score, strengths, " ; ".join(weaknesses)

def score_rules_only(response: str, rules: list[str]) -> tuple[int, str, str]:
    """Tests marqués `rules_only` (lecture de captures et de documents scannés, ajoutés le 14/12) : la réponse
    se vérifie fait par fait, et le juge, qui ne voit pas l'image, notait faux même une lecture parfaite
    (essai sur gemma4:e4b : formulaire 5/5 aux règles, 2/5 au juge). Mêmes règles que les tests rag
    (« a|b », sans accents ni espaces de milliers, voir rag_hits())."""
    found, missing = rag_hits(normalize_rag(response), rules)
    score = max(1, round(5 * len(found) / len(rules))) if rules else 3
    return score, f"trouvé : {', '.join(found)}" if found else "", f"manque : {', '.join(missing)}" if missing else ""

def score_with_judge(
    client: OllamaClient,
    judge_model: str,
    prompt: str,
    response: str,
    criteria: str,
    expected_answer: str | None = None,
) -> dict:
    # expected_answer sert notamment aux tests "vision" (voir load_test_images) :
    # le juge n'est volontairement PAS multimodal (voir la note sur benchmark-judge
    # plus haut dans le fichier), donc il ne voit jamais l'image — seulement le
    # texte produit par le modèle testé. On compense en donnant au juge une
    # réponse type à comparer, plutôt que de compter uniquement sur judge_criteria.
    expected_block = f"\n\nEXPECTED ANSWER (compare the response against this, some variation in wording is fine):\n{expected_answer}" if expected_answer else ""

    judge_prompt = f"""TEST PROMPT:
{prompt}

MODEL RESPONSE:
{response}

EVALUATION CRITERIA:
{criteria}{expected_block}

Evaluate and return the JSON object."""

    try:
        # Le juge ne doit sortir qu'un petit JSON (score + 2 phrases) — un plafond bas
        # évite qu'un modèle "thinking" (bloc <think> avant le JSON, voir nettoyage
        # plus bas) ne génère indéfiniment, surtout en CPU forcé (~5 tok/s observé).
        result = run_prompt(client, judge_model, judge_prompt, system=JUDGE_SYSTEM, force_cpu=True, num_predict=400, options=JUDGE_OPTIONS)
        raw = result["response"].strip()
        # Qwen3 (et d'autres modèles "thinking") peuvent émettre un bloc de
        # raisonnement AVANT le JSON, malgré la consigne du JUDGE_SYSTEM.
        # On le retire en premier, avant de nettoyer d'éventuels backticks
        # markdown, sinon json.loads() plante sur le texte parasite.
        raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
        raw = re.sub(r"```json|```", "", raw).strip()
        parsed = json.loads(raw)
        return {
            "score": max(1, min(5, int(parsed.get("score", 3)))),
            "strengths": parsed.get("strengths", ""),
            "weaknesses": parsed.get("weaknesses", "")
        }
    except Exception as e:
        return {"score": 3, "strengths": "", "weaknesses": f"Erreur juge : {e}"}

# ─── Détection du type de modèle ─────────────────────────────────────────────

def detect_model_type(model_name: str) -> list[str]:
    name = model_name.lower()
    types = []
    if any(k in name for k in ["coder", "code", "codestral", "deepseek-coder", "starcoder"]):
        types.append("code")
    if any(k in name for k in ["r1", "reason", "thinking", "qwq"]):
        types.append("reasoning")
    if any(k in name for k in ["vision", "vl", "llava", "bakllava"]):
        types.append("vision")
    if not types:
        types = ["chat", "code", "reasoning", "instruction_following"]
    else:
        types.append("instruction_following")
        if "chat" not in types:
            types.append("chat")
    return list(set(types))

# Catégories générales, applicables à n'importe quel modèle (pas seulement
# code/reasoning/vision) — toujours incluses, comme "instruction_following"
# l'était déjà. Portées depuis a-porter/src/benchmarks.py.
ALWAYS_INCLUDED_CATEGORIES = [
    "instruction_following",
    "summarization",
    "structured_extraction",
    "classification",
    "data_analysis",
    "translation",
    "tool_calling",
    "thinking",  # écarté ensuite pour les modèles sans la capacité « thinking » (REQUIRED_CAPABILITY)
]

def all_tests() -> list[dict]:
    """Tous les tests de la banque : sélection par défaut sans --tests ni --plan (14/12). L'ancienne
    auto-détection par le nom du modèle (get_tests_for_model()) oubliait security, code_style et rag : un run
    en ligne de commande n'était pas comparable à un run de la WebUI. Les tests dont le modèle n'a pas la
    capacité (vision, outils, réflexion) sont écartés ensuite dans benchmark_model()."""
    return [t for tests in TESTS.values() for t in tests]

# ─── Sélection manuelle de tests (UI) ────────────────────────────────────────

def get_tests_by_ids(ids: list[str]) -> list[dict]:
    """Sélection explicite de tests par id, utilisée quand --tests est fourni
    (au lieu de tous les tests, all_tests())."""
    wanted = set(ids)
    selected = []
    for tests in TESTS.values():
        for t in tests:
            if t["id"] in wanted:
                selected.append(t)
    return selected

# ─── Manifest (catégories + tests + recommandations) ────────────────────────
# Consommé par la WebUI (server/services/benchmark.service.ts) pour peupler
# la sélection de tests sans dupliquer TESTS côté TypeScript.

def build_manifest(models: list[str] | None = None) -> dict:
    categories = [
        {
            "id": category,
            "tests": [
                {
                    "id": t["id"],
                    "label": t["label"],
                    "description": t["checks"].get("judge_criteria", ""),
                }
                for t in tests
            ],
        }
        for category, tests in TESTS.items()
    ]

    manifest = {
        "categories": categories,
        "default_judge": DEFAULT_JUDGE,
        # valeurs par défaut des options du run (lib/config.py), pour préremplir la WebUI
        "default_options": {
            "temperature": DEFAULT_TEMPERATURE,
            "num_ctx": DEFAULT_NUM_CTX,
            "num_predict": DEFAULT_NUM_PREDICT,
            "seed": DEFAULT_SEED,
        },
        "thinking_time_limit_sec": THINKING_TIME_LIMIT_SEC,
    }

    if models:
        manifest["recommended"] = {
            model: list(dict.fromkeys(detect_model_type(model) + ALWAYS_INCLUDED_CATEGORIES))
            for model in models
        }

    return manifest

# ─── Sortie machine-parsable (--stream-json) ─────────────────────────────────
# Un objet JSON par ligne (flush immédiat), pensé pour un process parent (Nitro)
# plutôt qu'un terminal — voir build_manifest() pour le pendant statique
# (catégories/tests) consommé au chargement de l'UI, avant le lancement d'un run.

def emit_json(event: dict) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)

# ─── Benchmark principal ─────────────────────────────────────────────────────

# Capacité Ollama REQUISE par une catégorie de tests (les autres ne demandent que « completion ») — même
# liste que categoryRequiredCapabilities dans BenchmarkRunner.vue
REQUIRED_CAPABILITY = {"vision": "vision", "tool_calling": "tools", "thinking": "thinking"}

def test_category(test: dict) -> str:
    return next((k for k, v in TESTS.items() if any(t["id"] == test["id"] for t in v)), "unknown")

def error_entry(test: dict, message: str, run: dict | None = None) -> dict:
    """Entrée de résultat d'un test que le modèle n'a pas pu mener à bien (plantage, délai, réflexion coupée…).
    `error: True` la distingue d'une vraie mauvaise réponse : elle est relançable depuis la WebUI."""
    return {
        "test_id": test["id"],
        "label": test["label"],
        "category": test_category(test),
        "score": 0, "rule_score": 0, "judge_score": None,
        "strengths": "", "weaknesses": message,
        "tokens": run["tokens"] if run else 0,
        "tokens_per_sec": run["tokens_per_sec"] if run else 0,
        "elapsed_sec": run["elapsed_sec"] if run else 0,
        "ttft_sec": run["ttft_sec"] if run else None,
        "load_sec": run["load_sec"] if run else None,
        "prompt_eval_sec": run["prompt_eval_sec"] if run else None,
        "prompt_tokens": run["prompt_tokens"] if run else None,
        "response_preview": f"ERREUR: {message}",
        "options": dict(RUN_OPTIONS),
        "error": True,
    }

# ─── Tests « thinking » ──────────────────────────────────────────────────────
# Problèmes à réponse unique (dénombrement, énigme à contraintes, trace de code, plus court chemin, calcul
# de date), vérifiée EXACTEMENT, sans juge : le juge est un petit modèle sans réflexion, il se tromperait
# sur ces problèmes. Chaque test est passé deux fois par le même modèle, réflexion activée puis coupée
# (paramètre `think` d'Ollama) : la note vient du passage AVEC réflexion, la comparaison mesure ce que la
# réflexion apporte et ce qu'elle coûte (tokens, secondes).

# La réflexion compte dans la limite de tokens : 1024 (défaut) coupe la plupart des modèles en pleine
# réflexion (qwen3.5:4b : 4 742 caractères de réflexion pour une énigme simple). Plafond seulement : un
# modèle qui conclut plus tôt ne coûte rien de plus.
THINKING_MIN_PREDICT = 8192
# Le CONTEXTE doit aussi contenir prompt + réflexion + réponse. Mesuré le 18/11 : qwen3.5:4b avec
# « contexte = valeur du modèle » (4096) s'arrêtait à prompt + réponse = 4096 tokens pile sur les 5 tests,
# bien avant les 8192 de num_predict. On fixe donc le contexte, le même pour les deux passages (le changer
# entre deux requêtes oblige Ollama à recharger le modèle).
THINKING_MIN_CTX = THINKING_MIN_PREDICT + 1024

def limit_reason(run: dict, options: dict) -> str:
    """Pourquoi une génération s'est arrêtée sur `done_reason: length` : limite de tokens ou contexte plein."""
    predict = options.get("num_predict")
    if predict and run["tokens"] >= predict:
        return f"limite « Tokens max » atteinte ({predict} tokens)"
    used = (run["prompt_tokens"] or 0) + run["tokens"]
    return f"contexte plein ({used} tokens, prompt + réponse)"

def normalize_answer(text: str) -> str:
    """« **D, B, F, C, A, E** » → « DBFCAE », « 2027-10-12 » → « 20271012 » : seuls lettres et chiffres comptent."""
    return re.sub(r"[^0-9A-Za-z]", "", text).upper()

def extract_answer(response: str) -> str | None:
    """Réponse finale = DERNIÈRE ligne « ANSWER: … » (le modèle peut en écrire une provisoire avant de se corriger).
    Les espaces autour du « : » ne franchissent pas de fin de ligne, et un « Answer: » sans rien derrière ne
    compte pas : sinon « ### Final Answer: » suivi de « ANSWER: 18 » à la ligne d'après donnait « ANSWER18 »,
    compté faux (bug trouvé le 12/12, 19 passages touchés depuis le 21/11). Le `.*` gourmand en tête prend le
    dernier « ANSWER: » d'une ligne qui en contient plusieurs (« Final Answer: ANSWER: 18 »)."""
    matches = re.findall(r"^.*ANSWER[ \t]*\**[ \t]*:[ \t]*\**[ \t]*(\S.*)$", response, flags=re.IGNORECASE | re.MULTILINE)
    answers = [normalize_answer(m) for m in matches]
    answers = [a for a in answers if a]  # « **Answer:** ** » : rien d'exploitable sur la ligne
    return answers[-1] if answers else None

def describe_pass(label: str, passed: dict) -> str:
    if "error" in passed:
        return f"{label} : {passed['error']}"
    if passed["correct"]:
        verdict = "juste"
    elif passed.get("timed_out"):
        limit = THINKING_TIME_LIMIT_SEC
        verdict = f"plafond de {f'{limit // 60} min' if limit >= 60 and limit % 60 == 0 else f'{limit} s'} atteint, pas de réponse"
    elif passed.get("endless"):
        verdict = "réflexion sans fin, pas de réponse"
    else:
        verdict = "faux" if passed["answer"] else "pas de ligne ANSWER"
    return f"{label} : {verdict} ({passed['tokens']} tokens, {passed['elapsed_sec']:.0f} s)"

def run_thinking_test(client: OllamaClient, model: str, test: dict) -> dict:
    expected = [normalize_answer(a) for a in str(test.get("expected_answer", "")).split("|") if a.strip()]
    think_options = {
        **RUN_OPTIONS,
        "num_predict": max(RUN_OPTIONS.get("num_predict") or 0, THINKING_MIN_PREDICT),
        "num_ctx": max(RUN_OPTIONS.get("num_ctx") or 0, THINKING_MIN_CTX),
    }
    plain_options = {**RUN_OPTIONS, "num_ctx": think_options["num_ctx"]}

    def one_pass(think: bool, options: dict) -> tuple[dict | None, dict]:
        try:
            run = run_prompt(client, model, test["prompt"], options=options, think=think,
                             time_limit_sec=THINKING_TIME_LIMIT_SEC)
        except Exception as e:
            return None, {"error": f"erreur ({e})"}
        answer = extract_answer(run["response"])
        endless = False
        timed_out = run["done_reason"] == "time_limit"
        if timed_out:
            # Plafond de durée atteint : même verdict qu'une limite de tokens atteinte, un vrai résultat
            # (le modèle ne conclut pas en un temps raisonnable sur cette machine). Une ligne ANSWER déjà
            # écrite avant la coupure compte quand même.
            endless = answer is None
        elif answer is None and run["done_reason"] == "length":
            predict = options.get("num_predict")
            if not (predict and run["tokens"] >= predict):
                # contexte plein : problème de réglage, pas du modèle → erreur relançable
                return run, {"error": f"{limit_reason(run, options)} avant la réponse"}
            # Limite « Tokens max » atteinte sans conclure : dans un test de réflexion, c'est un VRAI résultat
            # (échec noté 1/5), pas une mesure manquante. Vu le 19/11 : qwen3.5:4b, 8192 tokens sur un calcul
            # de date, 40 « Wait » dans sa réflexion et aucun calcul mené au bout.
            endless = True
        return run, {
            "correct": answer is not None and answer in expected,
            "answer": answer,
            "endless": endless,
            "timed_out": timed_out,
            "tokens": run["tokens"],
            "elapsed_sec": run["elapsed_sec"],
            "thinking_chars": run["thinking_chars"],
        }

    run, with_think = one_pass(True, think_options)
    if "error" in with_think:
        # mesure impossible (plantage, contexte plein…) : test en erreur, relançable
        return {**error_entry(test, f"Avec réflexion : {with_think['error']}", run), "options": think_options}

    # sans réflexion : réglages normaux du run. Certains modèles ne savent pas couper leur réflexion →
    # simple mention, la note n'en dépend pas
    _, without_think = one_pass(False, plain_options)

    score = 5 if with_think["correct"] else 1
    parts = [describe_pass("Avec réflexion", with_think), describe_pass("Sans réflexion", without_think)]
    if "error" not in without_think:
        if with_think["correct"] and not without_think["correct"]:
            parts.append("la réflexion fait la différence")
        elif with_think["correct"] and without_think["correct"]:
            parts.append(f"juste même sans réflexion, {with_think['tokens'] - without_think['tokens']} tokens de plus sans gain")
        elif not with_think["correct"] and without_think["correct"]:
            parts.append("la réflexion l'a induit en erreur")
    if not with_think["correct"] and with_think["answer"]:
        parts.append(f"répond {with_think['answer']}, attendu {expected[0] if expected else '?'}")

    response = run["response"]
    return {
        "test_id": test["id"],
        "label": test["label"],
        "category": test_category(test),
        "score": score,
        "rule_score": score,
        "judge_score": None,
        "strengths": " ; ".join(parts) if with_think["correct"] else "",
        "weaknesses": "" if with_think["correct"] else " ; ".join(parts),
        "tokens": run["tokens"],
        "tokens_per_sec": run["tokens_per_sec"],
        "elapsed_sec": run["elapsed_sec"],
        "ttft_sec": run["ttft_sec"],
        "load_sec": run["load_sec"],
        "prompt_eval_sec": run["prompt_eval_sec"],
        "prompt_tokens": run["prompt_tokens"],
        "response_preview": response[:300] + "..." if len(response) > 300 else response,
        "options": think_options,
        # détail des deux passages, pour un affichage dédié plus tard
        "think_compare": {"with": with_think, "without": without_think, "time_limit_sec": THINKING_TIME_LIMIT_SEC},
    }

def latency_summary(tests: list[dict]) -> tuple[float | None, float | None]:
    """(TTFT « à chaud », temps de chargement) d'un modèle sur ses tests.

    Seul le premier test d'un modèle paie son chargement en mémoire (qwen2.5:3b : TTFT 4,3 s dont 4,2 s de
    chargement, puis 0,2 s pour les tests suivants). On rapporte donc séparément :
    - le chargement : le plus long `load_sec` des tests ;
    - le TTFT : médiane des tests SANS celui qui a payé le chargement (celui au plus long `load_sec`) —
      une simple médiane ne suffit pas sur peu de tests (sur 2, c'est la moyenne des deux). Si le modèle
      était déjà chargé, écarter un test à chaud parmi d'autres ne change presque rien.
    Même calcul côté WebUI pour le comparatif (latencySummary() dans results.service.ts).
    """
    timed = [t for t in tests if t.get("ttft_sec") is not None]
    loads = [t["load_sec"] for t in timed if t.get("load_sec") is not None]
    load_max = round(max(loads), 3) if loads else None
    if len(timed) >= 2 and loads:
        cold = max(timed, key=lambda t: t.get("load_sec") or 0)
        timed = [t for t in timed if t is not cold]
    ttfts = sorted(t["ttft_sec"] for t in timed)
    if not ttfts:
        return None, load_max
    mid = len(ttfts) // 2
    median = ttfts[mid] if len(ttfts) % 2 else (ttfts[mid - 1] + ttfts[mid]) / 2
    return js_round(median, 3), load_max  # arrondi de Math.round : même valeur que la WebUI

def prepare_llamacpp(client: LlamaCppClient, judge_client: OllamaClient | None, preset: str, tests: list[dict],
                     model: str, stream_json: bool) -> dict:
    """Avant de tester un preset llama.cpp :
    - décharge les modèles qu'Ollama garde sur la carte graphique (4 Go : le preset a besoin de toute la
      place, et n8n/AnythingLLM peuvent avoir laissé gemma4 chargé 30 min). Le juge n'est pas concerné :
      il tourne sur le CPU (num_gpu 0) ;
    - charge le preset et relève ses conditions de mesure (version de llama.cpp, ctx-size, n-cpu-moe…) ;
    - retrouve le même modèle dans Ollama, s'il existe : le preset pointe vers un blob d'Ollama (dossier
      monté en /ollama), même fichier = même modèle. Sert à afficher les deux résultats côte à côte.
    Renvoie les champs ajoutés au résultat du modèle : {"backend": …, "ollama_model": … | None}."""
    def notice(message: str) -> None:
        if stream_json:
            emit_json({"event": "notice", "model": model, "message": message})
        else:
            print(f"  ℹ  {message}")

    if judge_client:
        try:
            for loaded in judge_client.loaded_models():
                if loaded.get("size_vram"):
                    judge_client.unload(loaded["name"])
                    notice(f"Ollama : {loaded['name']} déchargé de la carte graphique")
        except Exception as e:
            notice(f"Ollama injoignable pour libérer la carte graphique ({e})")

    if not stream_json:
        print(f"  Chargement du preset {preset}…", flush=True)
    n_ctx = client.context_length(preset)  # charge le preset (durée relevée, rendue au premier test)
    backend = {"name": "llama.cpp", "version": client.version(), "preset": client.preset_args(preset)}

    # Le contexte est fixé par le preset, pas par la requête (Ollama, lui, recharge le modèle avec le num_ctx
    # demandé). Les tests « thinking » demandent THINKING_MIN_CTX tokens : en dessous, une longue réflexion
    # s'arrête sur « contexte plein » (test en erreur, relançable) au lieu de la limite « Tokens max ».
    wanted = RUN_OPTIONS.get("num_ctx") or 0
    if any(test_category(t) == "thinking" for t in tests):
        wanted = max(wanted, THINKING_MIN_CTX)
    if n_ctx and n_ctx < wanted:
        notice(f"contexte du preset : {n_ctx} tokens, {wanted} demandés — augmenter ctx-size dans models.ini "
               "pour des conditions identiques à Ollama")

    twin = None
    blob = os.path.basename(client.model_file(preset) or "")
    if judge_client and blob.startswith("sha256-"):
        for info in judge_client.list_models():
            try:
                if judge_client.model_blob(info.name) == blob:
                    twin = info.name
                    break
            except Exception:
                continue
    return {"backend": backend, "ollama_model": twin}

def benchmark_model(
    client: OllamaClient | LlamaCppClient,
    model: str,
    judge_model: str | None = None,
    judge_client: OllamaClient | None = None,
    verbose: bool = True,
    tests: list[dict] | None = None,
    stream_json: bool = False,
    on_progress=None,
) -> dict:
    """`on_progress(résumé partiel)` : appelé après chaque test, pour enregistrer le run au fil de l'eau
    (un run mis en pause ou annulé garde les tests déjà passés du modèle en cours).

    Avec un LlamaCppClient, `model` est un preset de llama-server (avec ou sans le préfixe « llama.cpp/ ») :
    `target` est le nom donné au moteur, `model` celui des résultats (toujours préfixé)."""
    global BACKEND
    llamacpp = isinstance(client, LlamaCppClient)
    target = model.removeprefix(LLAMACPP_PREFIX) if llamacpp else model
    model = LLAMACPP_PREFIX + target if llamacpp else model

    if not model_exists(client, target):
        message = (f"Preset '{target}' introuvable dans llama-server (voir Llama.cpp/models.ini)" if llamacpp
                   else f"Modèle '{model}' introuvable")
        if stream_json:
            emit_json({"event": "error", "model": model, "message": message})
        else:
            print(f"  ✗ {message}." + ("" if llamacpp else f" Lance : ollama pull {model}"))
        return None

    if tests is None:
        tests = all_tests()
    detected_types = detect_model_type(target)

    extra = None
    if llamacpp:
        extra = prepare_llamacpp(client, judge_client, target, tests, model, stream_json)
        BACKEND = extra["backend"]

    # Un test de vision envoyé à un modèle qui ne voit pas (ou d'appel d'outils à un modèle sans « tools »)
    # renvoie une réponse vide, qui était quand même notée : on ne lance que les tests dont le modèle a la
    # capacité requise. (Garde-fou côté Python : la WebUI filtre déjà avant, mais la CLI non.)
    try:
        capabilities = set(client.capabilities(target))
    except Exception:
        capabilities = None  # Ollama ne répond pas sur /api/show : on ne filtre pas
    if capabilities is not None:
        skipped = [t["id"] for t in tests if REQUIRED_CAPABILITY.get(test_category(t), "completion") not in capabilities]
        if skipped:
            tests = [t for t in tests if t["id"] not in skipped]
            if stream_json:
                emit_json({"event": "tests_skipped", "model": model, "test_ids": skipped,
                           "message": f"{len(skipped)} test(s) ignoré(s) : capacité absente du modèle"})
            else:
                print(f"  ⚠  {len(skipped)} test(s) ignoré(s) (capacité absente) : {', '.join(skipped)}")

    if stream_json:
        emit_json({
            "event": "model_start",
            "model": model,
            "detected_types": detected_types,
            "test_count": len(tests),
            "judge_model": judge_model,
            "options": RUN_OPTIONS,
        })
    else:
        print(f"\n{'═'*60}")
        print(f"  Modèle : {model}")
        print(f"  Type détecté : {', '.join(detected_types)}")
        print(f"  Tests : {len(tests)}  |  Juge : {judge_model or 'règles uniquement'}")
        print(f"{'─'*60}")

    results = []
    total_tokens = 0
    total_time = 0

    def record(entry: dict) -> None:
        results.append(with_conditions(entry))
        if on_progress:
            on_progress(model_summary(model, detected_types, judge_model, results, total_tokens, total_time, extra))

    for test in tests:
        if verbose:
            print(f"  [{test['id']}] {test['label']}... ", end="", flush=True)

        expected_tool = test.get("expected_tool")

        if test_category(test) == "thinking":
            entry = run_thinking_test(client, target, test)
            if not entry.get("error"):
                total_tokens += entry["tokens"]
                total_time += entry["elapsed_sec"]
            if verbose:
                print(f"{entry['score']}/5 — {entry['strengths'] or entry['weaknesses']}")
            record(entry)
            if stream_json:
                emit_json({"event": "test_result", "model": model, **entry})
            continue

        try:
            run = run_prompt(client, target, test["prompt"], tools=test.get("tools"), images=load_test_images(test),
                             system=rag_system(test) if test_category(test) == "rag" else "")
        except Exception as e:
            if verbose:
                print(f"ERREUR ({e})")
            message = f"Erreur : {e}"
            if "out of memory" in str(e).lower():
                if test.get("images"):
                    # vu le 17/11 sur les tests de vision : l'encodage de l'image demande de la mémoire GPU en
                    # plus du modèle déjà chargé, et llama-server plante
                    message += (" — mémoire GPU insuffisante (avec une image, l'encodeur vision en demande en plus "
                                "du modèle) : décharger les autres modèles, ou réduire le contexte, puis relancer")
                else:
                    # vu le 26/11 sur inkling-2-mini (architecture inkling2_loop) : 0 couche sur le GPU, mais
                    # llama.cpp y réserve quand même le tampon de calcul du traitement du prompt (8 Go demandés
                    # pour 4 Go de VRAM) — le modèle ne démarre pas du tout, quel que soit le test
                    size = re.search(r"buffer of size (\d+)", str(e))
                    asked = f" ({int(size.group(1)) / 1024 ** 3:.1f} Go demandés d'un coup)" if size else ""
                    message += (f" — mémoire GPU insuffisante au démarrage du modèle{asked} : le tampon de calcul "
                                "ne tient pas sur la carte graphique ; réduire num_batch (taille des lots de "
                                "traitement du prompt) ou le contexte dans les paramètres du modèle, puis relancer")
            entry = error_entry(test, message)
            record(entry)
            if stream_json:
                emit_json({"event": "test_result", "model": model, **entry})
            continue

        # Réponse vide (hors tests d'appel d'outils, où l'appel remplace le texte) : jamais notée par les
        # règles ni le juge — une règle « ne contient pas X » passe sur un texte vide, et le juge notait
        # jusqu'à 4/5 une réponse absente.
        if not expected_tool and not run["response"].strip():
            if run["done_reason"] == "length" and run["thinking_chars"]:
                # Modèle à raisonnement coupé PENDANT sa réflexion : la limite de tokens compte aussi la
                # réflexion (qwen3.5:4b : 4 742 caractères de réflexion, 0 de réponse, avec 1024 tokens max).
                # Mesure invalide, pas un échec du modèle → erreur relançable avec une limite plus haute.
                message = (f"Réflexion non terminée : {limit_reason(run, RUN_OPTIONS)} avant la réponse — "
                           "augmenter « Tokens max » (ou le contexte) pour les modèles à raisonnement")
                entry = error_entry(test, message, run)
            else:
                entry = {**error_entry(test, "Réponse vide", run), "error": False, "response_preview": ""}
            if verbose:
                print(entry["weaknesses"])
            record(entry)
            if stream_json:
                emit_json({"event": "test_result", "model": model, **entry})
            continue

        total_tokens += run["tokens"]
        total_time += run["elapsed_sec"]

        response = run["response"]
        checks = test["checks"]

        if expected_tool:
            # Tests "tool_calling" : scorés sur l'appel d'outil, pas sur le texte
            # (voir score_tool_call() — pas de rule_score/judge_score ici)
            final_score, strengths, weaknesses = score_tool_call(run["tool_calls"], expected_tool)
            rule_score = None
            judge_result = None
        elif test_category(test) == "rag":
            # fidélité aux extraits, notée par règles seulement (voir score_rag())
            final_score, strengths, weaknesses = score_rag(response, test)
            rule_score = final_score
            judge_result = None
        elif test.get("rules_only"):
            # faits exacts à relever dans une image : règles seules, sans juge (voir score_rules_only())
            final_score, strengths, weaknesses = score_rules_only(response, checks["rules"])
            rule_score = final_score
            judge_result = None
        else:
            rule_score, missing = score_rules(response, checks["rules"])

            judge_result = None
            if judge_model:
                judge_result = score_with_judge(
                    judge_client or client,
                    judge_model,
                    test["prompt"],
                    response,
                    checks["judge_criteria"],
                    expected_answer=test.get("expected_answer"),
                )
                final_score = round(judge_result["score"] * 0.6 + rule_score * 0.4)
            else:
                final_score = rule_score
            strengths = judge_result["strengths"] if judge_result else ""
            weaknesses = judge_result["weaknesses"] if judge_result else ", ".join(missing) if missing else ""

        if verbose:
            stars = "★" * final_score + "☆" * (5 - final_score)
            print(f"{stars} ({run['tokens_per_sec']} t/s)")

        test_entry = {
            "test_id": test["id"],
            "label": test["label"],
            "category": next((k for k, v in TESTS.items() if any(t["id"] == test["id"] for t in v)), "unknown"),
            "score": final_score,
            "rule_score": rule_score,
            "judge_score": judge_result["score"] if judge_result else None,
            "strengths": strengths,
            "weaknesses": weaknesses,
            "tokens": run["tokens"],
            "tokens_per_sec": run["tokens_per_sec"],
            "elapsed_sec": run["elapsed_sec"],
            "ttft_sec": run["ttft_sec"],
            "load_sec": run["load_sec"],
            "prompt_eval_sec": run["prompt_eval_sec"],
            "prompt_tokens": run["prompt_tokens"],
            "response_preview": response[:300] + "..." if len(response) > 300 else response,
            # réglages avec lesquels CE test a été passé : le comparatif (leaderboard.json) fusionne des
            # tests de runs différents, chaque test doit donc porter les siens
            "options": dict(RUN_OPTIONS),
        }
        record(test_entry)
        if stream_json:
            emit_json({"event": "test_result", "model": model, **test_entry})

    summary = model_summary(model, detected_types, judge_model, results, total_tokens, total_time, extra)
    BACKEND = None
    if stream_json:
        emit_json({"event": "model_done", **{k: summary[k] for k in (
            "model", "avg_score", "avg_tokens_per_sec", "median_ttft_sec", "load_sec", "total_tests", "verdict")}})
    else:
        print(f"\n  Score moyen : {summary['avg_score']}/5 — {summary['verdict']}")
        print(f"  Vitesse moyenne : {summary['avg_tokens_per_sec']} tokens/sec")
    return summary

def model_summary(model: str, detected_types: list[str], judge_model: str | None, results: list[dict],
                  total_tokens: int, total_time: float, extra: dict | None = None) -> dict:
    """Résultat d'un modèle (moyennes, verdict, tests), complet ou partiel (run en cours)."""
    # Tests en erreur (plantage, réflexion coupée…) exclus de la moyenne : ce ne sont pas des mauvaises
    # réponses mais des mesures manquantes, à relancer
    scored = [r for r in results if not r.get("error")]
    avg_score = round(sum(r["score"] for r in scored) / len(scored), 2) if scored else 0
    ttft_med, load_max = latency_summary(results)
    score_map = {5: "Excellent", 4: "Bon", 3: "Passable", 2: "Insuffisant", 1: "Inutilisable"}
    return {
        "model": model,
        "detected_types": detected_types,
        "judge_model": judge_model,
        "options": dict(RUN_OPTIONS),
        "timestamp": datetime.now().isoformat(),
        "avg_score": avg_score,
        "avg_tokens_per_sec": round(total_tokens / total_time, 1) if total_time > 0 else 0,
        "median_ttft_sec": ttft_med,
        "load_sec": load_max,
        "total_tests": len(results),
        "verdict": score_map.get(round(avg_score), "Passable") if scored else "En erreur",
        **(extra or {}),  # llama.cpp : moteur et modèle jumeau dans Ollama (voir prepare_llamacpp())
        "tests": list(results),
    }

# ─── Export JSON ─────────────────────────────────────────────────────────────

def save_results(all_results: list[dict], output_path: str = "benchmark_results.json", quiet: bool = False):
    # Recrée le dossier s'il a disparu pendant le run (ex. `git rm` de results/ : git supprime
    # aussi le dossier devenu vide) — sinon des heures de tests sont perdues au moment d'écrire.
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump({
            "generated_at": datetime.now().isoformat(),
            "ollama_host": OllamaClient().base_url,
            # moteur des modèles testés (le juge est toujours dans Ollama) ; détail par modèle et par test
            "backend": "llama.cpp" if any(r.get("backend") for r in all_results) else "ollama",
            "options": RUN_OPTIONS,
            "power": power_state(),  # au moment de l'enregistrement ; le détail est dans chaque test
            "ollama_version": OLLAMA_VERSION,
            "ram": RAM,
            "models": all_results
        }, f, ensure_ascii=False, indent=2)
    if not quiet:
        print(f"\n  Résultats sauvegardés : {output_path}")

# ─── Comparatif (leaderboard.json) ───────────────────────────────────────────
# Portage de mergeModelResult() / syncLeaderboardFromRun() de results.service.ts : la WebUI fusionne ses propres
# runs à la fin (run.post.ts) ; un run lancé en ligne de commande est fusionné ici. Garder les deux identiques.

LEADERBOARD_VERDICTS = {5: "Excellent", 4: "Bon", 3: "Passable", 2: "Insuffisant", 1: "Inutilisable"}

def js_round(value: float, digits: int = 0) -> float:
    """Arrondi de Math.round (moitié vers le haut), pas celui de round() (moitié vers le pair) : mêmes valeurs
    que la WebUI."""
    factor = 10 ** digits
    return math.floor(value * factor + 0.5) / factor

def is_error_test(test: dict) -> bool:
    # runs antérieurs au champ `error` : l'erreur ne se voit qu'au « ERREUR » de response_preview
    if test.get("error") is not None:
        return bool(test["error"])
    return (test.get("response_preview") or "").startswith("ERREUR")

def merge_model_result(existing: dict | None, incoming: dict) -> dict:
    """Fusion au niveau du test : un test déjà présent (même test_id) est remplacé, un test inédit ajouté, les
    autres gardés. Les tests en erreur n'entrent pas (mesures manquantes, pas des 0/5)."""
    tests_by_id: dict[str, dict] = {}
    for t in (existing or {}).get("tests", []) + incoming["tests"]:
        if not is_error_test(t):
            tests_by_id[t["test_id"]] = t
    tests = list(tests_by_id.values())
    total = len(tests)
    avg_score = js_round(sum(t["score"] for t in tests) / total, 2) if total else 0
    total_tokens = sum(t.get("tokens") or 0 for t in tests)
    total_time = sum(t.get("elapsed_sec") or 0 for t in tests)
    ttft, load = latency_summary(tests)
    merged = {
        "model": incoming["model"],
        "detected_types": incoming.get("detected_types"),
        "judge_model": incoming.get("judge_model"),
        "timestamp": max(incoming["timestamp"], existing["timestamp"]) if existing else incoming["timestamp"],
        "avg_score": avg_score,
        "avg_tokens_per_sec": js_round(total_tokens / total_time, 1) if total_time > 0 else 0,
        "median_ttft_sec": ttft,
        "load_sec": load,
        "total_tests": total,
        "verdict": LEADERBOARD_VERDICTS.get(int(js_round(avg_score)), "Passable"),
    }
    # llama.cpp : moteur et même modèle dans Ollama, pour l'affichage du fournisseur et de l'état installé
    if incoming.get("backend"):
        merged["backend"] = incoming["backend"]
        merged["ollama_model"] = incoming.get("ollama_model")
    merged["tests"] = tests
    return merged

def sync_leaderboard(all_results: list[dict]) -> None:
    try:
        with open(LEADERBOARD_PATH, encoding="utf-8") as f:
            leaderboard = json.load(f)
    except FileNotFoundError:
        leaderboard = {}  # la WebUI le reconstruira depuis les runs si besoin
    for result in all_results:
        merged = merge_model_result(leaderboard.get(result["model"]), result)
        if merged["total_tests"]:  # que des erreurs : pas d'entrée vide
            leaderboard[result["model"]] = merged
    with open(LEADERBOARD_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps(leaderboard, ensure_ascii=False, indent=2) + "\n")

def webui_benchmark_settings() -> tuple[dict, str | None]:
    """(options de génération, juge) enregistrés dans Paramétrage → Benchmark ; ({}, None) sans fichier."""
    try:
        with open(WEBUI_SETTINGS_PATH, encoding="utf-8") as f:
            settings = json.load(f)
    except (OSError, ValueError):
        return {}, None
    return settings.get("benchmark_options") or {}, settings.get("default_judge")

def default_output_path() -> str:
    """results/run_<date UTC>.json, même nom que les runs de la WebUI (runBenchmarkStream())."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")[:-3]
    return os.path.join(RESULTS_DIR, f"run_{stamp}Z.json")

# ─── CLI ─────────────────────────────────────────────────────────────────────

def option_value(cast):
    """Type argparse : un nombre, ou « model » → None (laisser le réglage du modelfile du modèle)."""
    def parse(value: str):
        return None if value == "model" else cast(value)
    return parse

def main():
    global OLLAMA_VERSION, RAM  # lues une fois au début du run, voir with_conditions()
    parser = argparse.ArgumentParser(
        description="Benchmark automatisé de modèles Ollama",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exemples :
  python ollama_benchmark.py --list-models
  python ollama_benchmark.py --models qwen2.5-coder:7b
  python ollama_benchmark.py --models qwen2.5-coder:7b gemma3:4b --judge llama3.2:3b
  python ollama_benchmark.py --models qwen2.5-coder:7b --output mes_tests.json
        """
    )
    parser.add_argument("--models", nargs="+", help="Modèles à tester (ex: qwen2.5-coder:7b gemma3:4b)")
    # Défauts en ligne de commande = réglages de la WebUI (Paramétrage → Benchmark), sinon lib/config.py :
    # un run lancé ici est mesuré dans les mêmes conditions qu'un run lancé depuis la WebUI. Une clé présente
    # à null dans les réglages veut dire « réglage du modèle » (comme « model » en ligne de commande).
    webui_options, webui_judge = webui_benchmark_settings()
    default_judge = webui_judge or DEFAULT_JUDGE
    defaults = {"temperature": DEFAULT_TEMPERATURE, "num_ctx": DEFAULT_NUM_CTX, "num_predict": DEFAULT_NUM_PREDICT,
                "seed": DEFAULT_SEED}
    defaults.update({k: v for k, v in webui_options.items() if k in defaults})
    if defaults["num_predict"] is None:
        defaults["num_predict"] = DEFAULT_NUM_PREDICT
    shown = lambda key: "model" if defaults[key] is None else defaults[key]  # noqa: E731
    parser.add_argument("--judge", default=default_judge, help=f"Modèle juge (défaut : {default_judge})")
    parser.add_argument("--no-judge", action="store_true", help="Désactive le juge LLM (scoring par règles uniquement)")
    parser.add_argument("--tests", help="IDs de tests à lancer, séparés par des virgules (défaut : tous)")
    parser.add_argument("--output", help="Fichier JSON de sortie (défaut : benchmark_tool/results/run_<date>.json, "
                                         "visible dans l'onglet Runs, et résultats fusionnés au comparatif)")
    parser.add_argument("--list-models", action="store_true", help="Liste les modèles Ollama disponibles")
    # --manifest : dump JSON des catégories/tests (+ recommandations si --models
    # fourni) sans lancer d'inférence — consommé par la WebUI, voir build_manifest().
    parser.add_argument("--manifest", action="store_true", help="Affiche le manifest JSON des tests disponibles et quitte")
    parser.add_argument("--stream-json", action="store_true", help="Émet un événement JSON par ligne au lieu de la sortie décorative (pour un process parent)")
    parser.add_argument("--quiet", action="store_true", help="Moins de verbosité")
    # MIGRÉ : nouvel argument, absent avant. OLLAMA_BASE était une constante figée ;
    # avec OllamaClient, il devient trivial de le rendre configurable en CLI.
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"URL du serveur Ollama (défaut : {DEFAULT_HOST})")
    parser.add_argument("--backend", choices=["ollama", "llamacpp"], default="ollama",
                        help="Moteur des modèles testés : ollama (défaut) ou llamacpp (presets de llama-server, "
                             "--models = noms des presets) ; le juge reste dans Ollama")
    parser.add_argument("--llamacpp-host", default=DEFAULT_LLAMACPP_HOST,
                        help=f"URL de llama-server avec --backend llamacpp (défaut : {DEFAULT_LLAMACPP_HOST})")
    # Options de génération des modèles testés (voir RUN_OPTIONS) — « model » = ne pas imposer de valeur,
    # le réglage du modelfile du modèle s'applique
    parser.add_argument("--temperature", type=option_value(float), default=defaults["temperature"],
                        help=f"Température des modèles testés, ou « model » (défaut : {shown('temperature')})")
    parser.add_argument("--num-ctx", type=option_value(int), default=defaults["num_ctx"],
                        help=f"Taille du contexte, ou « model » (défaut : {shown('num_ctx')})")
    parser.add_argument("--plan", help='Tests par modèle en JSON, ex. \'{"qwen3:8b": ["code_fizzbuzz"], "gemma4:12b": ["chat_explain"]}\' (remplace --models/--tests)')
    parser.add_argument("--seed", type=option_value(int), default=defaults["seed"],
                        help=f"Graine du tirage aléatoire des modèles testés, ou « model » = aléatoire (défaut : {shown('seed')})")
    parser.add_argument("--num-predict", type=int, default=defaults["num_predict"],
                        help=f"Nombre max de tokens générés par réponse (défaut : {defaults['num_predict']})")

    args = parser.parse_args()
    # Sans --output : un fichier par run dans results/ et fusion au comparatif à la fin. Avec --output (la WebUI
    # le passe toujours) : pas de fusion ici, la WebUI fait la sienne (syncLeaderboardFromRun()).
    sync_at_end = args.output is None
    args.output = args.output or default_output_path()
    RUN_OPTIONS.update(temperature=args.temperature, num_ctx=args.num_ctx, num_predict=args.num_predict, seed=args.seed)

    if args.manifest:
        print(json.dumps(build_manifest(args.models), ensure_ascii=False))
        return

    if args.no_judge:
        args.judge = None

    selected_tests = get_tests_by_ids(args.tests.split(",")) if args.tests else None

    # --plan : une liste de tests PROPRE À CHAQUE MODÈLE (relance des tests ratés d'un run, où chaque modèle
    # a raté des tests différents) — remplace --models/--tests
    plan: dict[str, list[dict]] | None = None
    if args.plan:
        raw_plan = json.loads(args.plan)
        plan = {model: get_tests_by_ids(ids) for model, ids in raw_plan.items()}
        args.models = list(plan)

    # `ollama` : toujours là, pour le juge (et, par défaut, les modèles testés) ; `client` : moteur des modèles
    # testés
    with OllamaClient(base_url=args.host) as ollama, \
            (LlamaCppClient(base_url=args.llamacpp_host) if args.backend == "llamacpp" else ollama) as client:
        OLLAMA_VERSION = ollama.version()
        RAM = memory_state()

        if args.list_models:
            models = list_local_models(client)
            if models:
                print("Presets llama-server disponibles :" if args.backend == "llamacpp" else "Modèles Ollama disponibles :")
                for m in models:
                    types = ", ".join(detect_model_type(m))
                    print(f"  {m:<40} [{types}]")
            else:
                print("Aucun modèle trouvé ou Ollama non démarré.")
            return

        if not args.models:
            parser.print_help()
            return

        if not args.stream_json:
            print(f"\nOllama Benchmark — {datetime.now().strftime('%d/%m/%Y %H:%M')}")
            print(f"Hôte : {args.llamacpp_host} (llama.cpp {client.version() or '?'}), juge sur {args.host}"
                  if args.backend == "llamacpp" else f"Hôte : {args.host}")

        if args.judge and not model_exists(ollama, args.judge):
            if args.stream_json:
                emit_json({"event": "error", "model": None, "message": f"Juge '{args.judge}' introuvable — scoring par règles uniquement"})
            elif args.judge == DEFAULT_JUDGE:
                print(f"\n  ⚠  Juge par défaut '{DEFAULT_JUDGE}' introuvable.")
                print(f"     Crée-le avec : ollama create benchmark-judge -f Modelfile.judge")
                print(f"     Ou précise un autre juge : --judge <modèle>")
                print(f"     Le benchmark continuera avec le scoring par règles uniquement.\n")
            else:
                print(f"\n  ⚠  Juge '{args.judge}' introuvable — scoring par règles uniquement.\n")
            args.judge = None

        all_results = []
        for model in args.models:
            result = benchmark_model(
                client,
                model,
                judge_model=args.judge,
                judge_client=ollama,
                verbose=not args.quiet and not args.stream_json,
                tests=plan[model] if plan else selected_tests,
                stream_json=args.stream_json,
                # enregistré après chaque test : une pause ou une annulation ne perd que le test en cours
                on_progress=lambda partial: save_results(all_results + [partial], args.output, quiet=True),
            )
            if result:
                all_results.append(result)
                # Écrit après chaque modèle plutôt qu'une seule fois à la fin :
                # si le run est annulé (ou plante) en cours de route, les
                # modèles déjà testés restent sur disque et n'ont pas besoin
                # d'être relancés.
                save_results(all_results, args.output, quiet=True)

    if all_results and sync_at_end:
        sync_leaderboard(all_results)
        if not args.quiet and not args.stream_json:
            print("  Comparatif mis à jour (leaderboard.json)")

    if all_results:
        if args.stream_json:
            emit_json({"event": "run_done", "output_path": args.output})
        elif not args.quiet:
            print(f"\n  Résultats sauvegardés : {args.output}")

        if not args.stream_json:
            if len(all_results) > 1:
                print(f"\n{'═'*60}")
                print("  Classement final")
                print(f"{'─'*60}")
                ranked = sorted(all_results, key=lambda x: x["avg_score"], reverse=True)
                for i, r in enumerate(ranked, 1):
                    bar = "█" * int(r["avg_score"] * 4) + "░" * (20 - int(r["avg_score"] * 4))
                    print(f"  {i}. {r['model']:<35} {bar} {r['avg_score']}/5")

            print(f"\n  Ouvre benchmark_report.html pour le rapport visuel.")
            print(f"  (charge le fichier {args.output})\n")

if __name__ == "__main__":
    main()