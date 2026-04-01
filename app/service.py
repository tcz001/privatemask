from typing import Dict
from typing import Optional

from .anonymizer import mask_text
from .config import Settings
from .engines import DetectionEngine
from .engines import build_engine


class MaskingService:
    def __init__(self, settings: Settings, engine: Optional[DetectionEngine] = None):
        self.settings = settings
        self.engine = engine or build_engine(settings)

    def mask(self, text: str) -> Dict[str, object]:
        if not text:
            raise ValueError("text is required")
        if len(text) > self.settings.request_max_chars:
            raise ValueError(f"text exceeds max length {self.settings.request_max_chars}")

        entities = self.engine.detect(text)
        masked_text, entity_results = mask_text(text, entities)
        return {
            "engine": self.engine.name,
            "masked_text": masked_text,
            "entities": entity_results,
        }
