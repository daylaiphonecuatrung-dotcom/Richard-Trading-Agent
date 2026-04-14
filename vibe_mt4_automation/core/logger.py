import sys
import logging
import os
from .config import config

def setup_logger(name):
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger  # Tranh them handler trung
    logger.setLevel(logging.DEBUG)

    formatter = logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s')

    # Console Handler — Force UTF-8 de tranh crash tren Windows cp1252
    ch = logging.StreamHandler(stream=sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(formatter)
    if hasattr(ch.stream, 'reconfigure'):
        try:
            ch.stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    logger.addHandler(ch)

    # File Handler — UTF-8
    if not os.path.exists(config.DATA_DIR):
        os.makedirs(config.DATA_DIR)
    fh = logging.FileHandler(
        os.path.join(config.DATA_DIR, 'bot.log'),
        encoding='utf-8'
    )
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    return logger
