from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    database_path: str = "./data/job_assistant.sqlite3"
    # Optional semantic retrieval. Leave empty to send every verified record.
    ollama_embed_model: str = ""
    evidence_top_k: int = 8
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
