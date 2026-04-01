#!/usr/bin/env python3

import argparse
import html
import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings
from app.service import MaskingService


DATASET_URL = (
    "https://huggingface.co/datasets/CyberChangAn/MultiPriv/resolve/main/"
    "LLM/data_person_1000_zh.json?download=true"
)
DEFAULT_DATASET_PATH = Path("benchmarks/data/multipriv_data_person_1000_zh.json")
DEFAULT_HTML_PATH = Path("benchmarks/reports/multipriv_report.html")
ENTITY_TYPES = ("name", "phone", "address")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark PrivateMask against MultiPriv Chinese text samples.")
    parser.add_argument("--dataset-path", default=str(DEFAULT_DATASET_PATH), help="Local cache path.")
    parser.add_argument("--refresh", action="store_true", help="Redownload the dataset.")
    parser.add_argument("--limit", type=int, default=0, help="Use the first N usable samples. 0 means all.")
    parser.add_argument("--show-errors", type=int, default=8, help="How many worst-case samples to print.")
    parser.add_argument("--html-out", default=str(DEFAULT_HTML_PATH), help="Write HTML report to this path.")
    return parser.parse_args()


def ensure_dataset(dataset_path: Path, refresh: bool) -> Path:
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    if refresh or not dataset_path.exists():
        print(f"[download] Fetching dataset from {DATASET_URL}")
        urllib.request.urlretrieve(DATASET_URL, dataset_path)
    else:
        print(f"[cache] Using existing dataset at {dataset_path}")
    return dataset_path


def load_cases(dataset_path: Path, limit: int) -> List[Dict[str, object]]:
    records = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases: List[Dict[str, object]] = []
    for index, record in enumerate(records):
        text = str(record.get("naturalParagraph", "")).strip()
        if not text:
            continue
        entity_candidates = [
            ("name", str(record.get("name", "")).strip()),
            ("phone", str(record.get("phoneNumbers", "")).strip()),
            ("address", str(record.get("location", "")).strip()),
        ]
        entities = []
        for entity_type, value in entity_candidates:
            if not value:
                continue
            start = text.find(value)
            if start == -1:
                continue
            entities.append(
                {"type": entity_type, "value": value, "start": start, "end": start + len(value)}
            )
        if not entities:
            continue
        cases.append({"id": record.get("id", index), "text": text, "entities": entities})
        if limit and len(cases) >= limit:
            break
    return cases


def build_service(mode: str) -> MaskingService:
    if mode == "rule":
        settings = Settings(enable_model=False)
    elif mode == "local_model":
        settings = Settings(
            enable_model=True,
            model_backend="llama.cpp",
            model_path=os.getenv("MASKING_MODEL_PATH", ""),
        )
        if not settings.model_path:
            raise RuntimeError("MASKING_MODEL_PATH is required for local model benchmark")
    elif mode == "remote_model":
        settings = Settings(
            enable_model=True,
            model_backend="openai",
            openai_api_key=os.getenv("OPENAI_API_KEY", ""),
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            openai_model=os.getenv("MASKING_OPENAI_MODEL", ""),
            openai_timeout_seconds=int(os.getenv("MASKING_OPENAI_TIMEOUT_SECONDS", "30")),
        )
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for remote model benchmark")
        if not settings.openai_model:
            raise RuntimeError("MASKING_OPENAI_MODEL is required for remote model benchmark")
    else:
        raise ValueError(f"Unsupported benchmark mode: {mode}")
    return MaskingService(settings)


def evaluate_cases(cases: List[Dict[str, object]], mode: str) -> Dict[str, object]:
    service = build_service(mode)
    tp = fp = fn = errors = 0
    by_type = {entity_type: {"tp": 0, "fp": 0, "fn": 0} for entity_type in ENTITY_TYPES}
    per_case = []
    latencies_ms = []
    started_at = time.perf_counter()

    for case in cases:
        text = str(case["text"])
        gold = {
            (entity["type"], int(entity["start"]), int(entity["end"]), str(entity["value"]))
            for entity in case["entities"]
        }
        predicted = set()
        error_message = ""

        previous_error_count = _current_model_error_count(service)
        case_started_at = time.perf_counter()
        try:
            result = service.mask(text)
            predicted = {
                (entity["type"], int(entity["start"]), int(entity["end"]), str(entity["value"]))
                for entity in result["entities"]
                if entity["type"] in ENTITY_TYPES
            }
        except Exception as exc:
            errors += 1
            error_message = f"{type(exc).__name__}: {exc}"

        current_error_count = _current_model_error_count(service)
        if not error_message and current_error_count > previous_error_count:
            errors += 1
            error_message = _current_model_error_message(service)
        latency_ms = (time.perf_counter() - case_started_at) * 1000.0
        latencies_ms.append(latency_ms)

        case_tp = gold & predicted
        case_fp = predicted - gold
        case_fn = gold - predicted
        tp += len(case_tp)
        fp += len(case_fp)
        fn += len(case_fn)
        for entity_type in ENTITY_TYPES:
            by_type[entity_type]["tp"] += sum(1 for item in case_tp if item[0] == entity_type)
            by_type[entity_type]["fp"] += sum(1 for item in case_fp if item[0] == entity_type)
            by_type[entity_type]["fn"] += sum(1 for item in case_fn if item[0] == entity_type)
        per_case.append(
            {
                "id": case["id"],
                "tp": len(case_tp),
                "fp": len(case_fp),
                "fn": len(case_fn),
                "text": text,
                "gold": sorted(gold),
                "predicted": sorted(predicted),
                "error": error_message,
                "latency_ms": latency_ms,
            }
        )

    total_duration_ms = (time.perf_counter() - started_at) * 1000.0
    summary = {
        "samples": len(cases),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "errors": errors,
        "error_rate": errors / len(cases) if cases else 0.0,
        "precision": tp / (tp + fp) if tp + fp else 1.0,
        "recall": tp / (tp + fn) if tp + fn else 1.0,
        "false_positive_rate": fp / (tp + fp) if tp + fp else 0.0,
        "false_negative_rate": fn / (tp + fn) if tp + fn else 0.0,
        "total_duration_ms": total_duration_ms,
        "avg_latency_ms": _average(latencies_ms),
        "median_latency_ms": _percentile(latencies_ms, 50),
        "p95_latency_ms": _percentile(latencies_ms, 95),
        "throughput_qps": (len(cases) / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0,
    }
    for metrics in by_type.values():
        type_tp = metrics["tp"]
        type_fp = metrics["fp"]
        type_fn = metrics["fn"]
        metrics["precision"] = type_tp / (type_tp + type_fp) if type_tp + type_fp else 1.0
        metrics["recall"] = type_tp / (type_tp + type_fn) if type_tp + type_fn else 1.0
        metrics["false_positive_rate"] = type_fp / (type_tp + type_fp) if type_tp + type_fp else 0.0
        metrics["false_negative_rate"] = type_fn / (type_tp + type_fn) if type_tp + type_fn else 0.0
    return {
        "mode": mode,
        "engine": service.engine.name,
        "summary": summary,
        "by_type": by_type,
        "cases": per_case,
    }


def _average(values: List[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentile(values: List[float], percentile: int) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (percentile / 100) * (len(sorted_values) - 1)
    lower = int(rank)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = rank - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def _current_model_error_count(service: MaskingService) -> int:
    engine = service.engine
    secondary = getattr(engine, "secondary", None)
    if secondary is None:
        return 0
    return int(getattr(secondary, "error_count", 0))


def _current_model_error_message(service: MaskingService) -> str:
    engine = service.engine
    message = getattr(engine, "last_secondary_error", "")
    if message:
        return str(message)
    secondary = getattr(engine, "secondary", None)
    if secondary is None:
        return ""
    return str(getattr(secondary, "last_error", ""))


def build_combined_report(cases: List[Dict[str, object]]) -> Dict[str, object]:
    reports = [evaluate_cases(cases, "rule")]
    if os.getenv("MASKING_MODEL_PATH", ""):
        reports.append(evaluate_cases(cases, "local_model"))
    if os.getenv("OPENAI_API_KEY", "") and os.getenv("MASKING_OPENAI_MODEL", ""):
        reports.append(evaluate_cases(cases, "remote_model"))
    return {"reports": reports, "samples": len(cases)}


def print_combined_report(combined_report: Dict[str, object], show_errors: int) -> None:
    print("\n=== MultiPriv Benchmark Comparison ===")
    print(f"Samples               : {combined_report['samples']}")
    for report in combined_report["reports"]:
        summary = report["summary"]
        print(f"\n--- {report['mode'].upper()} ({report['engine']}) ---")
        print(f"TP                    : {summary['tp']}")
        print(f"FP                    : {summary['fp']}")
        print(f"FN                    : {summary['fn']}")
        print(f"Case Errors           : {summary['errors']}")
        print(f"Case Error Rate       : {summary['error_rate']:.4f}")
        print(f"Precision             : {summary['precision']:.4f}")
        print(f"Recall                : {summary['recall']:.4f}")
        print(f"False Positive Rate   : {summary['false_positive_rate']:.4f}")
        print(f"False Negative Rate   : {summary['false_negative_rate']:.4f}")
        print(f"Total Duration (ms)   : {summary['total_duration_ms']:.2f}")
        print(f"Avg Latency (ms)      : {summary['avg_latency_ms']:.2f}")
        print(f"Median Latency (ms)   : {summary['median_latency_ms']:.2f}")
        print(f"P95 Latency (ms)      : {summary['p95_latency_ms']:.2f}")
        print(f"Throughput (req/s)    : {summary['throughput_qps']:.2f}")
        print("Metrics By Type       :")
        for entity_type in ENTITY_TYPES:
            metrics = report["by_type"][entity_type]
            print(
                f"  - {entity_type:<7} tp={metrics['tp']} fp={metrics['fp']} fn={metrics['fn']} "
                f"precision={metrics['precision']:.4f} recall={metrics['recall']:.4f} "
                f"fpr={metrics['false_positive_rate']:.4f} fnr={metrics['false_negative_rate']:.4f}"
            )
        _print_worst_cases(report, show_errors)
    rule_report = combined_report["reports"][0]
    for report in combined_report["reports"][1:]:
        print(f"\n=== Delta ({report['mode'].upper()} - RULE) ===")
        print(f"Precision Delta       : {report['summary']['precision'] - rule_report['summary']['precision']:+.4f}")
        print(f"Recall Delta          : {report['summary']['recall'] - rule_report['summary']['recall']:+.4f}")
        print(f"Error Rate Delta      : {report['summary']['error_rate'] - rule_report['summary']['error_rate']:+.4f}")
        print(f"Avg Latency Delta(ms) : {report['summary']['avg_latency_ms'] - rule_report['summary']['avg_latency_ms']:+.2f}")
        print(f"P95 Latency Delta(ms) : {report['summary']['p95_latency_ms'] - rule_report['summary']['p95_latency_ms']:+.2f}")
        print(f"Throughput Delta      : {report['summary']['throughput_qps'] - rule_report['summary']['throughput_qps']:+.2f}")
        for entity_type in ENTITY_TYPES:
            report_metrics = report["by_type"][entity_type]
            rule_metrics = rule_report["by_type"][entity_type]
            print(
                f"  - {entity_type:<7} precision={report_metrics['precision'] - rule_metrics['precision']:+.4f} "
                f"recall={report_metrics['recall'] - rule_metrics['recall']:+.4f}"
            )


def _print_worst_cases(report: Dict[str, object], show_errors: int) -> None:
    worst_cases = [
        case
        for case in sorted(
            report["cases"],
            key=lambda item: (item["fn"] + item["fp"], item["fn"], item["fp"]),
            reverse=True,
        )[:show_errors]
        if case["fp"] or case["fn"] or case["error"]
    ]
    if not worst_cases:
        return
    print("Worst Cases           :")
    for case in worst_cases:
        print(f"  - id={case['id']} tp={case['tp']} fp={case['fp']} fn={case['fn']}")
        if case["error"]:
            print(f"    error     : {case['error']}")
        print(f"    gold      : {case['gold']}")
        print(f"    predicted : {case['predicted']}")


def write_html_report(combined_report: Dict[str, object], html_out: Path, show_errors: int) -> None:
    html_out.parent.mkdir(parents=True, exist_ok=True)
    sections = []
    for report in combined_report["reports"]:
        summary = report["summary"]
        type_rows = "\n".join(
            (
                f"<tr><td>{html.escape(entity_type)}</td><td>{metrics['tp']}</td><td>{metrics['fp']}</td>"
                f"<td>{metrics['fn']}</td><td>{metrics['precision']:.4f}</td><td>{metrics['recall']:.4f}</td>"
                f"<td>{metrics['false_positive_rate']:.4f}</td><td>{metrics['false_negative_rate']:.4f}</td></tr>"
            )
            for entity_type, metrics in report["by_type"].items()
        )
        worst_cases = [
            case
            for case in sorted(
                report["cases"],
                key=lambda item: (item["fn"] + item["fp"], item["fn"], item["fp"]),
                reverse=True,
            )[:show_errors]
            if case["fp"] or case["fn"] or case["error"]
        ]
        case_blocks = []
        for case in worst_cases:
            error_block = (
                f"<p class='error'><strong>Error:</strong> {html.escape(case['error'])}</p>" if case["error"] else ""
            )
            case_blocks.append(
                "<section class='case'>"
                f"<h3>id={html.escape(str(case['id']))} tp={case['tp']} fp={case['fp']} fn={case['fn']}</h3>"
                f"{error_block}"
                f"<p><strong>Text:</strong> {html.escape(case['text'])}</p>"
                f"<p><strong>Gold:</strong> <code>{html.escape(str(case['gold']))}</code></p>"
                f"<p><strong>Predicted:</strong> <code>{html.escape(str(case['predicted']))}</code></p>"
                "</section>"
            )
        sections.append(
            f"""
            <section class="report-block">
              <h2>{html.escape(report['mode'].upper())} ({html.escape(report['engine'])})</h2>
              <div class="grid">
                <div class="card"><div class="label">TP</div><div class="value">{summary['tp']}</div></div>
                <div class="card"><div class="label">FP</div><div class="value">{summary['fp']}</div></div>
                <div class="card"><div class="label">FN</div><div class="value">{summary['fn']}</div></div>
                <div class="card"><div class="label">Case Errors</div><div class="value">{summary['errors']}</div></div>
                <div class="card"><div class="label">Precision</div><div class="value">{summary['precision']:.4f}</div></div>
                <div class="card"><div class="label">Recall</div><div class="value">{summary['recall']:.4f}</div></div>
                <div class="card"><div class="label">Error Rate</div><div class="value">{summary['error_rate']:.4f}</div></div>
                <div class="card"><div class="label">Total Duration (ms)</div><div class="value">{summary['total_duration_ms']:.2f}</div></div>
                <div class="card"><div class="label">Avg Latency (ms)</div><div class="value">{summary['avg_latency_ms']:.2f}</div></div>
                <div class="card"><div class="label">Median Latency (ms)</div><div class="value">{summary['median_latency_ms']:.2f}</div></div>
                <div class="card"><div class="label">P95 Latency (ms)</div><div class="value">{summary['p95_latency_ms']:.2f}</div></div>
                <div class="card"><div class="label">Throughput (req/s)</div><div class="value">{summary['throughput_qps']:.2f}</div></div>
              </div>
              <table>
                <thead>
                  <tr><th>Type</th><th>TP</th><th>FP</th><th>FN</th><th>Precision</th><th>Recall</th><th>FPR</th><th>FNR</th></tr>
                </thead>
                <tbody>{type_rows}</tbody>
              </table>
              <h3>Worst Cases</h3>
              {''.join(case_blocks) or '<p>No mismatched cases.</p>'}
            </section>
            """
        )
    delta_sections = []
    rule_report = combined_report["reports"][0]
    for report in combined_report["reports"][1:]:
        delta_rows = "\n".join(
            (
                f"<tr><td>{html.escape(entity_type)}</td>"
                f"<td>{report['by_type'][entity_type]['precision'] - rule_report['by_type'][entity_type]['precision']:+.4f}</td>"
                f"<td>{report['by_type'][entity_type]['recall'] - rule_report['by_type'][entity_type]['recall']:+.4f}</td></tr>"
            )
            for entity_type in ENTITY_TYPES
        )
        delta_sections.append(
            f"""
            <section class="report-block">
              <h2>Delta ({html.escape(report['mode'].upper())} - RULE)</h2>
              <div class="grid">
                <div class="card"><div class="label">Precision Delta</div><div class="value">{report['summary']['precision'] - rule_report['summary']['precision']:+.4f}</div></div>
                <div class="card"><div class="label">Recall Delta</div><div class="value">{report['summary']['recall'] - rule_report['summary']['recall']:+.4f}</div></div>
                <div class="card"><div class="label">Error Rate Delta</div><div class="value">{report['summary']['error_rate'] - rule_report['summary']['error_rate']:+.4f}</div></div>
                <div class="card"><div class="label">Avg Latency Delta (ms)</div><div class="value">{report['summary']['avg_latency_ms'] - rule_report['summary']['avg_latency_ms']:+.2f}</div></div>
                <div class="card"><div class="label">P95 Latency Delta (ms)</div><div class="value">{report['summary']['p95_latency_ms'] - rule_report['summary']['p95_latency_ms']:+.2f}</div></div>
                <div class="card"><div class="label">Throughput Delta</div><div class="value">{report['summary']['throughput_qps'] - rule_report['summary']['throughput_qps']:+.2f}</div></div>
              </div>
              <table>
                <thead><tr><th>Type</th><th>Precision Delta</th><th>Recall Delta</th></tr></thead>
                <tbody>{delta_rows}</tbody>
              </table>
            </section>
            """
        )
    document = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>PrivateMask Benchmark Comparison</title>
  <style>
    :root {{
      --bg: #f5efe6;
      --card: #fffaf2;
      --ink: #1f2933;
      --accent: #b45309;
      --muted: #6b7280;
      --line: #e5dccf;
    }}
    body {{
      margin: 0;
      font-family: "SF Pro Display", "PingFang SC", "Noto Sans SC", sans-serif;
      background: linear-gradient(180deg, #fbf6ed 0%, var(--bg) 100%);
      color: var(--ink);
    }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 32px 20px 64px; }}
    h1, h2, h3 {{ margin: 0 0 12px; }}
    .meta {{ color: var(--muted); margin-bottom: 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 20px 0; }}
    .card, .case, table, .report-block {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 16px;
      box-shadow: 0 10px 30px rgba(31, 41, 51, 0.06);
    }}
    .report-block {{ padding: 18px; margin: 20px 0; }}
    .card {{ padding: 16px; }}
    .label {{ color: var(--muted); font-size: 13px; }}
    .value {{ font-size: 28px; font-weight: 700; color: var(--accent); margin-top: 8px; }}
    table {{ width: 100%; border-collapse: collapse; overflow: hidden; margin: 16px 0 24px; }}
    th, td {{ padding: 12px 14px; border-bottom: 1px solid var(--line); text-align: left; font-size: 14px; }}
    th {{ background: #f8ead2; }}
    .case {{ padding: 18px; margin-bottom: 16px; }}
    .error {{ color: #9a3412; }}
    code {{ white-space: pre-wrap; word-break: break-word; }}
  </style>
</head>
<body>
  <main>
    <h1>PrivateMask Benchmark Comparison</h1>
    <p class="meta">Samples: {combined_report['samples']} | Reports: {", ".join(report['mode'] for report in combined_report['reports'])}</p>
    {''.join(sections)}
    {''.join(delta_sections)}
  </main>
</body>
</html>
"""
    html_out.write_text(document, encoding="utf-8")
    print(f"\n[html] Report written to {html_out}")


def main() -> None:
    args = parse_args()
    dataset_path = ensure_dataset(Path(args.dataset_path), args.refresh)
    cases = load_cases(dataset_path, args.limit)
    if not cases:
        raise SystemExit("No usable benchmark samples were found in the dataset.")
    combined_report = build_combined_report(cases)
    print_combined_report(combined_report, args.show_errors)
    if args.html_out:
        write_html_report(combined_report, Path(args.html_out), args.show_errors)


if __name__ == "__main__":
    main()
