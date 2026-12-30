"""校园通知问答。模型只选查询参数，答案和条件判断使用数据库原文。"""

import os
import re
from datetime import datetime, timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import current_user
from .db import get_db
from .models import Notice, Task, User, now_cn
from .schemas import NoticeOut

router = APIRouter(tags=["校园助手"])
Intent = Literal[
    "search", "requirements", "materials", "deadline", "method", "tasks", "add_task", "help"
]
Category = Literal["竞赛", "考试", "讲座", "活动", "其他"]


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=500)
    notice_id: int | None = Field(default=None, gt=0, description="追问时传入选中的通知 ID")


class Answer(BaseModel):
    reply: str
    notices: list[NoticeOut]
    intent: Intent
    engine: Literal["rules", "llm"]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    intent: Intent
    category: Category | None = None
    keyword: str = Field(default="", max_length=64)


def team_size(text: str) -> int | None:
    match = re.search(r"(\d+|[一二两三四五六七八九十]+)\s*(?:个)?人(?!工)", text)
    if not match:
        return None
    size = match[1].replace("两", "二")
    if size.isdecimal():
        return int(size)
    if len(size) == 1:
        return "〇一二三四五六七八九十".index(size)
    return None


def title_keyword(text: str) -> str:
    if re.search("四六级|四级|六级|cet", text, re.I):
        return "英语"
    if "数模" in text:
        return "建模"
    # 保留用户输入的项目名，兼容临时导入的通知。
    title = re.search("《([^》]{1,64})》", text)
    if title:
        return title[1]
    for term in ("数学建模", "建模", "计算机设计", "英语", "普通话", "摄影",
                 "志愿", "图书馆", "智能体", "大语言模型", "实习", "简历", "面试"):
        if term in text:
            return term
    name = re.match(r"([\w·]{2,32}?)(?:竞赛|比赛|大赛|考试|讲座|活动)", text)
    if name and not re.search("我|你|什么|哪些|这|那|能|可以|还|近|周|天|快|的|有|查|请问|校内|学校|校园", name[1]):
        return name[1]
    return ""


def local_plan(text: str) -> Plan:
    category = next((name for pattern, name in [
        ("竞赛|赛事|比赛|大赛|校赛", "竞赛"), ("考试|考证", "考试"),
        ("讲座|分享会", "讲座"), ("活动|招募", "活动"),
    ] if re.search(pattern, text)), None)
    keyword = title_keyword(text)
    if re.search("待办|任务|日程", text):
        intent = "add_task" if re.search("加入|添加|创建|记下|放入|设为|加到", text) else "tasks"
    elif re.search("材料|准备|清单|文件|带什么", text):
        intent = "materials"
    elif re.search("怎么报|如何报|报名方式|报名入口|在哪报", text):
        intent = "method"
    elif re.search("截止|到期|时间|哪天|什么时候", text):
        intent = "deadline"
    elif team_size(text) is not None or re.search("条件|要求|组队|几人|几个人|人数|资格|队友|多少人|能参加|能报", text):
        intent = "requirements"
    elif category or keyword or re.search("通知|报名|最近|近期|本周|这周", text):
        intent = "search"
    else:
        intent = "help"
    return Plan(intent=intent, keyword=keyword, category=category)


def plan_query(text: str) -> tuple[Plan, str]:
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    model, key = os.getenv("LLM_MODEL"), os.getenv("LLM_API_KEY")
    if base and model and key:
        tool = {
            "name": "query_notices",
            "parameters": Plan.model_json_schema(),
            "description": "提取通知查询意图。keyword 只写原话中的标题关键词，泛问或追问时留空。"
                           "查询个人待办用 tasks，明确要求加入待办才用 add_task。组队人数用 requirements。",
        }
        try:
            response = httpx.post(
                f"{base}/chat/completions", timeout=6.0,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": model, "messages": [{"role": "user", "content": text}],
                      "tools": [{"type": "function", "function": tool}], "tool_choice": "required"},
            )
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
            call = message["tool_calls"][0]["function"]
            if call["name"] == tool["name"]:
                return Plan.model_validate_json(call["arguments"]), "llm"
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, IndexError, TypeError):
            pass
    return local_plan(text), "rules"


def candidates(db: Session, user: User, question: Question, plan: Plan, now: datetime) -> list[Notice]:
    query = select(Notice)
    if plan.intent == "tasks":
        query = query.join(Task, Task.notice_id == Notice.id).where(
            Task.user_id == user.id, Task.done.is_(False)
        )
    elif question.notice_id is not None:
        notice = db.get(Notice, question.notice_id)
        if notice is None:
            raise HTTPException(404, "找不到指定的通知")
        return [notice]
    else:
        query = query.where(Notice.deadline > now)
    if plan.category:
        query = query.where(Notice.category == plan.category)
    if plan.keyword:
        query = query.where(Notice.title.icontains(plan.keyword, autoescape=True))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if re.search("本周|这周", question.message):
        query = query.where(Notice.deadline < midnight + timedelta(days=7 - now.weekday()))
    elif re.search("近期|最近|一周内|七天|7天|快截止", question.message):
        query = query.where(Notice.deadline <= now + timedelta(days=7))
    elif plan.intent == "deadline" and re.search("今天|明天|后天", question.message):
        offset = next(i for i, day in enumerate(["今天", "明天", "后天"]) if day in question.message)
        start = midnight + timedelta(days=offset)
        query = query.where(Notice.deadline >= start, Notice.deadline < start + timedelta(days=1))
    return list(db.scalars(query.order_by(Notice.deadline, Notice.id).limit(10)))


def describe(notice: Notice, intent: Intent, size: int | None) -> str:
    if intent == "materials":
        return "、".join(notice.materials) or "通知未列出材料。"
    if intent == "method":
        return notice.method or "通知未列出报名方式。"
    if intent == "requirements":
        rule = notice.requirements
        low, high = notice.team_min, notice.team_max
        if low is not None and high is not None:
            if not rule:
                rule = f"每队 {low} 人。" if low == high else f"每队 {low} 至 {high} 人。"
            if size is None:
                return rule
            if size < low:
                return f"还需 {low - size} 人。{rule}"
            if size > high:
                return f"人数超过上限 {size - high} 人。{rule}"
            return f"组队人数符合要求。{rule}"
        return rule or "通知未列出具体要求。"
    return f"{notice.deadline:%Y-%m-%d %H:%M} 截止"


@router.post("/assistant/chat", summary="查询通知、核对报名要求或查看待办")
def chat(question: Question, db: Session = Depends(get_db),
         user: User = Depends(current_user)) -> Answer:
    plan, engine = plan_query(question.message)
    now = now_cn()
    notices = [] if plan.intent == "help" else candidates(db, user, question, plan, now)
    if plan.intent == "help":
        reply = "试试问“最近有哪些竞赛？”或“数学建模需要几人组队？”"
    elif not notices:
        reply = "没有匹配的未完成待办。" if plan.intent == "tasks" else "未找到符合条件的通知。"
    else:
        size = team_size(question.message)
        lines = [
            f"《{n.title}》{'（已截止）' if n.deadline <= now else ''} {describe(n, plan.intent, size)}"
            for n in notices
        ]
        if plan.intent == "add_task" and any(n.deadline > now for n in notices):
            lines.append("请确认要加入待办的通知。")
        reply = "\n".join(lines)
    return Answer(reply=reply, notices=[NoticeOut.model_validate(n) for n in notices],
                  intent=plan.intent, engine=engine)
