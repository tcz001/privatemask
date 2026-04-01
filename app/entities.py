from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class Entity:
    entity_type: str
    start: int
    end: int
    value: str
    detector: str
    confidence: float

    def to_dict(self) -> Dict[str, object]:
        return {
            "type": self.entity_type,
            "start": self.start,
            "end": self.end,
            "value": self.value,
            "detector": self.detector,
            "confidence": self.confidence,
        }
