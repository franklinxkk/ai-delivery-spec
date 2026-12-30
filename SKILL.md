---
name: ai-delivery-spec
license: MIT
description: Discover and design product requirements, review PRDs or prototypes, hand off implementation and verify acceptance across changes. 用于判断需求值不值得做、现有配置能否满足、澄清业务分歧、设计产品交互与核对设计规范、精简需求、跨人接手、改版与验收回归。纯翻译、排版和照既定步骤执行无需调用。
---

# AI Delivery Spec 5.6.0

已定小改就地改。**同一笔业务，按交付物分别核对。**

- **[需求书](references/specify.md)** 按页面和业务对象写。同一动作的范围、条件、结果、例外和恢复放在一起。接手人从按钮名找到一处就能判一笔。
- **[高保真原型](references/prototype.md)** 从可见入口沿约定路径逐步实点，换角色还能接着办同一单。关键分支能看、能操作、能返回。可用样例演示差异，沿用项目设计体系，无须复刻全部权限、状态组合和后台服务。
- **[实现验收](references/change-acceptance.md#test)** 用指定环境的实际读写和下游结果判断。明确要求的联调、并发等按约验证，演示不能替代。

一起交付时，像接手人一样只打开成品。按页面名找规则，在原文旁看清关键实图，再从原型点到结果。缺哪一处就补哪一处。分别下结论。“全链路”以本次委托为准。

**发现。** 谁损失了什么？先查现有入口、开关和选项，分清缺配置、缺说明和缺能力。只问仍会改变结果的取舍。可以不开发。

**决定。** 遮住提问，单凭有效原件和答复能推出什么？就近保留依据、适用范围、例外和被替代的部分。“希望能查”没有说明谁被授权。样例、旧用例或提议不能补足决定。演示参数留在示例。未决就地写明。

**接手与变更。** 先按原件独立推演，再看共识稿。让其他条件成立，只换一个会改变结果的事实。报表按原单逐项算到展示前，分项无依据不分摊。改版沿用旧输入，分清历史、界点和之后；旧错法仍能识别吗？若被别的条件挡住，换笔能到达原判断的。另找一处大家都忽略的例外。

中文 PRD 沿用母版，参照[成稿](references/specify.md#中文成稿)和[人员选择器](examples/reader-module.md)。按[面板](references/specify.md#组件与配置项)写差异，共用项写一次。新建整本且无母版才用[完整模板](references/templates/unified-requirement-prd-template.md)。

[独立试算与对账](examples/configuration-to-consumption.md#native) · [报告核查](examples/configuration-to-consumption.md#report) · [重放已知错法](examples/configuration-to-consumption.md#replay)。脚本只核读数。

按需查阅 [发现](references/discover.md) · [领域](references/domains/domain-guide.md) · [接手](references/stages.md) · [团队](references/team-customization.md) · [续做](references/context.md) · [正式追踪](references/lifecycle.md)。
