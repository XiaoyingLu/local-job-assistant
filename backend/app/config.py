from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    # Seconds to wait for a generation. Reasoning models such as qwen3 can take minutes.
    ollama_timeout: int = 600
    # Optional per-task models; empty means use ollama_model. Lets a fast model write
    # drafts while a stronger one analyses the job, or the other way round.
    ollama_analyze_model: str = ""
    ollama_tailor_model: str = ""
    ollama_extract_model: str = ""
    # Judges the sentences of solutions engineer and data analyst drafts. Its probabilities
    # are read, so another model needs its own cut-off (judge.FLAG_FROM). Empty turns it off.
    ollama_judge_model: str = "granite4.1-guardian:8b-q4_K_M"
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
    # Lengthen a cover letter that comes back much shorter than asked with one more
    # request that adds unused source facts.
    letter_expand: bool = True
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def model_for(self, task: str) -> str:
        """The model for a task ("analyze", "tailor" or "extract")."""
        return getattr(self, f"ollama_{task}_model", "") or self.ollama_model

settings = Settings()
