from pydantic import BaseModel, Field, ConfigDict

class JobCreate(BaseModel):
    title: str = "Target role"
    company: str = ""
    description: str = Field(min_length=30)

class ExperienceItemInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    category: str = Field(min_length=2, max_length=80)
    content: str = Field(min_length=10, max_length=5000)
    skills: list[str] = Field(default_factory=list)
    company: str = Field(default="", max_length=160)
    project: str = Field(default="", max_length=160)
    role: str = Field(default="", max_length=160)
    start_date: str = Field(default="", max_length=40)
    end_date: str = Field(default="", max_length=40)
    evidence_note: str = Field(default="", max_length=2000)
    verified: bool = False

class ExportRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    summary: str = Field(default="", max_length=5000)
    bullets: list[str] = Field(default_factory=list, max_length=100)
    keywords: list[str] = Field(default_factory=list, max_length=200)
