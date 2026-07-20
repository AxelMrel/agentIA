"""
Chantier 3 - Agent Prévision & Réapprovisionnement Stock
Analyse l'historique de sorties de stock et recommande un réapprovisionnement.
"""
import sys
import os
import csv
import json
from datetime import datetime, date, timedelta
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from core.erp_client import ERPClient
from core.llm_client import LLMClient
from core.prompt_manager import PromptManager
from core.logger import get_logger

logger = get_logger("c3_forecast")

DELAI_FOURNISSEUR_DEFAUT = 7  # jours, à défaut d'une donnée par produit dans l'ERP
MARGE_SECURITE = 1.3  # 30% de marge au-delà du strict minimum


def parser_date(valeur: str) -> date:
    return datetime.fromisoformat(valeur.replace("Z", "+00:00")).date()


def analyser_mouvements(mouvements: list) -> dict:
    """
    Calcule les statistiques de sortie de stock à partir de l'historique.
    """
    sorties = [m for m in mouvements if m["type"] == "sortie"]

    if not sorties:
        return {
            "nb_sorties": 0,
            "ventes_jour_moyenne": 0,
            "tendance": "aucune donnée",
            "periode_jours": 0,
        }

    dates = [parser_date(m["date"]) for m in sorties]
    date_min, date_max = min(dates), max(dates)
    periode_jours = max((date_max - date_min).days, 1)

    total_sorties = sum(float(m["quantite"]) for m in sorties)
    ventes_jour_moyenne = round(total_sorties / periode_jours, 2)

    # Tendance : compare les 30 derniers jours à la moyenne globale
    aujourdhui = date_max
    seuil_recent = aujourdhui - timedelta(days=30)
    sorties_recentes = [
        float(m["quantite"]) for m in sorties if parser_date(m["date"]) >= seuil_recent
    ]
    ventes_recentes_jour = round(sum(sorties_recentes) / 30, 2) if sorties_recentes else 0

    if ventes_recentes_jour > ventes_jour_moyenne * 1.2:
        tendance = "en hausse"
    elif ventes_recentes_jour < ventes_jour_moyenne * 0.8:
        tendance = "en baisse"
    else:
        tendance = "stable"

    # Détection de saisonnalité simple : sorties moyennes par mois
    sorties_par_mois = defaultdict(float)
    for m in sorties:
        mois = parser_date(m["date"]).strftime("%Y-%m")
        sorties_par_mois[mois] += float(m["quantite"])

    mois_triés = sorted(sorties_par_mois.items(), key=lambda x: x[1])
    mois_bas = mois_triés[0][0] if mois_triés else None
    mois_haut = mois_triés[-1][0] if mois_triés else None

    return {
        "nb_sorties": len(sorties),
        "ventes_jour_moyenne": ventes_jour_moyenne,
        "ventes_jour_recentes": ventes_recentes_jour,
        "tendance": tendance,
        "periode_jours": periode_jours,
        "mois_creux": mois_bas,
        "mois_pic": mois_haut,
        "repartition_mensuelle": dict(sorties_par_mois),
    }


def calculer_stock_securite(ventes_jour_moyenne: float, delai_fournisseur: int) -> float:
    """
    Stock de sécurité = délai fournisseur × ventes journalières moyennes (§5.2),
    avec une marge de sécurité additionnelle.
    """
    return round(ventes_jour_moyenne * delai_fournisseur * MARGE_SECURITE, 1)


def determiner_statut(stock_actuel: float, stock_securite: float) -> tuple[str, float]:
    """
    Détermine si un réapprovisionnement est nécessaire et la quantité suggérée.
    """
    if stock_actuel <= 0:
        return "RUPTURE", round(stock_securite * 2, 0)

    if stock_actuel < stock_securite:
        quantite_suggeree = round((stock_securite * 1.5) - stock_actuel, 0)
        return "ALERTE - réapprovisionnement nécessaire", max(quantite_suggeree, 1)

    return "OK - stock suffisant", 0


def generer_justification(produit: dict, analyse: dict, stock_securite: float,
                            statut: str, quantite_suggeree: float, delai_fournisseur: int) -> str:
    prompt = PromptManager.load(
        "stock_forecast",
        reference=produit["reference"],
        designation=produit["designation"],
        stock_actuel=produit["stock_actuel"],
        unite=produit["unite"],
        ventes_jour=analyse["ventes_jour_moyenne"],
        tendance=analyse["tendance"],
        stock_securite=stock_securite,
        delai_fournisseur=delai_fournisseur,
        statut=statut,
        quantite_suggeree=quantite_suggeree,
    )

    client = LLMClient()
    return client.chat(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_tokens=400,
    ).strip()


def analyser_produit(produit_id: int, delai_fournisseur: int = DELAI_FOURNISSEUR_DEFAUT) -> dict:
    """
    Pipeline complet de prévision pour un produit donné.
    """
    logger.info(f"=== Analyse du produit #{produit_id} ===")

    erp = ERPClient()
    produit = erp.get_produit(produit_id)
    mouvements = erp.get_produit_mouvements(produit_id)

    analyse = analyser_mouvements(mouvements)

    if analyse["nb_sorties"] == 0:
        logger.warning(f"Aucune sortie de stock enregistrée pour {produit['reference']}")
        return {
            "produit": produit["reference"],
            "designation": produit["designation"],
            "prevision_disponible": False,
            "raison": "Aucun historique de sortie de stock",
        }

    stock_securite = calculer_stock_securite(analyse["ventes_jour_moyenne"], delai_fournisseur)
    statut, quantite_suggeree = determiner_statut(produit["stock_actuel"], stock_securite)

    logger.info(f"Ventes/jour : {analyse['ventes_jour_moyenne']} | Stock sécurité : {stock_securite}")
    logger.info(f"Statut : {statut}")

    justification = generer_justification(
        produit, analyse, stock_securite, statut, quantite_suggeree, delai_fournisseur
    )

    return {
        "produit": produit["reference"],
        "designation": produit["designation"],
        "prevision_disponible": True,
        "stock_actuel": produit["stock_actuel"],
        "analyse": analyse,
        "stock_securite_recommande": stock_securite,
        "statut": statut,
        "quantite_suggeree": quantite_suggeree,
        "justification": justification,
    }


def analyser_tous_les_produits(delai_fournisseur: int = DELAI_FOURNISSEUR_DEFAUT) -> list:
    """Lance l'analyse sur tous les produits de l'ERP."""
    erp = ERPClient()
    produits = erp.get_produits()

    resultats = []
    for p in produits:
        resultat = analyser_produit(p["id"], delai_fournisseur)
        resultats.append(resultat)

    return resultats


def exporter_csv(resultats: list, chemin: str):
    """Export CSV/JSON compatible avec le module Gestion des stocks (§5.4)."""
    with open(chemin, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "reference", "designation", "stock_actuel", "ventes_jour_moyenne",
            "stock_securite_recommande", "statut", "quantite_suggeree"
        ])
        for r in resultats:
            if not r.get("prevision_disponible"):
                continue
            writer.writerow([
                r["produit"],
                r["designation"],
                r["stock_actuel"],
                r["analyse"]["ventes_jour_moyenne"],
                r["stock_securite_recommande"],
                r["statut"],
                r["quantite_suggeree"],
            ])
    logger.info(f"Export CSV : {chemin}")


def exporter_json(resultats: list, chemin: str):
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(resultats, f, indent=2, ensure_ascii=False)
    logger.info(f"Export JSON : {chemin}")


if __name__ == "__main__":
    mode_tous = "--all" in sys.argv

    if mode_tous:
        resultats = analyser_tous_les_produits()

        os.makedirs("data/outputs", exist_ok=True)
        exporter_csv(resultats, "data/outputs/prevision_stock.csv")
        exporter_json(resultats, "data/outputs/prevision_stock.json")

        alertes = [r for r in resultats if r.get("statut", "").startswith(("ALERTE", "RUPTURE"))]
        print(f"\n{len(alertes)} produit(s) nécessitent un réapprovisionnement :")
        for a in alertes:
            print(f"  - {a['produit']} ({a['designation']}) : {a['statut']} → commander {a['quantite_suggeree']}")

    else:
        produit_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1
        resultat = analyser_produit(produit_id)

        print("\n" + "=" * 50)
        print(json.dumps(resultat, indent=2, ensure_ascii=False))