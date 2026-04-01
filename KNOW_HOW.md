# PrivateMask Know-How

## 目标

这个项目的目标，是在本地可部署的前提下，做一套面向客服对话场景的敏感数据检测与脱敏服务，并且能够持续评估：

- 检出率
- 误报率
- 漏报率
- 稳定性
- 性能

最终我们采用的是一条分层演进路线：

1. 先做规则基线，保证服务可用
2. 再接本地小模型，补规则盲区
3. 再接远程模型，做效果上限对照
4. 用统一 benchmark 持续比较 `rule / local_model / remote_model`

---

## 第一阶段：先把规则版服务做起来

一开始的重点不是“模型多强”，而是先把端到端链路跑通。

核心设计：

- `app/detectors.py`
  负责识别实体
- `app/anonymizer.py`
  负责按实体类型做替换
- `app/service.py`
  负责把识别结果转成脱敏结果
- `app/server.py`
  提供 `/health` 和 `/v1/mask`

初始规则能力以高确定性字段为主：

- `phone`
- `name`
- `address`

后续又补充了：

- `email`
- `id_card`

这一步的原则很明确：

- 先用规则把高精度字段打牢
- 先让 API、测试、替换逻辑都稳定
- 不要一开始就把可靠性寄托在模型上

---

## 第二阶段：把测试做出来，不只看“能不能跑”

如果只有手工试几个样本，很难知道系统到底有没有进步。

所以我们补了两类测试：

### 1. 业务单测

位置：

- `tests/test_service.py`

覆盖内容：

- 手机号、姓名、地址基础脱敏
- 客服对话场景
- 无敏感信息时不误报
- `email / id_card` 的检测与脱敏
- 模型增强链路的解析与回退

这部分的作用是：

- 防回归
- 固定规则引擎边界
- 固定模型接入协议

### 2. 指标评测

位置：

- `tests/test_evaluation.py`
- `tests/fixtures/customer_service_eval_dataset.json`

评测维度：

- `precision`
- `recall`
- `false_positive_rate`
- `false_negative_rate`

评测方式：

- 采用“实体类型 + 精确 span”匹配

这一步很重要，因为它让我们从“感觉模型好像更强”变成“可以量化比较”。

---

## 第三阶段：引入本地模型增强，而不是替换规则

本地模型不是拿来直接替代规则的，而是用来补规则的盲区。

最后采用的是混合架构：

- `RuleEngine` 做主识别
- 本地模型做补充识别
- 两边结果合并

对应实现：

- `app/engines.py`

关键思想：

- `phone / email / id_card` 更适合规则兜底
- `name / address` 更适合模型补充
- 模型失败时不能把整次请求打挂，必须优雅降级

所以最终不是“纯模型引擎”，而是：

- `HybridDetectionEngine`

这让系统在真实环境里稳定得多。

---

## 第四阶段：把 llama.cpp 真正接通

本地模型链路不是一开始就稳定的，真正联调时踩了不少坑。

最终稳定方案是：

- 用 `llama.cpp`
- 优先用 `llama-completion`
- GGUF 本地模型通过环境变量配置

关键配置：

- `MASKING_ENABLE_MODEL=true`
- `MASKING_MODEL_BACKEND=llama.cpp`
- `MASKING_MODEL_PATH=...`
- `LLAMA_CPP_BINARY=...`

### 过程中踩过的典型问题

#### 1. 交互式输出污染 JSON

`llama-cli` 会混入：

- banner
- prompt
- timing
- `Exiting...`

导致模型虽然“看起来输出了 JSON”，程序却解析失败。

解决方式：

- 尽量切到 `llama-completion`
- 增加输出清洗
- 从 `stdout + stderr` 一起提取
- 从整段输出里扫描 JSON 候选片段

#### 2. 小模型 `start/end` 很不稳定

典型现象：

- `start` 和 `end` 填成手机号数字
- `type` 填错
- 重复实体

解决方式：

- 如果 `value` 能在原文中找到，就按 `value` 回填位置
- 无效类型直接丢弃
- 做去重和合并

#### 3. 模型偶发异常不能让服务崩掉

解决方式：

- 记录 `error_count`
- 记录 `last_error`
- 模型子链路失败时只丢模型结果，不影响规则结果

这一轮优化后，本地模型 benchmark 的 `Case Error Rate` 被压到了可接受水平，至少不会整批评测中断。

---

## 第五阶段：把 benchmark 做成统一入口

只有零散测试还不够，我们又把公开 benchmark 接进来了。

位置：

- `scripts/benchmark_multipriv.py`
- `benchmarks/__main__.py`
- `Makefile`

公开数据集来源：

- `CyberChangAn/MultiPriv`

当前接入映射：

- `name`
- `phoneNumbers`
- `location`

也就是说，公开 benchmark 目前主要评估：

- `name`
- `phone`
- `address`

而项目自带测试继续覆盖：

- `email`
- `id_card`

### benchmark 演进过程

一开始 benchmark 只有规则版。

后来逐步演进成：

- `rule`
- `local_model`
- `remote_model`

自动对比，并统一输出：

- 命令行报告
- HTML 报告

保留的两个入口：

- `make benchmark-small`
- `make benchmark`

去掉了中间那些冗余模式，避免使用时混乱。

---

## 第六阶段：把报告从“效果”扩到“效果 + 稳定性 + 性能”

只看 `precision / recall` 不够，因为模型链路还会有：

- 单条样本报错
- 延迟太高
- 吞吐太低

所以 benchmark 报告后来又补了：

- `Case Errors`
- `Case Error Rate`
- `Total Duration`
- `Avg Latency`
- `Median Latency`
- `P95 Latency`
- `Throughput`

这样在比较 `rule / local_model / remote_model` 时，就不只是看谁“更准”，还可以看：

- 谁更稳
- 谁更慢
- 谁更适合在线服务

---

## 第七阶段：接入 OpenAI 远程模型做效果上限对照

为了验证远程模型的脱敏能力，我们又接了一个 `openai` backend。

相关实现：

- `app/config.py`
- `app/engines.py`

新增配置：

- `OPENAI_API_KEY`
- `OPENAI_BASE_URL`
- `MASKING_OPENAI_MODEL`
- `MASKING_OPENAI_TIMEOUT_SECONDS`

并支持从项目根目录自动读取：

- `.env`
- `.env.local-model`

这样 benchmark 可以自动做三方对比：

- 规则版
- 本地模型版
- 远程模型版

### 这一步得到的经验

1. 远程模型名必须准确

例如把不可用或不兼容的模型名填进 `.env`，会直接出现大量 400。

2. 远程链路也不能假设“一定稳定”

所以 benchmark 中把远程模型错误也纳入了：

- `Case Errors`
- `Case Error Rate`

3. 远程模型更适合做效果上限比较

不是直接替换所有链路，而是帮助判断：

- 规则版还差多远
- 本地模型是否值得继续优化
- 哪些字段最值得做蒸馏或微调

---

## 第八阶段：能力边界逐步变清晰

在持续测试和 benchmark 过程中，我们逐渐看清了这套系统的真实分工：

### 规则强项

- `phone`
- `email`
- `id_card`

优点：

- 快
- 稳
- 高精度

### 模型更有价值的地方

- `name`
- `address`
- 长文本上下文中的弱提示实体

### 当前难点

- `name` 容易误报
- `address` 容易 span 偏大
- 小模型结构化输出不稳定
- 不同远程模型和 API 参数的兼容性差异明显

这也是为什么最终我们没有走“纯模型替代规则”，而是坚持：

- 规则优先
- 模型补强
- 统一评测

---

## 第九阶段：关于模型优化方向的判断

在对本地模型效果做过几轮联调后，得出的经验是：

### 1. 小模型是值得用的，但更适合混合架构

像 `0.5B` 或 `0.8B` 这种模型：

- 有能力补一部分规则盲区
- 但很难单独承担全量脱敏任务

### 2. 如果想在相同体积下提升效果，蒸馏比单纯换 prompt 更有上限

尤其在：

- `name`
- `address`
- 结构化输出稳定性

这些方面更明显。

### 3. QLoRA 和 Distill 的选择

经验判断：

- 想快速适配任务：`QLoRA`
- 想在同体积下尽量逼近大模型能力：`Distill`

对这个项目，更推荐：

- `Distill -> 再用 QLoRA 对齐输出格式`

---

## 第十阶段：prompt 工程的实际作用

我们也明确了一点：prompt 工程有价值，但不是万能药。

它最适合提升的是：

- JSON 输出稳定性
- `name / address` 的边界定义
- 减少部分误报
- 提升值抽取的稳定性

比较有效的方向包括：

- 明确抽取规则
- 增加正反例
- 强调“宁可少报，不要猜”
- 优先让模型输出 `value`，再由程序回填 `start/end`

对这个项目来说，prompt 更适合做“稳定性调优”，不是替代数据和训练。

---

## 最终形成的方法论

到目前为止，这套项目沉淀出来的比较稳的做法是：

1. 用规则实现稳定基线
2. 用单测和评测集固定能力边界
3. 用本地模型补规则盲区
4. 用远程模型做效果上限对照
5. 用 benchmark 统一比较效果、稳定性、性能
6. 根据 benchmark 结果再决定：
   - 是继续优化 prompt
   - 还是换模型
   - 还是做蒸馏/微调

这条路线的优点是：

- 不容易被“模型幻觉”误导
- 每次优化都有可量化反馈
- 即使模型链路出问题，规则基线仍可工作

---

## 当前项目的实操建议

如果后续继续迭代，建议优先级如下：

1. 扩充带 `email / id_card` 的 benchmark 数据
2. 继续压 `name` 的误报率
3. 优化 `address` 的 span 边界
4. 将远程 OpenAI 链路切到更稳定的接口和模型组合
5. 评估 `Qwen3.5-0.8B` 或更高规格本地模型
6. 如果要追求同体积更高效果，再进入蒸馏/微调阶段

---

## 常用命令

运行测试：

```bash
make test
```

跑小样本 benchmark：

```bash
make benchmark-small
```

跑全量 benchmark：

```bash
make benchmark
```

跑本地 `llama.cpp` 集成测试：

```bash
python3 -m unittest tests.test_llama_integration
```

HTML 报告输出位置：

```bash
benchmarks/reports/multipriv_report.html
```
