from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    database_path: str = "./data/job_assistant.sqlite3"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
