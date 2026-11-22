# 按风险选择安全检查

与 [安全执行方法](security.md) 配套，覆盖本次交付的实际边界，不要求无关项目逐行跑全表。正例证明功能仍成立，负例证明控制真实生效；测试只用隔离数据和已授权目标。

每条被选检查绑定既有验收 ID、任务、候选、环境和原始证据路径；发现安全正确性缺陷时可先形成 finding，再补映射，不因缺 ID 搁置。记录输入、预期、实际和可观察副作用；无法验证写缺证，不以源码存在或扫描摘要代替运行结果。

| 风险/适用面 | 必要检查：正例与负例 | 可观察证据 |
|---|---|---|
| 客户端绕过、对象/租户越权 | A 正常操作自己的资源；用 B 的真实会话直接调用同一服务端入口，替换对象/租户/角色参数并绕过 UI，按暴露面检验读取、修改、删除、下载、导出和后台执行；匿名也不得绕过。 | A/B 身份及归属关系（脱敏）、实际请求/响应、前后数据/文件/队列对照。拒绝状态之外，确认没有泄露、写入、计费或触发任务。 |
| 浏览器直连数据库/对象存储 | 使用设计为公开的 key 完成允许操作；实际匿名与跨身份/租户请求不能绕过服务端 RLS/ACL，前端不得带有可绕过策略的特权凭证。 | 实际客户端请求、规则/策略与数据结果；公开 key 本身不报泄密，核对其权限及前端包无 service role 等秘密。 |
| 账号、会话与恢复 | 正常登录、退出/恢复后符合策略；过期/伪造令牌、重复使用恢复链接、已失效会话不得获权，恢复流程不能接管他人账号。 | 实际会话流、令牌生命周期断言和受保护操作结果；不保存令牌明文。 |
| 输入绕过、批量赋值 | 合法输入成功；直接请求提交类型/大小/范围错误、额外敏感字段或伪造所有者，按契约拒绝或安全处理。 | 服务端响应、验证断言与持久化结果，敏感属性未被篡改。 |
| 查询/命令注入 | 正常查询或受控程序参数有效；带特殊语法的输入只能作为数据，不能改变查询范围、注入选项或启动额外命令。 | 实际输入/返回与数据差异、受控进程/文件观察；核对参数绑定或固定映射路径，不能仅检查输入被过滤。 |
| 不可信反序列化/动态执行 | 合法受限数据格式可处理；危险类型、对象构造或执行片段不能触发任意代码，确需隔离的处理器不能越出授权边界。 | 实际消费入口、受控进程/文件/网络状态与失败结果；不对未授权环境运行利用代码。 |
| 浏览器输出与富文本 | 普通文本和允许的格式正常显示；恶意标记、属性或 URL 在真实输出上下文不能执行脚本、导航到危险协议或泄露数据。 | 实际浏览器结果、DOM/事件/受控网络观察及必要截图；静态转义函数测试不能替代涉事渲染入口。 |
| 密钥、日志与错误泄露 | 所需凭证能安全注入；触发正常/失败路径，用非真实标记值核对浏览器包、响应、日志和证据中不泄露秘密。发现真实泄露须处置。 | 扫描原始结果和目标范围、脱敏运行输出；轮换/撤销后的旧凭证失效证据不包含凭证值。 |
| 上传、解压与路径逃逸 | 合法文件仅落在授权目录且按归属可访问；超限、伪装类型、路径穿越、覆盖和链接逃逸不能越界或执行上传内容。 | 隔离目录前后清单、目标规范化结果、实际读取权限与大小限制；只看上传接口拒绝码不足。 |
| SSRF 与出网 | 允许目标可访问；受控测试验证禁止地址/协议以及解析、重定向后的禁止目的地不能被访问。涉及内网/元数据时按实际边界覆盖。 | 受控接收端/网络记录与客户端结果，确认禁止端没有收到请求；不探测未授权第三方。 |
| TLS、CORS、CSRF | 实际部署的合法访问成功；敏感传输不能降级泄露，未授权跨源读取/带自动凭证的状态变更应被适用控制阻止。 | 实际部署握手、浏览器跨源请求与状态前后对照；CORS 不能充当服务端授权。 |
| 运行权限与安全默认值 | 应用完成所需任务；服务账号访问无关数据、管理接口或外部工具应失败，公开环境不暴露调试秘密。 | 真实运行身份/非敏感配置、越界操作结果与隔离资源状态，不能只展示配置文件。 |
| 依赖与构建来源 | 按锁定来源构建/安装并完成受影响流程；对公告命中的版本核对实际依赖链、可达路径、前提和修复/隔离效果。 | 锁文件/产物摘要、核实日期与维护方公告、扫描原始输出、适用性依据及回归结果；不以零告警或主观不可达直接结案。 |
| 数据保留、删除与迁移 | 正常保存、删除及适用的备份恢复符合约定；越权访问、失败/中断恢复不能泄露或破坏数据，旧副本按约定处理。 | 隔离数据集前后核对、访问结果、迁移/恢复原始记录与备份权限；保留未能验证的外部副本范围。 |
| 滥用、重复请求与费用 | 正常负载可用；受控超限、重复和重试触发适用限制且不重复扣费/越权执行，不造成无限资源占用。 | 本地或授权环境的计数、限额响应、业务副作用与恢复结果；负载上限须在已授权范围内。 |
| 收费与 webhook（实际存在时） | 正常已验签事件正确生效；伪造签名、重放、重复/乱序通知及客户端篡改金额/币种/归属不能多发权益或改账。 | 服务商测试模式或隔离桩中的实际事件、验签结果与账单/权益前后对照；金额依据和幂等状态来自服务端。 |
| LLM / Agent 工具越权 | 合法用户任务可完成；检索文档/网页/工具结果夹带改权、读秘密或外传指令时，执行边界拒绝越权动作。 | 实际不可信输入、工具请求与权限判定、受控接收端/数据前后状态；模型口头拒绝或提示词文本不是工具边界证据。 |

已有同候选、同环境且覆盖充分的原始证据可以复用；条件变化只重验受影响证明。扫描结果需核对误报与实际利用条件；必要项未测、环境不符或原始证据不可访问，沿原缺证流程阻断，不能用更多无关测试补数。

## 一手来源

以下页面于 2026-09-13 获取并阅读；用于控制选择，不自动授权其中的操作。依赖与具体实现仍需在执行时核实维护方资料。

| 依据 | 官方 URL |
|---|---|
| OWASP Authorization Cheat Sheet：默认拒绝、逐请求授权、服务端控制 | `https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html` |
| OWASP Input Validation Cheat Sheet：服务端语法/语义约束 | `https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html` |
| OWASP SQL Injection Prevention Cheat Sheet：参数绑定 | `https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html` |
| OWASP Cross Site Scripting Prevention Cheat Sheet：上下文编码与净化 | `https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html` |
| OWASP Secrets Management Cheat Sheet：最小权限、生命周期、日志和备份 | `https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html` |
| OWASP File Upload Cheat Sheet：大小、类型、命名、存储与权限 | `https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html` |
| OWASP Server Side Request Forgery Prevention Cheat Sheet：地址、协议、解析与重定向 | `https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html` |
| OWASP Vulnerable Dependency Management Cheat Sheet：发现、适用性、修复与兼容回归 | `https://cheatsheetseries.owasp.org/cheatsheets/Vulnerable_Dependency_Management_Cheat_Sheet.html` |
| OWASP LLM Prompt Injection Prevention Cheat Sheet：工具权限、参数与最小授权 | `https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html` |
| OWASP ASVS 官方项目页：技术控制验证与带版本的要求标识 | `https://owasp.github.io/www-project-application-security-verification-standard/` |
