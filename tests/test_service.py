import json
import subprocess
import unittest
from unittest import mock

from app.config import Settings
from app.engines import DetectionEngine
from app.engines import HybridDetectionEngine
from app.engines import LlamaCppCliEngine
from app.engines import OpenAIChatCompletionsEngine
from app.engines import RuleEngine
from app.engines import _parse_model_output
from app.entities import Entity
from app.service import MaskingService


class FakeCustomerServiceModelEngine(DetectionEngine):
    name = "fake-customer-service-model"

    def detect(self, text: str) -> list[Entity]:
        entities = []
        phone = "138-0013-8000"
        address = "深圳市南山区科技园科苑路15号"
        phone_start = text.find(phone)
        if phone_start != -1:
            entities.append(
                Entity(
                    entity_type="phone",
                    start=phone_start,
                    end=phone_start + len(phone),
                    value=phone,
                    detector="model",
                    confidence=0.9,
                )
            )
        address_start = text.find(address)
        if address_start != -1:
            entities.append(
                Entity(
                    entity_type="address",
                    start=address_start,
                    end=address_start + len(address),
                    value=address,
                    detector="model",
                    confidence=0.9,
                )
            )
        return entities


class MaskingServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.service = MaskingService(Settings(), engine=RuleEngine())

    def test_mask_phone_name_and_address(self) -> None:
        result = self.service.mask("姓名张三，手机号13800138000，地址上海市浦东新区世纪大道100号。")
        self.assertIn("138****8000", result["masked_text"])
        self.assertIn("张*", result["masked_text"])
        self.assertIn("上海市浦东新****", result["masked_text"])
        entity_types = [entity["type"] for entity in result["entities"]]
        self.assertIn("phone", entity_types)
        self.assertIn("name", entity_types)
        self.assertIn("address", entity_types)

    def test_customer_service_dialog_model_engine_masks_more_than_rules(self) -> None:
        text = (
            "客服：您好，请核对下信息。"
            "客户：我叫李四。"
            "客服：您预留的手机号是 138-0013-8000，"
            "收货地址是深圳市南山区科技园科苑路15号，对吗？"
        )
        rule_service = MaskingService(Settings(), engine=RuleEngine())
        enhanced_service = MaskingService(
            Settings(enable_model=True, model_backend="mock"),
            engine=HybridDetectionEngine(RuleEngine(), FakeCustomerServiceModelEngine()),
        )

        rule_result = rule_service.mask(text)
        enhanced_result = enhanced_service.mask(text)

        self.assertNotIn("138****8000", rule_result["masked_text"])
        self.assertIn("138****8000", enhanced_result["masked_text"])
        self.assertIn("深圳市南山区****", enhanced_result["masked_text"])
        self.assertGreater(len(enhanced_result["entities"]), len(rule_result["entities"]))
        self.assertEqual(enhanced_result["engine"], "hybrid")
        enhanced_types = [entity["type"] for entity in enhanced_result["entities"]]
        self.assertIn("phone", enhanced_types)
        self.assertIn("address", enhanced_types)

    def test_hybrid_engine_falls_back_to_rules_when_model_fails(self) -> None:
        class BrokenModelEngine(DetectionEngine):
            name = "broken-model"

            def detect(self, text: str) -> list[Entity]:
                raise RuntimeError("model failed")

        hybrid_service = MaskingService(
            Settings(enable_model=True, model_backend="mock"),
            engine=HybridDetectionEngine(RuleEngine(), BrokenModelEngine()),
        )
        text = "姓名张三，手机号13800138000，地址上海市浦东新区世纪大道100号。"

        result = hybrid_service.mask(text)

        self.assertEqual(result["engine"], "hybrid")
        self.assertIn("138****8000", result["masked_text"])
        self.assertIn("张*", result["masked_text"])
        self.assertIn("上海市浦东新****", result["masked_text"])

    def test_mask_country_code_phone_and_explicit_address(self) -> None:
        result = self.service.mask("客服：请核对，联系人王五，电话是+86 13800138000，地址广州天河区体育西路101号。")

        self.assertIn("861****8000", result["masked_text"])
        self.assertIn("王*", result["masked_text"])
        self.assertIn("地址广州天河区体****", result["masked_text"])
        entity_types = [entity["type"] for entity in result["entities"]]
        self.assertIn("name", entity_types)
        self.assertIn("phone", entity_types)
        self.assertIn("address", entity_types)

    def test_mask_dialog_without_pii_keeps_text_unchanged(self) -> None:
        text = "客服：您好，本次工单已升级处理，预计48小时内回复，请保持电话畅通。"
        result = self.service.mask(text)

        self.assertEqual(result["masked_text"], text)
        self.assertEqual(result["entities"], [])

    def test_mask_explicit_residence_address(self) -> None:
        result = self.service.mask("客服：请提供住址。客户：住址：成都市武侯区天府大道北段1700号。")

        self.assertIn("住址：成都市武侯****", result["masked_text"])
        self.assertEqual([entity["type"] for entity in result["entities"]], ["address"])

    def test_mask_email_and_id_card_in_customer_dialog(self) -> None:
        result = self.service.mask(
            "客服：请核对信息。客户：姓名张三，邮箱zhangsan@example.com，"
            "身份证号110105199001011234，手机号13800138000，地址北京市朝阳区建国路88号。"
        )

        self.assertIn("zh***@example.com", result["masked_text"])
        self.assertIn("110105********1234", result["masked_text"])
        self.assertIn("138****8000", result["masked_text"])
        entity_types = [entity["type"] for entity in result["entities"]]
        self.assertIn("email", entity_types)
        self.assertIn("id_card", entity_types)
        self.assertIn("phone", entity_types)
        self.assertIn("address", entity_types)

    def test_mask_email_only_keeps_domain_visible(self) -> None:
        result = self.service.mask("客户邮箱是li@example.com，请发送电子发票。")

        self.assertIn("li***@example.com", result["masked_text"])
        self.assertEqual([entity["type"] for entity in result["entities"]], ["email"])


class LlamaCppEngineTest(unittest.TestCase):
    def test_parse_model_output_accepts_code_fence_and_entities_object(self) -> None:
        output = """```json
{"entities":[{"type":"phone","start":5,"end":18,"value":"138-0013-8000"}]}
```"""
        entities = _parse_model_output(output, "联系电话138-0013-8000")
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0].entity_type, "phone")
        self.assertEqual(entities[0].value, "138-0013-8000")

    def test_parse_model_output_falls_back_to_chinese_keyed_block(self) -> None:
        output = """```json
[
  "姓名": "张三",
  "手机号": "13800138000",
  "地址": "上海市浦东新区世纪大道100号"
]
```"""
        entities = _parse_model_output(
            output,
            "客服：您好，为了确认订单信息，请问您是张三吗？您预留的手机号是13800138000，收货地址是上海市浦东新区世纪大道100号，对吗？",
        )
        self.assertEqual([entity.entity_type for entity in entities], ["name", "phone", "address"])
        self.assertEqual(entities[0].value, "张三")
        self.assertEqual(entities[1].value, "13800138000")
        self.assertEqual(entities[2].value, "上海市浦东新区世纪大道100号")

    def test_llama_cpp_engine_invokes_runner_and_parses_output(self) -> None:
        def fake_runner(*args, **kwargs):
            self.assertIn("请从文本中识别姓名、手机号、地址", args[0][4])
            self.assertIn("--single-turn", args[0])
            self.assertIn("--json-schema", args[0])
            return subprocess.CompletedProcess(
                args=args[0],
                returncode=0,
                stdout='[{"type":"name","start":2,"end":4,"value":"张三"}]',
                stderr="",
            )

        engine = LlamaCppCliEngine("/models/qwen.gguf", runner=fake_runner)
        engine.binary = "python3"

        entities = engine.detect("姓名张三")

        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0].entity_type, "name")
        self.assertEqual(entities[0].value, "张三")

    def test_llama_cpp_engine_prefers_llama_completion_over_llama_cli(self) -> None:
        engine = LlamaCppCliEngine("/models/qwen.gguf")
        engine.binary = "/opt/homebrew/bin/llama-cli"

        with mock.patch("app.engines.shutil.which", return_value="/opt/homebrew/bin/llama-cli"):
            with mock.patch("app.engines.os.path.isfile", side_effect=lambda path: path == "/opt/homebrew/bin/llama-completion"):
                with mock.patch("app.engines.os.access", return_value=True):
                    self.assertEqual(engine._resolve_binary(), "/opt/homebrew/bin/llama-completion")

    def test_llama_cpp_engine_reads_json_from_stderr_when_needed(self) -> None:
        def fake_runner(*args, **kwargs):
            return subprocess.CompletedProcess(
                args=args[0],
                returncode=0,
                stdout="Loading model...\n",
                stderr='[{"type":"phone","start":4,"end":15,"value":"13800138000"}]',
            )

        engine = LlamaCppCliEngine("/models/qwen.gguf", runner=fake_runner)
        engine.binary = "python3"

        entities = engine.detect("手机号13800138000")

        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0].entity_type, "phone")
        self.assertEqual(entities[0].value, "13800138000")

    def test_parse_model_output_supports_email_and_id_card(self) -> None:
        output = """[
  {"type": "email", "start": 0, "end": 19, "value": "zhangsan@example.com"},
  {"type": "id_card", "start": 24, "end": 42, "value": "110105199001011234"}
]"""
        text = "zhangsan@example.com 身份证号110105199001011234"
        entities = _parse_model_output(output, text)

        self.assertEqual([entity.entity_type for entity in entities], ["email", "id_card"])
        self.assertEqual(entities[0].value, "zhangsan@example.com")
        self.assertEqual(entities[1].value, "110105199001011234")

    def test_parse_model_output_recovers_entity_positions_from_value(self) -> None:
        output = """[
  {"type": "name", "start": 13800138000, "end": 13800138000, "value": "张三"},
  {"type": "address", "start": 13800138000, "end": 13800138000, "value": "上海市浦东新区世纪大道100号"},
  {"type": "start", "start": 13800138000, "end": 13800138000, "value": "对吗？"}
]"""
        text = "客服：您好，为了确认订单信息，请问您是张三吗？您预留的手机号是13800138000，收货地址是上海市浦东新区世纪大道100号，对吗？"
        entities = _parse_model_output(output, text)

        self.assertEqual([entity.entity_type for entity in entities], ["name", "address"])
        self.assertEqual(entities[0].value, "张三")
        self.assertEqual(entities[1].value, "上海市浦东新区世纪大道100号")

    def test_parse_model_output_ignores_terminal_noise_around_json(self) -> None:
        output = """Loading model...
> prompt text
[
  {"type": "phone", "start": 13800138000, "end": 13800138000, "value": "13800138000"}
]
Exiting...
"""
        entities = _parse_model_output(output, "手机号13800138000")
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0].entity_type, "phone")
        self.assertEqual(entities[0].value, "13800138000")

    def test_parse_model_output_skips_non_json_bracket_blocks(self) -> None:
        output = """available commands:
  [ Prompt: 499.1 t/s | Generation: 135.0 t/s ]
[
  {"type": "phone", "start": 13800138000, "end": 13800138000, "value": "13800138000"}
]
"""
        entities = _parse_model_output(output, "手机号13800138000")
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0].entity_type, "phone")

    def test_llama_cpp_engine_recovers_entities_from_raw_output_when_json_invalid(self) -> None:
        def fake_runner(*args, **kwargs):
            return subprocess.CompletedProcess(
                args=args[0],
                returncode=0,
                stdout="识别结果：张三 13800138000 上海市浦东新区世纪大道100号",
                stderr="",
            )

        engine = LlamaCppCliEngine("/models/qwen.gguf", runner=fake_runner)
        engine.binary = "python3"

        entities = engine.detect("姓名张三，手机号13800138000，地址上海市浦东新区世纪大道100号。")

        self.assertEqual([entity.entity_type for entity in entities], ["name", "phone", "address"])

    def test_llama_cpp_engine_uses_fallback_prompt_when_primary_parse_fails(self) -> None:
        responses = [
            subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="无效输出",
                stderr="",
            ),
            subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout='{"姓名":"张三","手机号":"13800138000","地址":"上海市浦东新区世纪大道100号","邮箱":"","身份证号":""}',
                stderr="",
            ),
        ]

        def fake_runner(*args, **kwargs):
            return responses.pop(0)

        engine = LlamaCppCliEngine("/models/qwen.gguf", runner=fake_runner)
        engine.binary = "python3"

        entities = engine.detect("姓名张三，手机号13800138000，地址上海市浦东新区世纪大道100号。")

        self.assertEqual([entity.entity_type for entity in entities], ["name", "phone", "address"])
        self.assertEqual(engine.error_count, 0)


class OpenAIEngineTest(unittest.TestCase):
    def test_openai_engine_parses_chat_completions_response(self) -> None:
        captured = {}

        def fake_requester(request, timeout_seconds):
            captured["url"] = request.full_url
            captured["timeout_seconds"] = timeout_seconds
            payload = json.loads(request.data.decode("utf-8"))
            captured["payload"] = payload
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": '[{"type":"name","start":2,"end":4,"value":"张三"}]'
                            }
                        }
                    ]
                },
                ensure_ascii=False,
            )

        engine = OpenAIChatCompletionsEngine(
            api_key="test-key",
            model="gpt-test",
            requester=fake_requester,
        )

        entities = engine.detect("姓名张三")

        self.assertEqual(captured["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(captured["timeout_seconds"], 30)
        self.assertEqual(captured["payload"]["model"], "gpt-test")
        self.assertIn("json_schema", captured["payload"]["response_format"]["type"])
        schema = captured["payload"]["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["type"], "object")
        self.assertEqual(schema["properties"]["entities"]["type"], "array")
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0].entity_type, "name")
        self.assertEqual(entities[0].value, "张三")

    def test_openai_engine_uses_fallback_prompt_when_primary_parse_fails(self) -> None:
        responses = [
            json.dumps({"choices": [{"message": {"content": "无效输出"}}]}, ensure_ascii=False),
            json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": '{"姓名":"张三","手机号":"13800138000","地址":"","邮箱":"","身份证号":""}'
                            }
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        ]

        def fake_requester(request, timeout_seconds):
            return responses.pop(0)

        engine = OpenAIChatCompletionsEngine(
            api_key="test-key",
            model="gpt-test",
            requester=fake_requester,
        )

        entities = engine.detect("姓名张三，手机号13800138000。")

        self.assertEqual([entity.entity_type for entity in entities], ["name", "phone"])
        self.assertEqual(engine.error_count, 0)


if __name__ == "__main__":
    unittest.main()
