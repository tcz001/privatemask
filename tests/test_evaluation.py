import json
import unittest
from pathlib import Path

from app.engines import DetectionEngine
from app.engines import HybridDetectionEngine
from app.engines import RuleEngine
from app.entities import Entity


DATASET_PATH = Path(__file__).parent / "fixtures" / "customer_service_eval_dataset.json"


class FakeEnhancedModelEngine(DetectionEngine):
    name = "fake-enhanced-model"

    _entity_map = {
        "王小明": "name",
        "李四": "name",
        "王五": "name",
        "欧阳娜娜": "name",
        "138-0013-8000": "phone",
        "138 0013 8000": "phone",
        "+86 13800138000": "phone",
        "上海市浦东新区世纪大道100号": "address",
        "深圳市南山区科技园科苑路15号": "address",
        "北京市朝阳区酒仙桥路10号": "address",
        "广州天河区体育西路101号": "address",
        "成都市武侯区天府大道北段1700号": "address",
    }

    def detect(self, text: str) -> list[Entity]:
        entities = []
        for value, entity_type in self._entity_map.items():
            start = text.find(value)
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


def load_eval_dataset() -> list[dict]:
    with DATASET_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def gold_entities(case: dict) -> set[tuple[str, int, int, str]]:
    entities = set()
    for item in case["entities"]:
        value = item["value"]
        start = case["text"].find(value)
        if start == -1:
            raise AssertionError(f"gold value not found in case {case['id']}: {value}")
        entities.add((item["type"], start, start + len(value), value))
    return entities


def predicted_entities(engine: DetectionEngine, text: str) -> set[tuple[str, int, int, str]]:
    return {(entity.entity_type, entity.start, entity.end, entity.value) for entity in engine.detect(text)}


def evaluate_engine(engine: DetectionEngine, cases: list[dict]) -> dict:
    tp = 0
    fp = 0
    fn = 0
    case_details = []
    for case in cases:
        gold = gold_entities(case)
        predicted = predicted_entities(engine, case["text"])
        case_tp = gold & predicted
        case_fp = predicted - gold
        case_fn = gold - predicted
        tp += len(case_tp)
        fp += len(case_fp)
        fn += len(case_fn)
        case_details.append(
            {
                "id": case["id"],
                "tp": len(case_tp),
                "fp": len(case_fp),
                "fn": len(case_fn),
            }
        )
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "false_positive_rate": fp / (tp + fp) if tp + fp else 0.0,
        "false_negative_rate": fn / (tp + fn) if tp + fn else 0.0,
        "cases": case_details,
    }


class EvaluationDatasetTest(unittest.TestCase):
    def test_customer_service_eval_dataset_is_well_formed(self) -> None:
        cases = load_eval_dataset()

        self.assertGreaterEqual(len(cases), 8)
        for case in cases:
            self.assertIn("id", case)
            self.assertIn("text", case)
            self.assertIn("entities", case)
            self.assertEqual(len(case["entities"]), len(gold_entities(case)))

    def test_rule_and_hybrid_metrics_on_customer_service_dataset(self) -> None:
        cases = load_eval_dataset()
        rule_metrics = evaluate_engine(RuleEngine(), cases)
        hybrid_metrics = evaluate_engine(
            HybridDetectionEngine(RuleEngine(), FakeEnhancedModelEngine()),
            cases,
        )

        self.assertEqual(rule_metrics["tp"], 7, msg=rule_metrics)
        self.assertEqual(rule_metrics["fp"], 5, msg=rule_metrics)
        self.assertEqual(rule_metrics["fn"], 9, msg=rule_metrics)
        self.assertAlmostEqual(rule_metrics["precision"], 7 / 12, places=6, msg=rule_metrics)
        self.assertAlmostEqual(rule_metrics["recall"], 7 / 16, places=6, msg=rule_metrics)
        self.assertAlmostEqual(rule_metrics["false_positive_rate"], 5 / 12, places=6, msg=rule_metrics)
        self.assertAlmostEqual(rule_metrics["false_negative_rate"], 9 / 16, places=6, msg=rule_metrics)

        self.assertEqual(hybrid_metrics["tp"], 16, msg=hybrid_metrics)
        self.assertEqual(hybrid_metrics["fp"], 0, msg=hybrid_metrics)
        self.assertEqual(hybrid_metrics["fn"], 0, msg=hybrid_metrics)
        self.assertAlmostEqual(hybrid_metrics["precision"], 1.0, places=6, msg=hybrid_metrics)
        self.assertAlmostEqual(hybrid_metrics["recall"], 1.0, places=6, msg=hybrid_metrics)
        self.assertAlmostEqual(hybrid_metrics["false_positive_rate"], 0.0, places=6, msg=hybrid_metrics)
        self.assertAlmostEqual(hybrid_metrics["false_negative_rate"], 0.0, places=6, msg=hybrid_metrics)

        self.assertGreater(hybrid_metrics["recall"], rule_metrics["recall"], msg=(rule_metrics, hybrid_metrics))
        self.assertLess(hybrid_metrics["false_negative_rate"], rule_metrics["false_negative_rate"], msg=(rule_metrics, hybrid_metrics))
        self.assertLess(hybrid_metrics["false_positive_rate"], rule_metrics["false_positive_rate"], msg=(rule_metrics, hybrid_metrics))


if __name__ == "__main__":
    unittest.main()
