# PrivateMask

PrivateMask 是一套面向本地部署的文本脱敏服务，目标是在 MacBook Air M3 16G 这类无独显环境中运行，并兼容后续容器化部署。

## 架构规划

### 1. 分层设计

- API 层：提供 `/health` 和 `/v1/mask` HTTP 接口。
- 编排层：统一处理请求校验、实体识别、脱敏替换、响应组装。
- 检测层：
  - 默认 `RuleEngine` 使用纯本地规则与启发式算法识别手机号、中文姓名、中文地址、邮箱、身份证号。
  - 可选 `ModelEngine` 作为增强层，与规则引擎做结果合并，适合接入完全私有化的小模型，例如 `llama.cpp + Qwen2.5-1.5B-Instruct GGUF`。
- 脱敏层：按实体类型执行不同的 masking 策略。
- 部署层：
  - 本地直跑模式：不依赖 Docker，适合先验证效果。
  - 容器模式：用 `Dockerfile` 或 `Containerfile` 打包，在 Docker/Podman 中运行。

### 2. 推荐的私有化模型路线

在你的硬件条件下，更建议采用“规则优先 + 小模型增强”的混合架构：

- 规则负责高精度手机号、邮箱、身份证号识别，成本最低。
- 小模型负责补充姓名、复杂地址、上下文歧义判断。
- 推荐优先级：
  1. `Qwen3.5-0.8B-Instruct` 的 `GGUF Q4_K_M` 量化版
  2. `Qwen2.5-0.5B-Instruct` 的 `GGUF Q4_K_M` 量化版
  3. 更高效果优先时再考虑 `Qwen3.5-4B` 或更大模型

### 3. 为什么先做成可插拔

当前服务采用可插拔引擎设计，便于在同一套 API 下切换：

- 纯规则基线
- `llama.cpp + GGUF` 本地模型增强
- OpenAI 远程模型增强

## 已实现内容

- 纯标准库 HTTP 服务
- 支持手机号、姓名、地址、邮箱、身份证号识别与脱敏
- 统一 JSON API
- `Dockerfile` 和 `Containerfile`
- 基础单元测试
- 客服对话评测数据集与指标测试
- 已接入 `llama.cpp` CLI 适配器
- 已接入 OpenAI 远程模型适配器
- 支持规则引擎与模型结果的混合增强

## 本地运行

```bash
cd "/Users/fanjiang/Documents/privatemask"
python3 -m app.server
```

示例请求：

```bash
curl -X POST http://127.0.0.1:8080/v1/mask \
  -H "Content-Type: application/json" \
  -d '{"text":"姓名张三，手机号13800138000，地址上海市浦东新区世纪大道100号。"}'
```

## 容器运行

如果你的 Podman 已安装并在 PATH 中，可优先使用 ARM64 镜像构建，避免 Apple Silicon 上的架构错配。

```bash
podman build --platform linux/arm64 -t privatemask:latest -f Containerfile .
podman run --rm -p 8080:8080 privatemask:latest
```

如果使用 Docker：

```bash
docker build --platform linux/arm64 -t privatemask:latest .
docker run --rm -p 8080:8080 privatemask:latest
```

## Apple Silicon / Podman 注意事项

- 你的宿主机是 `arm64`，容器建议也使用 `linux/arm64`。
- Podman on macOS 实际运行在 Linux VM 中，模型文件最好通过 volume 挂载，不要打进镜像。
- 如果后续接入 `llama.cpp`，建议：
  - 宿主机本地直接跑模型推理
  - 容器只承载 API 服务
  - 通过本地 socket 或 HTTP 调模型进程

这是因为 macOS 上 Apple 芯片推理通常比容器内 Linux 虚拟机更稳。

## 接入本地小模型

当前代码已经支持模型增强模式：

```bash
MASKING_ENABLE_MODEL=true
MASKING_MODEL_BACKEND=llama.cpp
MASKING_MODEL_PATH=/models/qwen2.5-1.5b-instruct-q4_k_m.gguf
LLAMA_CPP_BINARY=llama-cli
```

如果你要接 OpenAI 远程模型，也可以把配置写进项目根目录的 `.env`：

```bash
OPENAI_API_KEY=sk-your-api-key
OPENAI_BASE_URL=https://api.openai.com/v1
MASKING_OPENAI_MODEL=gpt-4.1-mini
MASKING_OPENAI_TIMEOUT_SECONDS=30
```

然后启动服务：

```bash
python3 -m app.server
```

说明：

- 你需要自己在本机准备好 `llama.cpp` 可执行文件和 `GGUF` 模型文件。
- 打开 `MASKING_ENABLE_MODEL=true` 后，服务会使用“规则优先 + 模型补充”的混合检测策略。
- 当 `MASKING_MODEL_BACKEND=openai` 时，服务会调用远程 OpenAI 模型完成同样的补充识别。
- 服务启动时会自动读取项目根目录下的 `.env` 和 `.env.local-model`。
- `llama.cpp` 的输出支持直接返回 JSON，也支持返回带 ```json fenced code block 的 JSON。
- OpenAI 远程模型建议优先使用公开可用的模型名，例如 `gpt-4.1-mini` 或 `gpt-5-mini`。如果模型名或接口参数不兼容，benchmark 报告里会体现在 `Case Errors` 中。
- 如果你只是想先验证集成链路，不想立刻接真实模型，可以临时使用 `MASKING_MODEL_BACKEND=mock`，它会保留混合链路但不额外补充实体。

## API

### `GET /health`

返回服务状态和当前引擎。

### `POST /v1/mask`

请求：

```json
{
  "text": "姓名张三，手机号13800138000，地址上海市浦东新区世纪大道100号。"
}
```

## 测试与评测

运行全部测试：

```bash
python3 -m unittest tests.test_service tests.test_evaluation
```

也可以直接用：

```bash
make test
```

客服对话评测集位于：

```bash
tests/fixtures/customer_service_eval_dataset.json
```

当前评测按“实体类型 + 起止位置精确匹配”统计实体级指标：

- `precision`：命中的预测实体占全部预测实体的比例
- `recall`：命中的标注实体占全部标注实体的比例，可视作检出率
- `false_positive_rate`：误报实体占全部预测实体的比例
- `false_negative_rate`：漏报实体占全部标注实体的比例

这套评测样本覆盖了客服对话里的常见场景，例如：

- 标准手机号、带连字符手机号、带空格手机号
- 姓名确认、收件人确认
- 地址确认与收货地址话术
- 不含敏感信息的纯客服话术

说明：

- 项目自带的客服对话测试集已经覆盖 `email` 和 `id_card`。
- 当前公开 `MultiPriv` benchmark 接入层只映射了 `name / phone / address` 三类字段，所以命令行和 HTML 对比报告中的分字段指标目前也只展示这三类。

在线下载公开评测集并输出命令行报告：

```bash
python3 scripts/benchmark_multipriv.py --limit 200
```

也可以直接用：

```bash
make benchmark
```

这个命令会自动生成一份对比报告：

- 始终包含规则版基线
- 当检测到 `MASKING_MODEL_PATH` 时，会自动追加本地模型版
- 当检测到 `OPENAI_API_KEY` 和 `MASKING_OPENAI_MODEL` 时，会自动追加远程模型版
- 同时输出命令行报告和 HTML 报告

快速跑一小批样本：

```bash
make benchmark-small
```

或者使用 Python 模块入口：

```bash
python3 -m benchmarks --limit 200
```

该脚本会自动从 Hugging Face 上下载 `CyberChangAn/MultiPriv` 的中文样本文件，并基于：

- `naturalParagraph` 作为待脱敏文本
- `name` 映射为姓名 gold label
- `phoneNumbers` 映射为手机号 gold label
- `location` 映射为地址 gold label

输出实体级 benchmark 报告，包括：

- `TP / FP / FN`
- `precision / recall`
- `false_positive_rate / false_negative_rate`
- `Case Errors / Case Error Rate`
- `Total Duration / Avg Latency / Median Latency / P95 Latency / Throughput`
- 按 `name / phone / address` 拆分的分字段指标
- 每个非规则引擎相对于规则版的指标差值
- 若干条误报/漏报最明显的样本

默认还会生成一份 HTML 报告：

```bash
benchmarks/reports/multipriv_report.html
```

响应：

```json
{
  "engine": "rule",
  "masked_text": "姓名张*，手机号138****8000，地址上海市浦东新****。",
  "entities": [
    {
      "type": "name",
      "start": 2,
      "end": 4,
      "value": "张三",
      "detector": "heuristic-name",
      "confidence": 0.93,
      "replacement": "张*"
    }
  ]
}
```

## 当前建议

- `rule` 适合作为稳定基线，尤其是 `phone / email / id_card`
- `llama.cpp` 本地模型更适合补 `name / address`
- OpenAI 远程模型更适合做效果上限对照，但要关注模型名和接口兼容性
- 做三方对比时，直接配置好 `.env` 后运行 `make benchmark-small` 或 `make benchmark`
- 规则版适合作为稳定基线，尤其是 `phone / email / id_card`
- 本地小模型更适合补 `name / address`
- 如果要比较 `rule / 本地模型 / 远程模型`，直接用 `make benchmark-small` 或 `make benchmark`
