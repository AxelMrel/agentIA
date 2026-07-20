import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.llm_client import LLMClient

def test_chat_simple():
    client = LLMClient()
    response = client.chat([
        {"role": "user", "content": "Réponds uniquement par: OK"}
    ])
    print(f"Réponse reçue : {response}")
    assert len(response) > 0

def test_chat_json():
    client = LLMClient()
    result = client.chat_json([
        {"role": "system", "content": "Tu réponds uniquement en JSON valide, sans texte autour."},
        {"role": "user", "content": 'Donne un JSON avec les clés "nom" et "age" pour une personne fictive.'}
    ])
    print(f"JSON reçu : {result}")
    assert "nom" in result

if __name__ == "__main__":
    test_chat_simple()
    test_chat_json()
    print("\nTous les tests sont passés ✓")