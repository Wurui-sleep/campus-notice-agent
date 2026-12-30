# 知校｜前端联调指南

在 `frontend/` 开发一套 Vue 3 响应式网页。电脑和手机用同一账号分别登录，就可以共享待办和收藏。先打通 **登录 → 查竞赛 → 选一条追问 → 确认加入待办 → 手机勾选材料**，再做管理端导入。

后端启动步骤见 [项目说明](../README.md)。启动后访问 [Swagger](http://127.0.0.1:8000/docs)，也可以把 [OpenAPI 文件](./openapi.json) 导入 Apifox。以下接口统一省略前缀 `/api/v1`。请求体默认为 JSON，成功直接读 Axios 的 `response.data`，状态码 `204` 表示没有响应体。

## 1. 手机与电脑连接同一后端

在 Vue 3 + Vite 项目内执行 `npm install axios`，将下面的 `server` 配置合并进 `vite.config.ts`。示例假定前后端都在演示电脑上运行。若后端在另一台电脑上，将 `target` 改为那台机器可访问的地址。

```ts
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
  },
})
```

运行 `npm run dev`。电脑打开 `http://localhost:5173`，手机连接同一可互访的 Wi-Fi，打开 Vite 输出的 Network 地址，例如 `http://192.168.1.23:5173`。手机上的 `localhost` 指向手机自身，前端请求统一用相对路径。

先测 `GET /health`。两端分别访问各自网页地址下的 `/api/v1/health`，均返回 `{"status":"ok"}` 即可开始联调。在已安装依赖的后端环境中，从 `backend/` 执行一次 `python -m app.seed` 可载入 5 条演示通知。

## 2. 注册与登录

自行注册演示账号，例如 `demo123`。用户名限 3–40 位英文字母、数字或下划线，忽略大小写。密码长度为 8–128 位。注册后再登录，令牌有效期为 7 天。使用 Swagger 调试时，点击 **Authorize** 后只粘贴 `access_token` 的值。

| 接口 | 参数 | 成功响应 |
| --- | --- | --- |
| `POST /auth/register` | `{username, password}` | 201，`{id, username, is_admin}` |
| `POST /auth/login` | 同上 | `{access_token, token_type, expires_at, user}` |
| `GET /auth/me` | Bearer 令牌 | `{id, username, is_admin}` |
| `POST /auth/logout` | Bearer 令牌 | 204，注销当前会话，前端清除本机令牌 |

可将下列代码放在 `src/api.ts`。注册、登录和健康检查可以匿名访问，其余接口需发送 `Authorization: Bearer <access_token>`。

```ts
import axios from 'axios'

export const api = axios.create({ baseURL: '/api/v1', timeout: 20000 })
api.interceptors.request.use(config => {
  const token = sessionStorage.getItem('token')
  if (token) config.headers.Authorization = 'Bearer ' + token
  return config
})

export async function login(username: string, password: string) {
  const { data } = await api.post('/auth/login', { username, password })
  sessionStorage.setItem('token', data.access_token)
  return data.user
}
```

## 3. 通知列表、详情与问答

- `GET /notices` 返回 `{items, total, page, page_size}`。支持关键词 `q`、分类 `category`、仅未截止 `open_only=true`、按发布或截止排序 `sort=latest|deadline`。默认第 1 页，每页 20 条，最多 100 条。日历按截止日筛选，`deadline_from`、`deadline_to` 使用 `YYYY-MM-DD`，包含首尾日期。
- `GET /notices/{notice_id}` 返回单条通知。分类为竞赛、考试、讲座、活动、其他。时间字段均按北京时间处理，响应中的时间串不带时区，显示时可直接取年月日、时分。需要跨时区计算时给响应串补上 `+08:00`。
- `POST /assistant/chat` 接收 `{message, notice_id?}`，问题长度 1–500 字。首次查询省略 ID，用户点选通知后，在后续问题中传入该通知的 `id`。切换话题时清除 ID。响应为 `{reply, notices, intent, engine}`，其中 `notices` 是最多 10 条可点击的完整通知。每次请求独立，前端负责保存对话历史。

```ts
export interface Notice {
  id: number
  title: string
  category: '竞赛' | '考试' | '讲座' | '活动' | '其他'
  department: string
  content: string
  requirements: string
  method: string
  materials: string[]
  deadline: string
  team_min: number | null
  team_max: number | null
  source_url: string | null
  is_demo: boolean
  created_at: string
}

export const ask = (message: string, notice_id?: number) =>
  api.post('/assistant/chat', { message, notice_id })
```

示例问句为“最近有哪些竞赛？”。用户点选数学建模竞赛后，携带其 ID 追问“我们两个人能组队吗？”“要准备哪些材料？”。渲染 `reply` 时用 `white-space: pre-line` 保留换行。标明 `is_demo` 的示例通知，有 `source_url` 时显示原文链接。

| 字段 | 前端处理 |
| --- | --- |
| `intent` 为 `search`、`requirements`、`materials`、`deadline` 或 `method` | 展示答复与通知卡片，可展开原文 |
| `intent` 为 `tasks` 或 `help` | 分别展示未完成待办关联的通知或提问提示 |
| `intent` 为 `add_task` | 显示确认按钮。用户选中并确认后再发 `POST /tasks` |
| `engine` 为 `rules` 或 `llm` | 分别表示本地规则或模型解析。模型密钥由后端管理 |

## 4. 待办与收藏

待办对象为 `{id, notice_id, notice, done, checked, version}`。其中 `id` 是待办 ID，`notice` 是上面的完整通知。勾选清单和完成整项待办分别保存。

| 接口 | 请求与响应 |
| --- | --- |
| `GET /tasks` | 返回当前用户的待办数组 |
| `POST /tasks` | 传 `{notice_id}`，返回待办对象。重复添加同一通知返回已有待办。新加已截止的通知会返回 409 |
| `PATCH /tasks/{task_id}` | 传最新 `version` 和 `done`、`checked` 中至少一项，返回更新后的待办对象 |
| `DELETE /tasks/{task_id}?version=2` | 用该条待办的实际版本号替换示例值，成功返回 204 |
| `GET /favorites` | 返回收藏的通知数组 |
| `PUT /favorites/{notice_id}`、`DELETE /favorites/{notice_id}` | 收藏、取消收藏，均返回 204 |

`checked` 是已勾选材料的完整下标数组，从 0 起算。例如勾选第一、第三项时发送 `[0, 2]`，全部取消时发送 `[]`。每次成功更新后，用返回的对象替换本地待办，下一次操作带上新版本。

```ts
export async function updateChecklist(task: { id: number; version: number }, checked: number[]) {
  const { data } = await api.patch('/tasks/' + task.id, { version: task.version, checked })
  return data
}
```

双端展示时，页面重新获得焦点后刷新列表。若要在电脑投影上看到手机的操作，可在待办页每 3 秒拉取一次 `GET /tasks`，离开页面时停止。修改或删除待办收到 409 时，重新获取服务器版本，提示用户核对后再操作。

## 5. 管理员导入

根据 `user.is_admin` 显示导入入口。先用 `FormData` 上传 PDF，再由管理员核对文本、填写截止时间和报名条件，确认后发布。

1. `POST /notices/parse-pdf` 上传字段名为 `file` 的文件，返回 `{text, pages}`。支持文字型 PDF，最多 10 MB、40 页、10 万字。将 `text` 回填到正文编辑框。扫描件需先做 OCR。
2. `POST /notices` 提交通知对象，省略 `id`、`is_demo`、`created_at`。可省略 `materials`、`team_min`、`team_max`、`source_url`。人数上下限必须同时填写或同时留空。成功返回 201 和新通知对象。

## 6. 错误提示

从 `error.response?.data?.detail` 取错误信息。字符串可直接展示，422 的字段校验错误也可能是数组，可逐项读取 `loc` 和 `msg`。401 表示登录失败或令牌失效，403 表示缺少管理员权限，404 表示记录不存在，409 可能表示用户名冲突、报名已截止或待办版本过期。上传文件过大时返回 413，文件格式不符时返回 415。
