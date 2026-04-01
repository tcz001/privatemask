from typing import Iterable, List, Tuple

from .entities import Entity


def mask_text(text: str, entities: Iterable[Entity]) -> Tuple[str, List[dict]]:
    ordered = sorted(entities, key=lambda item: item.start)
    masked_parts = []
    last = 0
    entity_results = []
    for entity in ordered:
        masked_parts.append(text[last:entity.start])
        replacement = _replacement(entity)
        masked_parts.append(replacement)
        entity_results.append({**entity.to_dict(), "replacement": replacement})
        last = entity.end
    masked_parts.append(text[last:])
    return "".join(masked_parts), entity_results


def _replacement(entity: Entity) -> str:
    if entity.entity_type == "phone":
        digits = "".join(char for char in entity.value if char.isdigit())
        if len(digits) >= 7:
            return digits[:3] + "****" + digits[-4:]
        return "***"
    if entity.entity_type == "email":
        local_part, _, domain = entity.value.partition("@")
        if len(local_part) <= 1:
            return "*" + "@" + domain
        visible = local_part[: min(2, len(local_part))]
        return visible + "***@" + domain
    if entity.entity_type == "id_card":
        if len(entity.value) >= 10:
            return entity.value[:6] + "********" + entity.value[-4:]
        return "***"
    if entity.entity_type == "name":
        if len(entity.value) == 2:
            return entity.value[0] + "*"
        return entity.value[0] + "*" * (len(entity.value) - 1)
    if entity.entity_type == "address":
        for prefix in ("地址", "住址", "收货地址"):
            if entity.value.startswith(prefix):
                core = entity.value[len(prefix):]
                return prefix + core[: min(6, len(core))] + "****"
        return entity.value[: min(6, len(entity.value))] + "****"
    return "***"
