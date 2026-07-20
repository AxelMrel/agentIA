"""
Chantier 4 - Agent Langage Naturel ERP
Phase 1 : lecture seule. Phase 2 : écriture avec confirmation humaine obligatoire (§6.5).
"""
import sys
import os
import json
from datetime import date, timedelta, datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from core.erp_client import ERPClient, ERPClientError
from core.llm_client import LLMClient
from core.prompt_manager import PromptManager
from core.logger import get_logger

logger = get_logger("c4_nl_agent")
audit_logger = get_logger("c4_audit")

ACTIONS_LECTURE = {"lister_factures", "calculer_ca", "lister_clients", "lister_produits_stock_bas"}
ACTIONS_ECRITURE = {"ajouter_stock", "creer_facture"}


def interpreter_instruction(instruction: str) -> dict:
    prompt = PromptManager.load("erp_action", instruction=instruction)
    client = LLMClient()
    return client.chat_json(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
        max_tokens=500,
    )


def resoudre_periode(periode: str) -> tuple[date, date] | None:
    aujourdhui = date.today()

    if periode == "aujourdhui":
        return aujourdhui, aujourdhui
    if periode == "cette_semaine":
        debut = aujourdhui - timedelta(days=aujourdhui.weekday())
        return debut, aujourdhui
    if periode == "semaine_derniere":
        fin_semaine_actuelle = aujourdhui - timedelta(days=aujourdhui.weekday())
        debut = fin_semaine_actuelle - timedelta(days=7)
        fin = fin_semaine_actuelle - timedelta(days=1)
        return debut, fin
    if periode == "ce_mois":
        return aujourdhui.replace(day=1), aujourdhui
    if periode == "mois_dernier":
        premier_jour_mois_actuel = aujourdhui.replace(day=1)
        fin = premier_jour_mois_actuel - timedelta(days=1)
        return fin.replace(day=1), fin

    return None


def parser_date_facture(valeur: str) -> date:
    return datetime.fromisoformat(valeur.replace("Z", "+00:00")).date()


# ── Actions de lecture ──────────────────────────────

def executer_lister_factures(erp: ERPClient, filtres: dict) -> dict:
    statut = filtres.get("statut")
    factures = erp.get_factures(statut=statut)

    periode = filtres.get("periode")
    if periode:
        bornes = resoudre_periode(periode)
        if bornes:
            debut, fin = bornes
            factures = [f for f in factures if debut <= parser_date_facture(f["date_emission"]) <= fin]

    return {
        "nb_resultats": len(factures),
        "factures": [
            {
                "numero": f["numero"], "client": f["client"]["nom"],
                "date_emission": f["date_emission"][:10],
                "montant_ttc": float(f["montant_ttc"]), "statut": f["statut"],
            }
            for f in factures
        ],
    }


def executer_calculer_ca(erp: ERPClient, filtres: dict) -> dict:
    factures = erp.get_factures(statut="payee")
    periode = filtres.get("periode") or "ce_mois"
    bornes = resoudre_periode(periode)

    if bornes:
        debut, fin = bornes
        factures = [f for f in factures if debut <= parser_date_facture(f["date_emission"]) <= fin]

    total = sum(float(f["montant_ttc"]) for f in factures)
    return {"periode": periode, "nb_factures": len(factures), "chiffre_affaires_ttc": round(total, 2)}


def executer_lister_clients(erp: ERPClient, filtres: dict) -> dict:
    clients = erp.get_clients()
    return {"nb_resultats": len(clients), "clients": [{"id": c["id"], "nom": c["nom"]} for c in clients]}


def executer_lister_produits_stock_bas(erp: ERPClient, filtres: dict, seuil: int = 10) -> dict:
    produits = erp.get_produits()
    produits_bas = [p for p in produits if p["stock_actuel"] < seuil]
    return {
        "seuil": seuil, "nb_resultats": len(produits_bas),
        "produits": [
            {"reference": p["reference"], "designation": p["designation"], "stock_actuel": p["stock_actuel"]}
            for p in produits_bas
        ],
    }


EXECUTANTS_LECTURE = {
    "lister_factures": executer_lister_factures,
    "calculer_ca": executer_calculer_ca,
    "lister_clients": executer_lister_clients,
    "lister_produits_stock_bas": executer_lister_produits_stock_bas,
}


# ── Actions d'écriture : préparation (aucune exécution ici) ──

def preparer_ajouter_stock(erp: ERPClient, params: dict) -> dict:
    """Vérifie que le produit existe et prépare un résumé de l'action, sans rien modifier."""
    reference = (params.get("reference_produit") or "").strip().upper()
    quantite = params.get("quantite")

    if not reference or not quantite:
        return {"executable": False, "erreur": "Référence ou quantité manquante."}

    produits = erp.get_produits()
    produit = next((p for p in produits if p["reference"].upper() == reference), None)

    if not produit:
        return {"executable": False, "erreur": f"Produit introuvable : {reference}"}

    return {
        "executable": True,
        "resume": f"Ajouter {quantite} unités au stock de {produit['reference']} "
                  f"({produit['designation']}) — stock actuel : {produit['stock_actuel']}, "
                  f"nouveau stock prévu : {produit['stock_actuel'] + quantite}",
        "details": {"produit_id": produit["id"], "reference": produit["reference"], "quantite": quantite},
    }


def executer_ajouter_stock(erp: ERPClient, details: dict) -> dict:
    """Exécute réellement l'ajout de stock. Appelé UNIQUEMENT après confirmation."""
    import requests
    # Pas de route API dédiée à l'ajustement direct de stock -> on informe clairement la limite actuelle.
    # (Cette action nécessiterait une route POST /api/produits/{id}/mouvements côté Laravel, à ajouter si besoin.)
    raise NotImplementedError(
        "Aucune route API pour l'ajustement direct de stock. "
        "À ajouter côté Laravel : POST /api/produits/{id}/mouvements"
    )


def preparer_creer_facture(erp: ERPClient, params: dict) -> dict:
    """Vérifie client + articles, prépare le payload, sans rien créer."""
    nom_client = (params.get("nom_client") or "").strip()
    articles = params.get("articles") or []

    if not nom_client or not articles:
        return {"executable": False, "erreur": "Client ou articles manquants."}

    clients = erp.get_clients()
    client = next((c for c in clients if c["nom"].strip().lower() == nom_client.lower()), None)
    if not client:
        client = next((c for c in clients if nom_client.lower() in c["nom"].lower()), None)

    if not client:
        return {"executable": False, "erreur": f"Client introuvable : {nom_client}"}

    produits = erp.get_produits()
    lignes_erp = []
    resume_lignes = []

    for article in articles:
        ref = (article.get("reference") or "").strip().upper()
        qte = article.get("quantite")
        produit = next((p for p in produits if p["reference"].upper() == ref), None)

        if not produit:
            return {"executable": False, "erreur": f"Produit introuvable : {ref}"}

        lignes_erp.append({
            "produit_id": produit["id"], "quantite": qte,
            "prix_unitaire_ht": float(produit["prix_ht"]), "remise": 0,
        })
        resume_lignes.append(f"{qte} x {produit['reference']} ({produit['designation']})")

    aujourdhui = date.today()
    echeance = aujourdhui + timedelta(days=30)

    return {
        "executable": True,
        "resume": f"Créer une facture pour {client['nom']} avec : " + ", ".join(resume_lignes),
        "details": {
            "client_id": client["id"],
            "date_emission": aujourdhui.isoformat(),
            "date_echeance": echeance.isoformat(),
            "lignes": lignes_erp,
        },
    }


def executer_creer_facture(erp: ERPClient, details: dict) -> dict:
    """Exécute réellement la création. Appelé UNIQUEMENT après confirmation."""
    return erp.create_facture(details)


PREPARATEURS_ECRITURE = {
    "ajouter_stock": preparer_ajouter_stock,
    "creer_facture": preparer_creer_facture,
}

EXECUTANTS_ECRITURE = {
    "ajouter_stock": executer_ajouter_stock,
    "creer_facture": executer_creer_facture,
}


# ── Pipeline principal ──────────────────────────────

def traiter_instruction(instruction: str, auto_confirmer: bool = False) -> dict:
    """
    Pipeline complet. Pour les actions d'écriture, demande confirmation en CLI
    avant d'exécuter quoi que ce soit (sauf si auto_confirmer=True, réservé aux tests).
    """
    logger.info(f"=== Instruction reçue : \"{instruction}\" ===")

    intention = interpreter_instruction(instruction)
    action = intention.get("action")
    confiance = intention.get("confiance", 0)

    logger.info(f"Action interprétée : {action} (confiance : {confiance})")
    audit_logger.info(f"INSTRUCTION=\"{instruction}\" | ACTION={action} | CONFIANCE={confiance}")

    if action == "inconnue" or confiance < 0.4:
        return {
            "instruction": instruction, "action": action, "confiance": confiance,
            "resultat": None, "message": "Instruction non comprise ou confiance trop faible.",
        }

    erp = ERPClient()

    # ── Lecture : exécution directe ──
    if action in ACTIONS_LECTURE:
        resultat = EXECUTANTS_LECTURE[action](erp, intention.get("filtres", {}))
        audit_logger.info(f"RESULTAT={json.dumps(resultat, ensure_ascii=False)[:300]}")
        return {"instruction": instruction, "action": action, "confiance": confiance,
                "resultat": resultat, "message": None}

    # ── Écriture : préparation, confirmation, puis exécution ──
    if action in ACTIONS_ECRITURE:
        params = intention.get("parametres_ecriture", {})
        preparation = PREPARATEURS_ECRITURE[action](erp, params)

        if not preparation["executable"]:
            audit_logger.info(f"ECRITURE_REFUSEE | RAISON={preparation['erreur']}")
            return {"instruction": instruction, "action": action, "confiance": confiance,
                    "resultat": None, "message": f"Action impossible : {preparation['erreur']}"}

        print(f"\n⚠️  Confirmation requise\n{preparation['resume']}\n")

        if auto_confirmer:
            confirme = True
        else:
            reponse = input("Confirmer cette action ? (oui/non) : ").strip().lower()
            confirme = reponse in ("oui", "o", "yes", "y")

        if not confirme:
            logger.info("Action annulée par l'utilisateur.")
            audit_logger.info(f"ECRITURE_ANNULEE | ACTION={action}")
            return {"instruction": instruction, "action": action, "confiance": confiance,
                    "resultat": None, "message": "Action annulée par l'utilisateur."}

        try:
            resultat_execution = EXECUTANTS_ECRITURE[action](erp, preparation["details"])
            logger.info(f"Action exécutée avec succès : {action}")
            audit_logger.info(f"ECRITURE_EXECUTEE | ACTION={action} | DETAILS={json.dumps(preparation['details'], ensure_ascii=False)[:300]}")
            return {"instruction": instruction, "action": action, "confiance": confiance,
                    "resultat": resultat_execution, "message": "Action exécutée avec succès."}
        except (ERPClientError, NotImplementedError) as e:
            logger.error(f"Échec de l'exécution : {e}")
            audit_logger.info(f"ECRITURE_ECHEC | ACTION={action} | ERREUR={e}")
            return {"instruction": instruction, "action": action, "confiance": confiance,
                    "resultat": None, "message": f"Échec de l'exécution : {e}"}

    return {"instruction": instruction, "action": action, "confiance": confiance,
            "resultat": None, "message": "Action non reconnue."}


if __name__ == "__main__":
    instruction = " ".join(sys.argv[1:]) or "Montre-moi les factures impayées de ce mois"

    resultat = traiter_instruction(instruction)

    print("\n" + "=" * 50)
    print(json.dumps(resultat, indent=2, ensure_ascii=False))