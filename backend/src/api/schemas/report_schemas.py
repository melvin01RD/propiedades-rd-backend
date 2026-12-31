from pydantic import BaseModel, model_validator

from src.api.schemas.common import optional_text
from src.persistence.models.report import ReportReason


class ReportCreate(BaseModel):
    reason: ReportReason
    details: optional_text(1000) = None

    @model_validator(mode="after")
    def other_needs_details(self):
        if self.reason == ReportReason.other and not self.details:
            raise ValueError("Cuéntanos qué pasa con el anuncio")
        return self
