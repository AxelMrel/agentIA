"""
Connecteur vers l'API DeDminiERP.
Toutes les interactions avec l'ERP passent par cette classe.
"""
import os
import requests
from dotenv import load_dotenv

load_dotenv()


class ERPClientError(Exception):
    """Erreur levée lors d'un échange avec l'API ERP."""
    pass


class ERPClient:
    def __init__(self, base_url: str = None, token: str = None):
        self.base_url = (base_url or os.getenv("ERP_BASE_URL", "")).rstrip("/")
        self.token = token or os.getenv("ERP_API_TOKEN", "")

        if not self.base_url or not self.token:
            raise ERPClientError(
                "ERP_BASE_URL et ERP_API_TOKEN doivent être définis (voir .env)"
            )

        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        })

    def _request(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}/api{path}"
        try:
            response = self.session.request(method, url, timeout=60, **kwargs)
        except requests.exceptions.RequestException as e:
            raise ERPClientError(f"Erreur réseau vers {url}: {e}")

        if response.status_code >= 400:
            raise ERPClientError(
                f"Erreur API {response.status_code} sur {method} {path}: {response.text}"
            )

        if response.text:
            return response.json()
        return None

    # ── Clients ──────────────────────────────────────────

    def get_clients(self):
        return self._request("GET", "/clients")

    def get_client(self, client_id: int):
        return self._request("GET", f"/clients/{client_id}")

    def get_client_factures(self, client_id: int):
        return self._request("GET", f"/clients/{client_id}/factures")

    # ── Produits ─────────────────────────────────────────

    def get_produits(self):
        return self._request("GET", "/produits")

    def get_produit(self, produit_id: int):
        return self._request("GET", f"/produits/{produit_id}")

    def get_produit_mouvements(self, produit_id: int):
        return self._request("GET", f"/produits/{produit_id}/mouvements")

    # ── Factures ─────────────────────────────────────────

    def get_factures(self, statut: str = None):
        params = {"statut": statut} if statut else {}
        return self._request("GET", "/factures", params=params)

    def get_facture(self, facture_id: int):
        return self._request("GET", f"/factures/{facture_id}")

    def create_facture(self, data: dict):
        return self._request("POST", "/factures", json=data)