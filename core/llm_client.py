"""
Client pour l'appel au LLM via OpenRouter.
Utilisé par tous les agents pour la structuration, le raisonnement et l'extraction.
"""
import os
import json
import time
import requests
from dotenv import load_dotenv

load_dotenv()


class LLMClientError(Exception):
    """Erreur levée lors d'un échange avec le LLM."""
    pass


class LLMClient:
    ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, api_key: str = None, model: str = None):
        self.api_key = api_key or os.getenv("OPENROUTER_API_KEY", "")
        self.model = model or os.getenv(
            "OPENROUTER_MODEL",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
        )

        if not self.api_key:
            raise LLMClientError("OPENROUTER_API_KEY doit être défini (voir .env)")

    def chat(
        self,
        messages: list,
        temperature: float = 0.2,
        max_tokens: int = 2000,
        reasoning: bool = False,
        max_retries: int = 3,
    ) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if reasoning:
            payload["reasoning"] = {"enabled": True}

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        last_error = None
        for attempt in range(1, max_retries + 1):
            try:
                response = requests.post(
                    self.ENDPOINT,
                    headers=headers,
                    data=json.dumps(payload),
                    timeout=60,
                )

                if response.status_code == 429:
                    last_error = f"Rate limit dépassé (429) : {response.text[:200]}"
                    wait = 2 ** attempt
                    time.sleep(wait)
                    continue

                if response.status_code >= 400:
                    raise LLMClientError(
                        f"Erreur API OpenRouter {response.status_code}: {response.text}"
                    )

                data = response.json()
                return data["choices"][0]["message"]["content"]

            except requests.exceptions.RequestException as e:
                last_error = str(e)
                wait = 2 ** attempt
                time.sleep(wait)

        raise LLMClientError(f"Échec après {max_retries} tentatives: {last_error}")

    def chat_json(self, messages: list, **kwargs) -> dict:
        """
        Comme chat(), mais parse et retourne directement un objet JSON.
        Utile quand le prompt demande explicitement une réponse au format JSON.
        """
        raw = self.chat(messages, **kwargs)
        cleaned = raw.strip()

        # Cas 1 : le modèle a bien répondu en JSON pur (parfois entouré de ```json)
        if cleaned.startswith("```"):
            cleaned = cleaned.split("```")[1]
            if cleaned.startswith("json"):
                cleaned = cleaned[4:]
            cleaned = cleaned.strip()

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass

        # Cas 2 : le modèle a "pensé à voix haute" avant/après le JSON (modèles reasoning)
        # On extrait la plus grande sous-chaîne entre la première { et la dernière }
        debut = raw.find("{")
        fin = raw.rfind("}")

        if debut != -1 and fin != -1 and fin > debut:
            candidat = raw[debut:fin + 1]
            try:
                return json.loads(candidat)
            except json.JSONDecodeError as e:
                raise LLMClientError(
                    f"Réponse du modèle non valide en JSON même après extraction: {e}\n"
                    f"Contenu reçu: {raw[:800]}"
                )

        raise LLMClientError(
            f"Aucun JSON trouvé dans la réponse du modèle.\nContenu reçu: {raw[:800]}"
        )