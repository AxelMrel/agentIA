import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.erp_client import ERPClient

def test_connexion():
    client = ERPClient()

    clients = client.get_clients()
    print(f"✓ {len(clients)} clients récupérés")
    assert isinstance(clients, list)

    produits = client.get_produits()
    print(f"✓ {len(produits)} produits récupérés")
    assert isinstance(produits, list)

    factures = client.get_factures()
    print(f"✓ {len(factures)} factures récupérées")
    assert isinstance(factures, list)

    if clients:
        premier_client = clients[0]
        factures_client = client.get_client_factures(premier_client["id"])
        print(f"✓ {len(factures_client)} factures pour le client '{premier_client['nom']}'")

if __name__ == "__main__":
    test_connexion()
    print("\nTous les tests sont passés ✓")


