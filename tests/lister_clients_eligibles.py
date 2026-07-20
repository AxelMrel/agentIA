import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.erp_client import ERPClient

client = ERPClient()
clients = client.get_clients()

print(f"{'ID':<4} {'Nom':<35} {'Nb factures'}")
print("-" * 55)

for c in clients:
    factures = client.get_client_factures(c["id"])
    marqueur = " ✓ éligible" if len(factures) >= 5 else ""
    print(f"{c['id']:<4} {c['nom']:<35} {len(factures)}{marqueur}")