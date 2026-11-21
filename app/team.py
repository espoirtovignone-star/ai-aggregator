"""
Mode équipe 100 % gratuit : trois modèles distincts collaborent quand les
quotas et clés disponibles le permettent.

1. PLAN       — priorité Gemini (API gratuite).
2. EXÉCUTION  — priorité Groq.
3. RELECTURE  — priorité à un modèle gratuit via OpenRouter.
Chaque étape retombe sur la cascade gratuite si son fournisseur prioritaire
est indisponible. Aucun appel premium/aucune dépense n'est déclenché ici.
"""
import logging

from app.local_classifier import classify_local
from app.router import pick_and_call

logger = logging.getLogger(__name__)

PLAN_PROMPT = """Tu es l'architecte d'une équipe d'IA. Un autre modèle exécutera la tâche : ton rôle est UNIQUEMENT de planifier, pas de réaliser.

Demande de l'utilisateur :
---
{prompt}
---

Produis un plan d'action clair et compact :
- les étapes numérotées dans l'ordre,
- les exigences et contraintes importantes,
- les pièges à éviter,
- ce à quoi doit ressembler un résultat réussi.

Réponds dans la langue de la demande. Plan uniquement, pas de réalisation."""

EXECUTE_PROMPT = """Tu fais partie d'une équipe d'IA. Un architecte a préparé un plan : ton rôle est de réaliser la tâche COMPLÈTEMENT en le suivant.

Demande de l'utilisateur :
---
{prompt}
---

Plan de l'architecte :
---
{plan}
---

Réalise maintenant la tâche entièrement. Livre le résultat final demandé (code complet, texte complet, etc.), pas un résumé de ce que tu ferais."""

REVIEW_PROMPT = """Tu es le relecteur final indépendant d'une équipe d'IA. Un autre modèle a produit un brouillon : ton rôle est de le vérifier et de livrer la VERSION FINALE.

Demande initiale de l'utilisateur :
---
{prompt}
---

Plan de l'équipe :
---
{plan}
---

Brouillon produit par l'équipe :
---
{draft}
---

Vérifie le fond, les faits, les calculs, les oublis et la cohérence. Corrige les erreurs manifestes. Ne prétends pas avoir vérifié une source externe si tu n'y as pas accès. Livre une réponse complète, autonome et directement utilisable. Termine toutes les listes et toutes les phrases."""

async def run_team(prompt: str) -> dict:
    """
    Enchaîne plan -> exécution -> relecture en privilégiant trois fournisseurs
    gratuits différents. pick_and_call valide le modèle forcé puis bascule
    automatiquement sur la cascade gratuite si le fournisseur est indisponible.
    """
    category = classify_local(prompt)
    steps = []
    total_cost = 0.0

    # 1. Plan : priorité Gemini gratuit.
    provider, model, plan = await pick_and_call(
        PLAN_PROMPT.format(prompt=prompt),
        "raisonnement",
        forced_provider="gemini",
        forced_model_id="gemini-2.5-flash-lite",
    )
    steps.append({"step": "plan", "provider": provider, "model": model, "cost_usd": 0.0})
    logger.info("Équipe/plan via %s/%s (%d caractères)", provider, model, len(plan))

    # 2. Exécution : priorité Groq gratuit, dans la catégorie détectée.
    provider, model, draft = await pick_and_call(
        EXECUTE_PROMPT.format(prompt=prompt, plan=plan),
        category,
        forced_provider="groq",
        forced_model_id="openai/gpt-oss-120b",
    )
    steps.append({"step": "execution", "provider": provider, "model": model, "cost_usd": 0.0})
    logger.info("Équipe/exécution via %s/%s (%d caractères)", provider, model, len(draft))

    # 3. Relecture : priorité à un modèle gratuit distinct via OpenRouter.
    provider, model, final = await pick_and_call(
        REVIEW_PROMPT.format(prompt=prompt, plan=plan, draft=draft),
        "raisonnement",
        forced_provider="openrouter",
        forced_model_id="nvidia/nemotron-3-ultra-550b-a55b:free",
    )
    steps.append({"step": "relecture", "provider": provider, "model": model, "cost_usd": 0.0})
    logger.info("Équipe/relecture via %s/%s (%d caractères)", provider, model, len(final))

    # Une étape peut retomber sur le même fournisseur si les autres quotas
    # gratuits sont épuisés. Les métadonnées exposent le fournisseur réellement utilisé.
    providers_used = [step["provider"] for step in steps]
    return {
        "response": final,
        "plan": plan,
        "draft": draft,
        "steps": steps,
        "providers_used": providers_used,
        "independent_providers": len(set(providers_used)) == len(providers_used),
        "category": category,
        "cost_usd": total_cost,
    }
