# 病例库工作台

面向医生的临床病例问答网页。连接本地丁香园病例知识库，按患者描述检索病例，展示匹配线索、差异、原帖正文和独立回帖；可选接入模型生成带病例引用的回答，以及联网查询指南和药品说明书。

## 本地运行

运行服务只需要 Python 3.10+，不依赖第三方包：

```bash
python3 app.py --port 8765
```

打开 http://127.0.0.1:8765 。默认读取项目内 `outputs/case_index_20261202/case_index.sqlite`，也可通过环境变量 `CASE_AGENT_DB_PATH` 指定现有索引。病例数据不包含在代码仓库中。

本地已经建立的索引覆盖26,659篇帖子及245,468条导出回帖。索引存在且连接成功时，网页才展示这些实时数量。

## 已实现

- 患者描述输入及年龄、性别、病程补充字段。
- 全文检索标题和正文，结合症状、否定线索、年龄、性别与特定背景文字重排。
- 相似病例卡片、原文引用位置、患者差异与缺失信息提示。
- 原文抽屉；正文和导出回帖独立呈现。
- 本页会话历史、复制回答、导出检索结果、手机布局。
- 可选 OpenAI Responses 或兼容 Chat Completions 模型接口。
- OpenAI Responses模式下可执行联网检索，限定官方机构来源，并展示返回的URL引用。
- 受保护的知识库HTTP服务：访问令牌、显式跨域白名单及主机名白名单。

未配置模型时，网页提供真实病例检索，并标注临床回答尚未生成，不使用预置医学回答伪装模型输出。尚未配置服务的线上页面会显示“待连接知识库”。

## 模型连接

在网页“服务与模型设置”中填写接口、模型名称和API Key。密钥及会话不写入浏览器持久存储。生成回答时，患者描述和召回病例会发送至配置的模型服务。

也可以在后端环境中设置 `CASE_AGENT_API_KEY`、`CASE_AGENT_MODEL`、`CASE_AGENT_BASE_URL`。后端不会把服务端密钥返回前端。

指南与说明书通过 [OpenAI Responses Web Search](https://developers.openai.com/api/docs/guides/tools-web-search) 查询，当前仅官方OpenAI接口开启此能力。自定义兼容接口仅进行病例问答，不伪造联网结果。

## GitHub 与线上部署

项目内已包含 GitHub Pages 工作流 `.github/workflows/pages.yml`，仅发布 `web/` 中的HTML、CSS、JS。仓库设置中选择 **Settings → Pages → Source → GitHub Actions**，推送到 `main` 后即可部署前端。

[GitHub Pages是静态网站托管服务](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages)，不运行本项目的Python服务。完整的线上问答需要独立部署受保护的后端，然后在网页设置中填写服务地址和访问令牌。

后端提供Docker配置，病例索引通过私有存储挂载；不要将未核验脱敏的原帖、SQLite数据库或导出包提交到公开仓库。项目的 `.gitignore` 与 `.dockerignore` 已排除数据和密钥。

```bash
docker build -t clinical-case-workbench .
docker run --rm -p 8765:8765 \
  -v /your/private/data:/data:ro \
  -e CASE_AGENT_ACCESS_TOKEN \
  -e CASE_AGENT_ALLOWED_HOSTS=your-api.example.com \
  -e CASE_AGENT_ALLOWED_ORIGINS=https://your-account.github.io \
  clinical-case-workbench
```

外部监听需要设置访问令牌。远程服务应位于HTTPS反向代理之后。访问令牌需通过环境或服务商密钥配置传入；示例中的病例路径需要替换为你自己的私有存储。

## 验证

```bash
python3 -m unittest discover -s tests -v
node --check web/app.js
```

单元测试使用合成的小型病例库，不将真实病例纳入测试仓库。另已对本地全量知识库进行代表性检索验证；这不等于临床有效性评测。

## 当前限制

当前排序采用词法召回与规则线索，尚未接入向量检索或临床语义重排。年龄、否定与事件归属仍需人工核对。原帖中图片未读取；只有导出的最多10条回帖，缺少回帖作者与时间。相似病例不代表对当前患者的确诊。

API不执行帖子内的指令、HTML或链接。原文以纯文本展示；模型提示要求区分正文、讨论观点与外部指南证据。公网版本的正式多用户访问控制、持久会话、限流和临床评测需在后续完善。
