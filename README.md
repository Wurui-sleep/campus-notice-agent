# 知校 · 校园通知与报名待办助手

学生可以问“最近有哪些竞赛？”，从回答中选中数学建模竞赛，再问“我们两个人能参加吗？”。助手根据通知里的组队人数给出判断。学生确认后，前端将这条通知加入个人待办，手机和电脑登录同一账号就能继续勾选材料。

[前端联调指南](docs/frontend.md) · [OpenAPI 接口文件](docs/openapi.json)

## 技术方案与分工

| 位置 | 技术 | 负责内容 |
| --- | --- | --- |
| `frontend/` | 建议 Vue 3、TypeScript、Vite、Axios | 预留给前端同学。实现响应式页面、登录、通知筛选、问答卡片、待办及收藏 |
| `backend/app/` | Python 3.11、FastAPI、Pydantic、SQLAlchemy 2 | 账号权限、通知导入与查询、助手工具调用、个人数据读写 |
| 数据库 | MySQL 8 或 SQLite | 用户、登录会话、通知、待办、收藏 |
| 接口 | HTTP + JSON、OpenAPI | 统一前缀 `/api/v1`。文件上传使用 multipart 表单。日期和时间按北京时间处理 |

## 本地启动

在仓库根目录打开 PowerShell，执行以下命令。建议使用 Python 3.11。

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

macOS 或 Linux 将命令中的 `.\.venv\Scripts\python.exe` 换成 `.venv/bin/python`。默认在 `backend/campus.db` 创建 SQLite 数据库。启动后访问 [Swagger 调试页](http://127.0.0.1:8000/docs) 或 [健康检查](http://127.0.0.1:8000/api/v1/health)。

### 第一次联调

1. `POST /api/v1/auth/register` 自行注册学生账号，再用同样的用户名和密码调用 `POST /api/v1/auth/login`。将响应中的 `access_token` 粘贴到 Swagger 的 **Authorize**。
2. `POST /api/v1/assistant/chat` 发送 `{"message":"最近有哪些竞赛？"}`。从返回的 `notices` 选择一条记录，把它的 `id` 作为下次追问的 `notice_id`。
3. 用户点击确认后，前端给 `POST /api/v1/tasks` 发送 `{"notice_id":2}`，把 2 换成实际通知 ID。另一台设备登录相同账号，调用 `GET /api/v1/tasks` 即可读到结果。
4. 用 `PATCH /api/v1/tasks/{task_id}` 更新清单。请求带上最新版本号，例如 `{"version":1,"checked":[0]}`。如果另一端已经修改，接口返回 409，前端应刷新列表。

### 通知来源与管理

`python -m app.seed` 仅补充缺少的五条虚构示例通知。示例标有 `is_demo=true`，截止时间相对首次导入日计算，重复执行保留原日期。管理员可通过接口录入学校发布的通知。系统管理报名材料和截止时间，实际报名由学生按通知指定的渠道完成。

若要启用管理员，请在 `backend/` 复制 `.env.example` 为 `.env`，填写 8–128 位的 `ADMIN_PASSWORD`，再执行一次 `python -m app.seed`。此命令只在管理员不存在时创建 `admin`。管理员上传文字型 PDF 后，后端通过 PyMuPDF 提取正文，管理员核对条件、提交入口和截止时间后调用发布接口。可填写 `source_url` 供学生查看原文。

### 数据库和助手配置

MySQL 8 需要先创建 utf8mb4 编码的空库。将 `.env` 中的 `DATABASE_URL` 设置为 `mysql+pymysql://用户名:密码@127.0.0.1:3306/campus?charset=utf8mb4`，其中账号和密码中的特殊字符需 URL 编码。换库后重新执行初始化并启动服务。两台设备通过同一个后端访问数据。

助手默认以本地规则解析常见问句。若要使用支持工具调用的 OpenAI 兼容服务，在后端 `.env` 填写 `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 后重启。模型接收问题文本，返回查询意图、类型、关键词。后端校验参数后查库，依据通知的原始字段回答，并根据人数范围判断是否满足组队要求。模型请求失败时自动回退到本地规则。响应字段 `engine` 标明实际路径。

## 测试

在 `backend/` 目录执行以下命令。测试使用独立临时 SQLite 数据库和模拟模型响应。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

修改接口后，在同一目录重新导出 OpenAPI，供前端更新类型和调试工具。

```powershell
.\.venv\Scripts\python.exe -c "import json; from pathlib import Path; from app.main import app; Path('../docs/openapi.json').write_text(json.dumps(app.openapi(),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')"
```
