"""
Chargement et rendu des prompts depuis le dossier prompts/.
"""
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


class PromptManager:
    @staticmethod
    def load(name: str, **variables) -> str:
        """
        Charge un fichier prompts/{name}.txt et remplace les variables
        au format {{ variable }} par leur valeur.
        """
        path = PROMPTS_DIR / f"{name}.txt"
        if not path.exists():
            raise FileNotFoundError(f"Prompt introuvable : {path}")

        template = path.read_text(encoding="utf-8")

        for key, value in variables.items():
            template = template.replace(f"{{{{ {key} }}}}", str(value))

        return template