from pydantic import BaseModel, Field

class JobCreate(BaseModel):
    title: str = "Target role"
    company: str = ""
    description: str = Field(min_length=30)
