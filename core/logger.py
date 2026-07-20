"""
Journalisation unifiée pour tous les agents.
Écrit à la fois en console (coloré via rich) et dans un fichier de log.
"""
import logging
from pathlib import Path
from rich.logging import RichHandler

LOG_DIR = Path(__file__).parent.parent / "data" / "outputs" / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)

    if logger.handlers:
        return logger  # évite les doublons de handlers si appelé plusieurs fois

    logger.setLevel(logging.INFO)

    # Handler console (coloré)
    console_handler = RichHandler(rich_tracebacks=True, show_path=False)
    console_handler.setLevel(logging.INFO)

    # Handler fichier
    file_handler = logging.FileHandler(LOG_DIR / f"{name}.log", encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

    return logger