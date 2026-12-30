# 当前目标与工具

依当前任务分工。交接设计时请各人独立推演一笔，验实现时再给实际结果。

| 接手人 | 用什么判断，交出什么 |
|---|---|
| 业务、运营 | 比一笔损失和一笔成功。新增步骤能改善哪个结果？ |
| 产品 | 从[诉求](discover.md)分出事实和提议。删哪个限定词会判错？让有权人判分歧，答复、出处和例外就地写回[功能说明](specify.md) |
| UI、交互 | 沿[原型](prototype.md)走到下一人能接上，核对项目控件、选择前后、出错和返回 |
| 研发 | 编码前从本节判准入、状态、保存与副作用。实现后从原单核对写入与读取 |
| 测试 | 从原件独立造正反输入、定预期。按委托[走查或实测](change-acceptance.md#test)，带上[旧例](change-acceptance.md#continuity)或[原计划](../examples/configuration-to-consumption.md#blind) |
| 业务验收、交付 | 授权方凭原单验结果。交付人分清需求确认、联调与上线，按范围和余留风险建议是否启用 |
| 上线后回访 | 按原群体、定义和时间重算损失，建议继续、调整、停止或补证 |

### 分开接手同一份需求

仓库要发货量和欠货量。[两方](../examples/configuration-to-consumption.md#independent)都报发出 8 件，答全了吗？订单从 8 件改为 10 件，发货不变，欠货从 0 变 2。若只收到重复回执，两项都不变。

## 工具只在有用时运行

`artifact_mode=direct|card|prd` 选择阅读规模，`risk_facets` 触发检查；短规则也可高风险。显式治理独立保留。

仅有 title 也能分诊，不补造负责人、迭代或价值。`triage` accept只建议整理规格，不证明已澄清，不改变状态或优先级。

```bash
python scripts/ai_delivery_spec_cli.py triage --input intake.yaml --format json
python scripts/ai_delivery_spec_cli.py gate --profile prd --prd requirement.md --stage specify
python scripts/ai_delivery_spec_cli.py gate --profile prototype --prototype app.html
python scripts/ai_delivery_spec_cli.py impact --truth product-truth.yaml --change change.yaml
```

交给开发按[交接边界](context.md#给研发测试与-coding-agent-的交接)定位原文；确需机器清单才用 handoff/Truth，ready 检查本范围实施阻塞项。`full` 只组合已有输入，不是每次任务终点；已有对应文件时可复制：

```bash
python scripts/ai_delivery_spec_cli.py gate --profile full --requirement requirement.yaml --prd requirement.md --prototype app.html --manifest handoff.yaml --stage specify
```

PRD gate 只读 UTF-8 Markdown。Word/PDF 按需另存文本，图表及排版看原件。

多个原型共用验收编号时，联合轨迹人工核对，单入口分别传记录。

参数查 `gate --help`，词表与统计字段见[命令边界](troubleshooting.md#命令边界)。

PRD 标题自由，`ADS:scope/behavior/acceptance` 仅辅助定位；无法定位返回待评阅，不判缺失。不强制篇幅、附录、API路径或元数据；使用 frontmatter 时须为 YAML 对象。见[模板](templates/unified-requirement-prd-template.md)及[声明校验](../scripts/requirement_contract.py)。

用已有 Markdown 查问题或方案。

```bash
python scripts/ai_delivery_spec_cli.py gate --profile frame --artifact problem.md
python scripts/ai_delivery_spec_cli.py gate --profile explore --artifact options.md
```

可沿用[简报](templates/problem-brief-template.md)和[草图](templates/solution-sketch-template.md)的定位注释。空标题不算分析，PASS 不证明方案价值。

triage 不能解析所有排除条件。候选已明确属于另一需求时保留归属，继续当前目标。

缺少反例时可定位[需求模式](patterns/common-requirement-patterns.yaml)的对应条目，实时协作才读[实时合同](patterns/realtime-contract.md)。模式不替项目决定。旧工具见 `--help`，子合同版本独立。

## 契约样例校验

已有机器契约联调才用 `check-examples`，不加入默认 PRD gate。命令、输入样例、退出码及证据边界见[按需说明](troubleshooting.md#契约样例校验)。

## 领域检索

缺行业知识才按短语检索。零命中可缩词或选领域。

`common_patterns` 单列身份/会话等共性决策提示，不计入行业来源命中；不自动成为政策，已有答案直接继承。

```bash
python scripts/ai_delivery_spec_cli.py query-domain --search "安全考核" --format yaml
python scripts/ai_delivery_spec_cli.py query-domain --domain medical-hospital-it --section "Policy / Privacy Constraints" --source-detail full --language en-US --format yaml
```

按来源 ID 查原文、替代关系、辖区和对象，版本不明留空。区分义务、项目授权和建议，权限限定到对象和动作。

<a id="source-anchors"></a>

## 原件定位和改版复核

改版时由助手在技能根目录运行，摘录留本地。

```powershell
python scripts/source_anchors.py "团队 资料/会签稿.docx" --query "结算日" > "首次定位.json"
python scripts/source_anchors.py "团队 资料/会签稿.docx" --check "首次定位.json"
```

用 UTF-8 终端和新文件名。P 为顶层正文段序号，T/R/C 为表、物理行、物理格序号，从 1 起含空项；合并格与视觉列可能不同。嵌套表归入所在格。解析标准 WordprocessingML 正文，不覆盖页眉、文本框、图像、批注和排版。UTF-8 文本按行 L 定位，格式见脚本。--all 列出支持范围内的非空文本。

退出码 1 表示未找到片段或文件有变动，2 表示读取失败。review 列出位置文本变化，same_text_at 仅是候选位置。即使原句未动，也要核对相邻条件和决定权。0 只说明找到片段或所核文件和摘录一致。无命中时检查原件和识别范围。
