import asyncio
from core.logger import setup_logger
from telegram_bot.bot import start_bot

logger = setup_logger("Main")

if __name__ == "__main__":
    logger.info("Initializing Richard-Trading MT4 Automation Hub...")
    try:
        asyncio.run(start_bot())
    except KeyboardInterrupt:
        logger.info("Application stopped gracefully.")
    except Exception as e:
        logger.error(f"Application crashed: {e}")
