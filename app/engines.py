import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from typing import Callable, Iterable, List, Optional

from .config import Settings
from .detectors import detect_all
from .entities import Entity

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
SUPPORTED_MODEL_ENTITY_TYPES = ("name", "phone", "address", "email", "id_card")


class DetectionEngine:
    name = "base"

    def detect(self, text: str) -> List[Entity]:
        raise NotImplementedError


class RuleEngine(DetectionEngine):
    name = "rule"

    def detect(self, text: str) -> List[Entity]:
        return detect_all(text)


class MockModelEngine(DetectionEngine):
    name = "mock-model"

    def detect(self, text: str) -> List[Entity]:
        return []


class HybridDetectionEngine(DetectionEngine):
    name = "hybrid"

    def __init__(self, primary: DetectionEngine, secondary: DetectionEngine):
        self.primary = primary
        self.secondary = secondary
        self.last_secondary_error = ""

    def detect(self, text: str) -> List[Entity]:
        primary_entities = self.primary.detect(text)
        try:
            secondary_entities = self.secondary.detect(text)
            self.last_secondary_error = getattr(self.secondary, "last_error", "")
        except Exception as exc:
            secondary_entities = []
            self.last_secondary_error = f"{type(exc).__name__}: {exc}"
        return _merge_entities(primary_entities + secondary_entities)


class LlamaCppCliEngine(DetectionEngine):
    name = "llama.cpp-cli"

    def __init__(self, model_path: str, runner: Optional[Callable[..., subprocess.CompletedProcess[str]]] = None):
        self.model_path = model_path
        self.binary = os.getenv("LLAMA_CPP_BINARY", "llama-cli")
        self.device = os.getenv("LLAMA_CPP_DEVICE", "none")
        self.runner = runner or subprocess.run
        self.last_error = ""
        self.error_count = 0

    def detect(self, text: str) -> List[Entity]:
        self.last_error = ""
        if not self.model_path:
            raise RuntimeError("MASKING_MODEL_PATH is required for llama.cpp backend")
        binary = self._resolve_binary()

        prompt = (
            _build_structured_detection_prompt("本地模型", text)
        )
        schema = _structured_entity_schema_json()
        command = [
            binary,
            "-m",
            self.model_path,
            "-p",
            prompt,
            "-n",
            "256",
            "--temp",
            "0",
            "--json-schema",
            schema,
            "--device",
            self.device,
        ]
        if os.path.basename(binary) == "llama-cli":
            command.extend(["--single-turn", "--no-display-prompt", "--no-show-timings"])
        else:
            command.extend(["--single-turn", "--no-display-prompt"])
        if self.device == "none":
            command.extend(["--no-op-offload", "--no-kv-offload"])
        try:
            result = self.runner(
                command,
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            self._record_error(f"CalledProcessError: {exc}")
            return []
        model_output = _combine_model_streams(result.stdout, result.stderr)
        try:
            return _parse_model_output(model_output, text)
        except RuntimeError as exc:
            recovered = _recover_entities_from_output(model_output, text)
            if recovered:
                return recovered
            fallback_entities = self._fallback_detect_by_value(binary, text)
            if fallback_entities:
                return fallback_entities
            self._record_error(f"{type(exc).__name__}: {exc}")
            return []

    def _resolve_binary(self) -> str:
        if shutil.which(self.binary):
            if os.path.basename(self.binary) == "llama-cli":
                sibling = os.path.join(os.path.dirname(self.binary), "llama-completion")
                if os.path.isfile(sibling) and os.access(sibling, os.X_OK):
                    return sibling
            return self.binary
        raise RuntimeError(f"{self.binary} is not available in PATH")

    def _record_error(self, message: str) -> None:
        self.last_error = message
        self.error_count += 1

    def _fallback_detect_by_value(self, binary: str, text: str) -> List[Entity]:
        fallback_prompt = (
            _build_value_only_prompt("本地模型", text)
        )
        command = [
            binary,
            "-m",
            self.model_path,
            "-p",
            fallback_prompt,
            "-n",
            "128",
            "--temp",
            "0",
            "--device",
            self.device,
        ]
        if os.path.basename(binary) == "llama-cli":
            command.extend(["--single-turn", "--no-display-prompt", "--no-show-timings"])
        else:
            command.extend(["--single-turn", "--no-display-prompt"])
        if self.device == "none":
            command.extend(["--no-op-offload", "--no-kv-offload"])
        try:
            result = self.runner(
                command,
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError:
            return []
        fallback_output = _combine_model_streams(result.stdout, result.stderr)
        return _parse_chinese_keyed_entities(_sanitize_model_output(fallback_output), text)


class OpenAIChatCompletionsEngine(DetectionEngine):
    name = "openai-chat-completions"

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: int = 30,
        requester: Optional[Callable[[urllib.request.Request, int], str]] = None,
    ):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.requester = requester or _urlopen_requester
        self.last_error = ""
        self.error_count = 0

    def detect(self, text: str) -> List[Entity]:
        self.last_error = ""
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is required for openai backend")
        if not self.model:
            raise RuntimeError("MASKING_OPENAI_MODEL is required for openai backend")

        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {
                    "role": "developer",
                    "content": "你是一个仅用于脱敏的远程模型。只做敏感信息抽取，不要解释。",
                },
                {
                    "role": "user",
                    "content": _build_structured_detection_prompt("远程模型", text),
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "pii_entities",
                    "strict": True,
                    "schema": _structured_entity_schema(),
                },
            },
        }
        request = urllib.request.Request(
            url=f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            raw_response = self.requester(request, self.timeout_seconds)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            self._record_error(f"HTTPError {exc.code}: {detail}")
            return []
        except Exception as exc:
            self._record_error(f"{type(exc).__name__}: {exc}")
            return []
        try:
            data = json.loads(raw_response)
        except json.JSONDecodeError as exc:
            self._record_error(f"JSONDecodeError: {exc}")
            return []

        content = _extract_openai_message_content(data)
        if not content:
            self._record_error("OpenAI response does not contain message content")
            return []
        try:
            return _parse_model_output(content, text)
        except RuntimeError as exc:
            recovered = _recover_entities_from_output(content, text)
            if recovered:
                return recovered
            fallback_entities = self._fallback_detect_by_value(text)
            if fallback_entities:
                return fallback_entities
            self._record_error(f"{type(exc).__name__}: {exc}")
            return []

    def _fallback_detect_by_value(self, text: str) -> List[Entity]:
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {
                    "role": "developer",
                    "content": "你是一个仅用于脱敏的远程模型。只做敏感信息抽取，不要解释。",
                },
                {
                    "role": "user",
                    "content": _build_value_only_prompt("远程模型", text),
                },
            ],
        }
        request = urllib.request.Request(
            url=f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            raw_response = self.requester(request, self.timeout_seconds)
            data = json.loads(raw_response)
        except Exception:
            return []
        content = _extract_openai_message_content(data)
        if not content:
            return []
        return _parse_chinese_keyed_entities(content, text)

    def _record_error(self, message: str) -> None:
        self.last_error = message
        self.error_count += 1


def build_engine(settings: Settings) -> DetectionEngine:
    rule_engine = RuleEngine()
    if not settings.enable_model:
        return rule_engine
    if settings.model_backend == "llama.cpp":
        return HybridDetectionEngine(rule_engine, LlamaCppCliEngine(settings.model_path))
    if settings.model_backend == "openai":
        return HybridDetectionEngine(
            rule_engine,
            OpenAIChatCompletionsEngine(
                api_key=settings.openai_api_key,
                model=settings.openai_model,
                base_url=settings.openai_base_url,
                timeout_seconds=settings.openai_timeout_seconds,
            ),
        )
    if settings.model_backend == "mock":
        return HybridDetectionEngine(rule_engine, MockModelEngine())
    raise ValueError(f"Unsupported model backend: {settings.model_backend}")


def _urlopen_requester(request: urllib.request.Request, timeout_seconds: int) -> str:
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        return response.read().decode("utf-8")


def _build_structured_detection_prompt(model_label: str, text: str) -> str:
    return (
        f"你是一个仅用于脱敏的{model_label}。请从文本中识别姓名、手机号、地址、邮箱、身份证号，"
        "严格返回 JSON 数组。每个元素必须是对象，字段为 type、start、end、value。"
        "不要输出 Markdown，不要输出解释，不要使用中文字段名。\n"
        f"文本：{text}"
    )


def _build_value_only_prompt(model_label: str, text: str) -> str:
    return (
        f"你是一个仅用于脱敏的{model_label}。请从文本中抽取姓名、手机号、地址、邮箱、身份证号。"
        "只输出 JSON 对象，键名固定为 姓名、手机号、地址、邮箱、身份证号。"
        "如果不存在就填空字符串。不要输出其他内容。\n"
        f"文本：{text}"
    )


def _structured_entity_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "entities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "enum": list(SUPPORTED_MODEL_ENTITY_TYPES)},
                        "start": {"type": "integer", "minimum": 0},
                        "end": {"type": "integer", "minimum": 0},
                        "value": {"type": "string"},
                    },
                    "required": ["type", "start", "end", "value"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["entities"],
        "additionalProperties": False,
    }


def _structured_entity_schema_json() -> str:
    return json.dumps(_structured_entity_schema(), ensure_ascii=False)


def _extract_openai_message_content(data: object) -> str:
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    message = choices[0].get("message", {})
    if not isinstance(message, dict):
        return ""
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") in {"text", "output_text"}:
                text_parts.append(str(item.get("text", "")))
        return "\n".join(part for part in text_parts if part)
    return ""


def _parse_model_output(output: str, source_text: str = "") -> List[Entity]:
    payloads = _extract_json_payloads(output)
    last_error: Optional[Exception] = None
    for payload in payloads:
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            fallback_entities = _parse_chinese_keyed_entities(payload, source_text)
            if fallback_entities:
                return fallback_entities
            last_error = exc
            continue
        entities = _entities_from_model_data(data, source_text)
        if entities:
            return entities
    if last_error is not None:
        raise RuntimeError("Model output is not valid JSON") from last_error
    raise RuntimeError("Model output does not contain usable entities")


def _recover_entities_from_output(output: str, source_text: str) -> List[Entity]:
    if not source_text:
        return []
    sanitized_output = _sanitize_model_output(output)
    recovered = []
    for entity in detect_all(source_text):
        if entity.value and _entity_value_present_in_output(entity, sanitized_output):
            recovered.append(entity)
    return _dedupe_recovered_entities(recovered)


def _combine_model_streams(stdout: str, stderr: str) -> str:
    if stdout and stderr:
        return stdout + "\n" + stderr
    return stdout or stderr


def _extract_json_payloads(output: str) -> List[str]:
    stripped = _sanitize_model_output(output)
    if not stripped:
        raise RuntimeError("Model output is empty")
    if stripped.startswith("```"):
        fence_lines = []
        in_fence = False
        for line in stripped.splitlines():
            if line.startswith("```"):
                if in_fence:
                    break
                in_fence = True
                continue
            if in_fence:
                fence_lines.append(line)
        stripped = "\n".join(fence_lines).strip()
    payloads = _extract_json_candidates_by_decoder(stripped)
    array_block = _extract_json_array_block(stripped)
    if array_block:
        payloads.append(array_block)
    payloads = [payload for payload in sorted(set(payloads), key=len, reverse=True) if payload.strip()]
    if not payloads:
        return [stripped]
    return payloads


def _sanitize_model_output(output: str) -> str:
    sanitized = ANSI_ESCAPE_RE.sub("", output)
    sanitized = sanitized.replace("\b", "")
    sanitized = sanitized.replace("\r", "\n")
    sanitized = re.sub(r"\n{2,}", "\n", sanitized)
    return sanitized.strip()


def _extract_json_candidates_by_decoder(text: str) -> List[str]:
    decoder = json.JSONDecoder()
    candidates: List[str] = []
    for index, char in enumerate(text):
        if char not in "[{":
            continue
        try:
            _, end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        candidates.append(text[index:index + end])
    return sorted(set(candidates), key=len, reverse=True)


def _extract_json_array_block(text: str) -> str:
    match = re.search(r"(\[\s*\{[\s\S]*?\}\s*\])", text)
    if match:
        return match.group(1)
    return ""


def _entities_from_model_data(data: object, source_text: str) -> List[Entity]:
    if isinstance(data, dict):
        data = data.get("entities", [])
    if not isinstance(data, list):
        return []
    entities = []
    for item in data:
        if not isinstance(item, dict):
            continue
        entity = _normalize_model_entity(item, source_text)
        if entity is not None:
            entities.append(entity)
    return entities


def _dedupe_recovered_entities(entities: List[Entity]) -> List[Entity]:
    seen = set()
    deduped = []
    for entity in entities:
        key = (entity.entity_type, entity.start, entity.end, entity.value)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(entity)
    return deduped


def _entity_value_present_in_output(entity: Entity, output: str) -> bool:
    if entity.value in output:
        return True
    if entity.entity_type == "address":
        for prefix in ("地址", "住址", "收货地址", "地址：", "住址：", "收货地址："):
            if entity.value.startswith(prefix):
                core = entity.value[len(prefix):]
                if core and core in output:
                    return True
    return False


def _parse_chinese_keyed_entities(payload: str, source_text: str) -> List[Entity]:
    if not source_text:
        return []
    pairs = re.findall(r'"(姓名|手机号|电话|地址|邮箱|身份证号)"\s*:\s*"([^"]+)"', payload)
    if not pairs:
        return []
    entity_type_map = {
        "姓名": "name",
        "手机号": "phone",
        "电话": "phone",
        "地址": "address",
        "邮箱": "email",
        "身份证号": "id_card",
    }
    entities = []
    for key, value in pairs:
        entity_type = entity_type_map.get(key)
        if not entity_type:
            continue
        start = source_text.find(value)
        if start == -1:
            continue
        entities.append(
            Entity(
                entity_type=entity_type,
                start=start,
                end=start + len(value),
                value=value,
                detector="model",
                confidence=0.9,
            )
        )
    return entities


def _normalize_model_entity(item: dict, source_text: str) -> Optional[Entity]:
    entity_type = str(item.get("type", ""))
    value = str(item.get("value", ""))
    if entity_type not in SUPPORTED_MODEL_ENTITY_TYPES or not value:
        return None

    start_raw = item.get("start")
    end_raw = item.get("end")
    start: Optional[int]
    end: Optional[int]
    try:
        start = int(start_raw)
        end = int(end_raw)
    except (TypeError, ValueError):
        start = None
        end = None

    if (
        source_text
        and start is not None
        and end is not None
        and 0 <= start <= end <= len(source_text)
        and source_text[start:end] == value
    ):
        return Entity(
            entity_type=entity_type,
            start=start,
            end=end,
            value=value,
            detector="model",
            confidence=0.9,
        )

    if source_text:
        recovered_start = source_text.find(value)
        if recovered_start != -1:
            return Entity(
                entity_type=entity_type,
                start=recovered_start,
                end=recovered_start + len(value),
                value=value,
                detector="model",
                confidence=0.9,
            )
    return None


def _merge_entities(entities: Iterable[Entity]) -> List[Entity]:
    deduped: List[Entity] = []
    for entity in sorted(entities, key=lambda item: (item.start, -(item.end - item.start), item.entity_type)):
        overlap = next(
            (
                existing
                for existing in deduped
                if not (entity.end <= existing.start or entity.start >= existing.end)
            ),
            None,
        )
        if overlap is None:
            deduped.append(entity)
            continue
        if entity.confidence > overlap.confidence or (
            entity.confidence == overlap.confidence and (entity.end - entity.start) > (overlap.end - overlap.start)
        ):
            deduped.remove(overlap)
            deduped.append(entity)
    return sorted(deduped, key=lambda item: (item.start, item.end))
