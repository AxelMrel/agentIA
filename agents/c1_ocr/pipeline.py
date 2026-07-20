"""
Chantier 1 - Agent OCR Facturation
Pipeline : fichier (PDF/image) -> texte OCR -> JSON structuré -> validation -> ERP
"""
import sys
import os
import io
from pathlib import Path
import fitz  # PyMuPDF

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytesseract
from PIL import Image, ImageEnhance, ImageFilter

from core.llm_client import LLMClient, LLMClientError
from core.erp_client import ERPClient, ERPClientError
from core.prompt_manager import PromptManager
from core.logger import get_logger

# Chemin explicite vers l'exécutable Tesseract (fiable même si le PATH n'est pas hérité,
# par exemple quand ce script est lancé par un autre processus comme Laravel)
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

logger = get_logger("c1_ocr")


def pretraiter_image(image: Image.Image) -> Image.Image:
    """Amélioration basique : niveaux de gris + contraste, pour aider l'OCR."""
    image = image.convert("L")  # niveaux de gris
    enhancer = ImageEnhance.Contrast(image)
    image = enhancer.enhance(1.5)
    image = image.filter(ImageFilter.SHARPEN)
    return image


def charger_pages(chemin_fichier: str) -> list[Image.Image]:
    """Retourne une liste d'images PIL, une par page (PDF ou image simple)."""
    chemin = Path(chemin_fichier)

    if chemin.suffix.lower() == ".pdf":
        logger.info(f"Conversion du PDF en images : {chemin.name}")
        images = []
        doc = fitz.open(str(chemin))
        for page in doc:
            # zoom x3 ≈ 300 DPI, pour une bonne qualité OCR
            pix = page.get_pixmap(matrix=fitz.Matrix(3, 3))
            img_bytes = pix.tobytes("png")
            image = Image.open(io.BytesIO(img_bytes)).copy()
            images.append(image)
        doc.close()
        return images
    else:
        return [Image.open(chemin)]


def extraire_texte_ocr(images: list[Image.Image]) -> str:
    """Extrait le texte brut de chaque page via Tesseract (français + anglais)."""
    texte_complet = ""
    for i, image in enumerate(images, start=1):
        image_traitee = pretraiter_image(image)
        texte_page = pytesseract.image_to_string(image_traitee, lang="fra+eng")
        texte_complet += f"--- Page {i} ---\n{texte_page}\n"
        logger.info(f"Page {i} : {len(texte_page)} caractères extraits")

    return texte_complet


def structurer_via_llm(texte_ocr: str) -> dict:
    """Envoie le texte OCR au LLM et récupère un JSON structuré."""
    prompt = PromptManager.load("ocr_extraction", texte_ocr=texte_ocr)

    client = LLMClient()
    resultat = client.chat_json(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
        max_tokens=2000,
    )
    return resultat


def valider_coherence(donnees: dict) -> list[str]:
    """
    Vérifie la cohérence des totaux (§3.2 du cahier des charges).
    Retourne une liste d'anomalies (vide si tout est cohérent).
    """
    anomalies = []

    lignes = donnees.get("lignes", [])
    somme_lignes = sum(l.get("total_ht", 0) for l in lignes)
    montant_ht = donnees.get("totaux", {}).get("montant_ht", 0)

    if abs(somme_lignes - montant_ht) > 1:
        anomalies.append(
            f"Somme des lignes ({somme_lignes:.2f}) != montant HT déclaré ({montant_ht:.2f})"
        )

    montant_tva = donnees.get("totaux", {}).get("montant_tva", 0)
    montant_ttc = donnees.get("totaux", {}).get("montant_ttc", 0)

    if abs((montant_ht + montant_tva) - montant_ttc) > 1:
        anomalies.append(
            f"HT + TVA ({montant_ht + montant_tva:.2f}) != TTC déclaré ({montant_ttc:.2f})"
        )

    return anomalies


def trouver_client_id(erp: ERPClient, nom_client: str) -> int | None:
    """Cherche un client existant dans l'ERP par correspondance approximative du nom."""
    clients = erp.get_clients()
    nom_client_lower = nom_client.strip().lower()

    for client in clients:
        if client["nom"].strip().lower() == nom_client_lower:
            return client["id"]

    for client in clients:
        if nom_client_lower in client["nom"].lower() or client["nom"].lower() in nom_client_lower:
            return client["id"]

    return None


def trouver_produit_id(erp: ERPClient, reference: str) -> int | None:
    """Cherche un produit existant dans l'ERP par référence."""
    produits = erp.get_produits()
    for produit in produits:
        if produit["reference"].strip().upper() == reference.strip().upper():
            return produit["id"]
    return None


def traiter_facture(chemin_fichier: str, injecter: bool = False) -> dict:
    """
    Pipeline complet pour une facture.
    injecter=True -> crée réellement la facture dans l'ERP.
    injecter=False -> extraction + validation seulement (mode test).
    """
    logger.info(f"=== Traitement de {chemin_fichier} ===")

    images = charger_pages(chemin_fichier)
    texte_ocr = extraire_texte_ocr(images)

    logger.info("Structuration via le LLM...")
    donnees = structurer_via_llm(texte_ocr)

    anomalies = valider_coherence(donnees)
    if anomalies:
        logger.warning(f"Anomalies détectées : {anomalies}")
    else:
        logger.info("Cohérence des totaux : OK")

    score_confiance = donnees.get("meta", {}).get("score_confiance", 0)
    logger.info(f"Score de confiance OCR/IA : {score_confiance}")

    resultat = {
        "donnees_extraites": donnees,
        "anomalies": anomalies,
        "injecte": False,
    }

    if injecter:
        erp = ERPClient()

        client_id = trouver_client_id(erp, donnees["destinataire"]["client"])
        if not client_id:
            logger.error(f"Client introuvable dans l'ERP : {donnees['destinataire']['client']}")
            resultat["erreur"] = "Client introuvable"
            return resultat

        lignes_erp = []
        for ligne in donnees["lignes"]:
            produit_id = trouver_produit_id(erp, ligne["reference"])
            if not produit_id:
                logger.error(f"Produit introuvable dans l'ERP : {ligne['reference']}")
                resultat["erreur"] = f"Produit introuvable : {ligne['reference']}"
                return resultat

            lignes_erp.append({
                "produit_id": produit_id,
                "quantite": ligne["quantite"],
                "prix_unitaire_ht": ligne["prix_unitaire_ht"],
                "remise": ligne.get("remise", 0),
            })

        payload = {
            "client_id": client_id,
            "date_emission": donnees["identifiants"]["date_emission"],
            "date_echeance": donnees["identifiants"]["date_echeance"],
            "lignes": lignes_erp,
        }

        try:
            facture_creee = erp.create_facture(payload)
            logger.info(f"Facture créée dans l'ERP : {facture_creee['numero']}")
            resultat["injecte"] = True
            resultat["facture_erp"] = facture_creee
        except ERPClientError as e:
            logger.error(f"Échec de l'injection : {e}")
            resultat["erreur"] = str(e)

    return resultat


if __name__ == "__main__":
    import json

    chemin = sys.argv[1] if len(sys.argv) > 1 else "data/inputs/facture_test.pdf"
    injecter = "--inject" in sys.argv

    resultat = traiter_facture(chemin, injecter=injecter)

    print("\n" + "=" * 50)
    print(json.dumps(resultat, indent=2, ensure_ascii=False))