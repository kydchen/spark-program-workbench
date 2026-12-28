# 独立资金台账与凭证核对

本地开发稿，基线 main ef44696、离线 QA、独立采集和决议治理。保留 v2.45.0 与 API v1 r2。正式账目仍按现行程序维护。新模块供离线复核，未替换现有资金页、MCP、扩展、历史金额或普通任务。

## 业务规则

| 项目 | 口径 |
|---|---|
| 项目和轮次 | 按 Talk 主题和已有资助轮归并规则定位。标题、金额、短地址、缺编号页面或同号哈希都不能单独决定归属。不同轮次不可直接抵扣。 |
| 批准和未匹配金额 | 以有编号、非自动的整份纪要及其摘要为依据，核对周、轮次、批准动作、预算、立项总额及重新计算出的 CKB 金额。仅对符合这些字段要求的拨款决定开放匹配。旧版缺字段、同轮重复批准、凭证争议和来源过期须人工确认。未匹配额只说明这次尚缺多少凭证，不能生成付款指令。 |
| 主钱包转项目多签 | funding 单列。不能当作申请人已收款。 |
| 项目多签到申请人 | payout 按网络、交易、输出序号去重，要求申请人原楼、原文摘要、唯一收款地址、独立确认的钱包映射、正式批准和已核对的前序输出。一次交易允许多个不同输出，各自匹配。 |
| 多签退主钱包 | refund 须有符合当前登记条件的终止决定和足够的已登记入金。单纯退款要求、个人垫资、代付、多签之间调拨、跨资产与地址分期变更只能保留线索。 |
| 其他资金 | 手续费、找零按整笔交易展示一次。未认领的其他输出不计入实付。币种分开。可按已登记脚本和精度离线检查标准 16 字节代币数量。只有主网 CKB 可登记匹配，USDI、以太坊 USDT 等保留原始资产类别。 |

## 本地演练

只读冻结输入。用没有生产凭据的隔离进程执行。脚本禁止套接字及子进程，拷贝数据库和 4 个业务 JSON 到临时目录，关闭 Notion 和 MCP。不要传线上挂载目录。业务备份经过脱敏仍有内部信息，不能用于公开样例。

    python -I -B tools/rehearse_funds.py /private/frozen/state /private/inputs
    python -I -B tools/check_upgrade.py /private/frozen/state --baseline /offline/v2.45.0 --decision-baseline
    python -B tools/check_regression.py --detached
    python -B tools/check_regression.py

第一条默认只输出数量、差异和校验结果。可加 --review-copy /private/new-review 写入一个全新、空缺的私有路径，不能在源码或输入目录中。该副本使用业务备份恢复流程，不恢复登录或令牌。原始备份和导入源始终分开保留。重做时从同一冻结输入另建副本。切勿用它替换运行中的卷。

输入均为 UTF-8 JSON 数组。Notion 适配只接收本地归一化结果。独立运行仅需已复核的 local-wallets.json 和本地业务数据。测试样例见 tests/test_ledger_import.py、tests/test_ledger_proof.py、tests/test_fund_ledger.py。

| 文件 | 字段与约束 |
|---|---|
| tables.json | source_id、kind、parent_id、count。保留空表，六类为 fund_allocations、transactions、ongoing_projects、completed_projects、fund_usage、adjustments。每个项目两张明细表。 |
| rows.json | source_id、row_id、kind、parent_id、fields，可选 raw 用于摘要。项目字段含 topic_id、proposal_url、wallet 等，交易编号取 title 中的完整哈希，amount 必须保留单位。逐表检查行数、父级和重复编号。两份表格文件配套提供。 |
| link-candidates.json | 可选。page_id、hash、url，校验链接内哈希。仅作为线索。 |
| local-wallets.json | topic_id、wallet、source、source_digest、reviewer。独立复核后提供来源标识和对应的 64 位小写十六进制摘要。程序检查格式、同轮、同钱包和可用页面的冲突，来源真实性依赖复核人。缺少该文件可做历史盘点，不能登记匹配。 |

## 数据与恢复

- 首次显式导入才建立 fund_sources_v1 和 fund_events_v1。前者保存最小业务字段和摘要，后者保存有序事件和审计编号。账户信息、联系人库、签名请求和 RPC 网络访问均不需要。来源投影包含项目钱包和内部业务依据，按私有数据保管。
- 一个副本一个完整批次。来源、批次和审计同事务提交。相同资料重放不追加记录。变更的批次必须另建副本，不覆盖旧来源。演练验证中断回滚、逐表差异、重启重放、两次恢复、原备份重新复制。校验摘要和关联审计用于检测意外损坏，不能代替独立留档。
- 仅本地受信任程序可调用 fund_ledger.post 与 void。提交时复核调用者提供的独立快照摘要、主交易、前序输出、钱包和收款原楼，使用最新事件摘要进行并发校验。经确认的原始快照须在外部私有归档中保存。台账保存提取结果及摘要，不能还原原始 RPC 响应。未重建链上交易或验证签名，无法证明数据来自主网或仍在有效链上。
- 更正追加 void，原凭证与审计保留。决议版本、申请人原楼变更，后续地址调整或不可见楼层会暂停对应汇总。旧凭证不转给新地址。未确定生效楼层时保留人工复核。损坏时启动转为恢复状态，暂停业务接口、定时任务和配套启动器的 MCP。具体步骤见 decision-storage.md 与 continuity-coverage.md。
- 试运行结束可丢弃隔离副本。正式环境若已有增量，先冻结写入并保全整卷、日志和待核凭证，再核对增量并重演恢复。旧程序无法自动识别新台账，不能仅回切程序。

## 委员会只读接口

GET /api/funds/ledger?topic_id=900，单个正整数。团队沿用现有四名委员的身份及工作台角色校验。本机直连管理员可读。拒绝访客、非委员、重复参数和无效主题格式。无 HTTP 或 MCP 记账入口。响应不含原始钱包、联系方式或 Notion 正文。

| 字段 | 使用说明 |
|---|---|
| state、revision | not_imported 未导入，needs_review 待核，matched_offline 有离线匹配且未触发当前警告。均不代表项目已经结清。revision 是本批次最新事件摘要。 |
| approvals | 有可复算依据的正式决定列表。grant 是该次引用的立项总额，同轮不能相加。amount 是该次批准金额。current 标识版本是否仍有效。unmatched_ckb 是该次批准减已登记且有效的对应实付，来源过期或存疑时返回 null。 |
| matched_funding、matched_payout、matched_refund | 仅汇总当前可复核的对应输出，十进制 CKB 文本。没有匹配则为 null。不能据此推断可用余额、已批未付或历史累计总额。 |
| transactions、proofs | 交易层给出整笔手续费、找零、总输出数和已匹配的输出位置。凭证层列交易号、网络、输出序号、区块高度、方向、资产、金额和失效状态。过期凭证保留，退出本次合计。 |
| sources、historical_references、review | 同轮来源数量、原报告或公告对应的历史引用、复核原因。历史匹配标签单独展示，不能再次加入已登记付款。未归属的资料仅见离线报告。 |

接入 UI 时保留当前六入口安排。资金页可先展示来源、凭证缺口、失效和待核项。空值显示为“待核”，不要展示为零或据此产生催付。进一步切换需新鲜备份、独立的受益人及多签映射、原始输出证据、跨轮与跨币种复核、增量演练和单独上线授权。
