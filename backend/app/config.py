from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    # Seconds to wait for a generation. Reasoning models such as qwen3 can take minutes.
    ollama_timeout: int = 600
    database_path: str = "./data/job_assistant.sqlite3"
    # OCR for scanned PDFs (needs Tesseract installed). Language codes as Tesseract
    # uses them, e.g. "eng" or "eng+deu".
    ocr_enabled: bool = True
    ocr_language: str = "eng"
    # Eval cases saved from your own data; git-ignored so they are never committed.
    eval_private_dir: str = "./evals/cases/private"
    # Optional semantic retrieval. Leave empty to send every verified record.
    ollama_embed_model: str = ""
    evidence_top_k: int = 8
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
