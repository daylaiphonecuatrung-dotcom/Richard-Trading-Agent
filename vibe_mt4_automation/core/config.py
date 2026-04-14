import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    # Telegram Bot
    API_ID = os.getenv("API_ID")
    API_HASH = os.getenv("API_HASH")
    BOT_TOKEN = os.getenv("BOT_TOKEN")
    ADMIN_ID = int(os.getenv("ADMIN_ID", 0))

    # MT4 DWX Connect Configuration
    MT4_FILES_DIR = os.getenv("MT4_FILES_DIR", "C:/Users/Admin/AppData/Roaming/MetaQuotes/Terminal/XXX/MQL4/Files")

    # Richard-Trading Configuration
    LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai")
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    
    # Project paths
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_DIR = os.path.join(BASE_DIR, "data")
    
config = Config()
