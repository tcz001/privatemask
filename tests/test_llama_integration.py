import os
import unittest

from app.config import Settings
from app.service import MaskingService


class LlamaCppIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.model_path = os.getenv("MASKING_MODEL_PATH", "")
        self.binary = os.getenv("LLAMA_CPP_BINARY", "")
        if not self.model_path or not self.binary:
            self.skipTest("MASKING_MODEL_PATH or LLAMA_CPP_BINARY is not configured")
        if not os.path.isfile(self.model_path):
            self.skipTest(f"GGUF model not found: {self.model_path}")
        if not os.path.isfile(self.binary):
            self.skipTest(f"llama-cli not found: {self.binary}")

    def test_llama_cpp_model_masks_customer_service_dialog(self) -> None:
        service = MaskingService(
            Settings(enable_model=True, model_backend="llama.cpp", model_path=self.model_path)
        )

        result = service.mask(
            "客服：您好，为了确认订单信息，请问您是张三吗？"
            "您预留的手机号是13800138000，收货地址是上海市浦东新区世纪大道100号，对吗？"
        )

        entity_types = [entity["type"] for entity in result["entities"]]
        self.assertIn("name", entity_types)
        self.assertIn("phone", entity_types)
        self.assertIn("address", entity_types)
        self.assertIn("138****8000", result["masked_text"])


if __name__ == "__main__":
    unittest.main()
