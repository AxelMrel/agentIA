"""
Chantier 2 - Agent Scoring & Fiabilité Client
Analyse l'historique de paiement d'un client et produit une fiche de fiabilité.
"""
import sys
import os
from datetime import datetime, date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from core.erp_client import ERPClient, ERPClientError
from core.llm_client import LLMClient
from core.prompt_manager import PromptManager
from core.logger import get_logger

logger = get_logger("c2_scoring")

SEUIL_MIN_FACTURES = 5  # §7 : scoring désactivé si < 5 factures


def parser_date(valeur: str) -> date:
    """Parse une date ISO renvoyée par l'API Laravel (ex: '2026-07-15T00:00:00.000000Z')."""
    return datetime.fromisoformat(valeur.replace("Z", "+00:00")).date()


def calculer_statistiques(factures: list) -> dict:
    """
    Calcule les métriques de paiement à partir de l'historique de factures.
    """
    total = len(factures)
    payees = [f for f in factures if f["statut"] == "payee" and f["date_paiement"]]
    impayees = [f for f in factures if f["statut"] != "payee"]

    delais = []
    retards = 0

    for f in payees:
        echeance = parser_date(f["date_echeance"])
        paiement = parser_date(f["date_paiement"])
        delai = (paiement - echeance).days  # positif = en retard, négatif = en avance
        delais.append(delai)
        if delai > 0:
            retards += 1

    delai_moyen = round(sum(delais) / len(delais), 1) if delais else 0
    taux_retard = round((retards / len(payees)) * 100, 1) if payees else 0
    montant_moyen = round(sum(float(f["montant_ttc"]) for f in factures) / total, 2) if total else 0

    return {
        "nb_factures": total,
        "nb_payees": len(payees),
        "nb_impayees": len(impayees),
        "delai_moyen": delai_moyen,
        "taux_retard": taux_retard,
        "montant_moyen": montant_moyen,
    }


def determiner_profil(stats: dict) -> str:
    """
    Classe le client selon les 4 profils du §4.3 du cahier des charges.
    """
    if stats["nb_impayees"] > 0 and stats["nb_payees"] == 0:
        return "Payeur à risque"

    if stats["delai_moyen"] > 30 or (stats["nb_impayees"] > 0 and stats["taux_retard"] > 50):
        return "Payeur à risque"

    if stats["taux_retard"] == 0 and stats["delai_moyen"] <= 0:
        return "Excellent payeur"

    if stats["taux_retard"] > 0 and stats["delai_moyen"] <= 7:
        return "Bon payeur tardif"

    if stats["taux_retard"] > 30 or stats["delai_moyen"] > 7:
        return "Payeur irrégulier"

    return "Bon payeur tardif"


def calculer_limite_credit(stats: dict, profil: str) -> float:
    """
    Propose une limite de crédit recommandée basée sur le montant moyen facturé
    et le profil de fiabilité (§4.4).
    """
    multiplicateurs = {
        "Excellent payeur": 3.0,
        "Bon payeur tardif": 2.0,
        "Payeur irrégulier": 1.0,
        "Payeur à risque": 0.5,
    }
    facteur = multiplicateurs.get(profil, 1.0)
    return round(stats["montant_moyen"] * facteur, -3)  # arrondi au millier


def generer_fiche_texte(nom_client: str, stats: dict, profil: str, limite_credit: float) -> str:
    """Génère une fiche de synthèse lisible via le LLM."""
    prompt = PromptManager.load(
        "client_scoring",
        nom_client=nom_client,
        nb_factures=stats["nb_factures"],
        delai_moyen=stats["delai_moyen"],
        taux_retard=stats["taux_retard"],
        montant_moyen=f"{stats['montant_moyen']:,.0f}".replace(",", " "),
        profil=profil,
        limite_credit=f"{limite_credit:,.0f}".replace(",", " "),
    )

    client_llm = LLMClient()
    return client_llm.chat(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_tokens=500,
    )


def scorer_client(client_id: int) -> dict:
    """
    Pipeline complet de scoring pour un client donné.
    """
    logger.info(f"=== Scoring du client #{client_id} ===")

    erp = ERPClient()
    client = erp.get_client(client_id)
    factures = erp.get_client_factures(client_id)

    if len(factures) < SEUIL_MIN_FACTURES:
        logger.warning(
            f"Scoring désactivé : {len(factures)} facture(s) seulement "
            f"(minimum requis : {SEUIL_MIN_FACTURES})"
        )
        return {
            "client": client["nom"],
            "scoring_disponible": False,
            "raison": f"Historique insuffisant ({len(factures)}/{SEUIL_MIN_FACTURES} factures minimum)",
        }

    stats = calculer_statistiques(factures)
    profil = determiner_profil(stats)
    limite_credit = calculer_limite_credit(stats, profil)

    logger.info(f"Profil déterminé : {profil}")
    logger.info(f"Délai moyen : {stats['delai_moyen']}j | Taux de retard : {stats['taux_retard']}%")

    logger.info("Génération de la fiche de synthèse...")
    fiche_texte = generer_fiche_texte(client["nom"], stats, profil, limite_credit)

    # Vérification IFU (§4.4) - pas d'API DGI Bénin accessible pour l'instant
    ifu_statut = "non disponible (API DGI non intégrée)"

    return {
        "client": client["nom"],
        "ifu_client": client.get("ifu") or "non renseigné",
        "ifu_verification": ifu_statut,
        "scoring_disponible": True,
        "statistiques": stats,
        "profil": profil,
        "limite_credit_recommandee": limite_credit,
        "fiche_synthese": fiche_texte.strip(),
    }


if __name__ == "__main__":
    import json

    client_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1

    resultat = scorer_client(client_id)

    print("\n" + "=" * 50)
    print(json.dumps(resultat, indent=2, ensure_ascii=False))