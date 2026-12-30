from datetime import date, datetime, time
from threading import Lock
from typing import Literal

import pymupdf
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .auth import current_user, require_admin
from .db import get_db
from .models import Notice, now_cn
from .schemas import NoticeCreate, NoticeOut

router = APIRouter(tags=["校园通知"])
MAX_PDF_BYTES = 10 * 1024 * 1024
# FastAPI 同步路由会在线程池中运行，同一进程内串行调用 MuPDF。
pdf_lock = Lock()


class NoticePage(BaseModel):
    items: list[NoticeOut]
    total: int
    page: int
    page_size: int


class PdfText(BaseModel):
    text: str
    pages: int


@router.get("/notices", response_model=NoticePage, dependencies=[Depends(current_user)])
def list_notices(
    q: str = Query("", max_length=100),
    category: Literal["竞赛", "考试", "活动", "讲座", "其他"] | None = None,
    deadline_from: date | None = None,
    deadline_to: date | None = None,
    open_only: bool = False,
    sort: Literal["latest", "deadline"] = "latest",
    page: int = Query(1, ge=1, le=1_000_000),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if deadline_from and deadline_to and deadline_from > deadline_to:
        raise HTTPException(422, "开始日期不能晚于结束日期")

    filters = []
    if keyword := q.strip():
        fields = (Notice.title, Notice.department, Notice.content)
        filters.append(or_(*(field.icontains(keyword, autoescape=True) for field in fields)))
    if category:
        filters.append(Notice.category == category)
    if deadline_from:
        filters.append(Notice.deadline >= datetime.combine(deadline_from, time.min))
    if deadline_to:
        filters.append(Notice.deadline <= datetime.combine(deadline_to, time.max))
    if open_only:
        filters.append(Notice.deadline > now_cn())

    order = Notice.deadline.asc() if sort == "deadline" else Notice.created_at.desc()
    total = db.scalar(select(func.count()).select_from(Notice).where(*filters))
    statement = (
        select(Notice)
        .where(*filters)
        .order_by(order, Notice.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return NoticePage(items=db.scalars(statement).all(), total=total, page=page, page_size=page_size)


@router.post("/notices", response_model=NoticeOut, status_code=201, dependencies=[Depends(require_admin)])
def create_notice(data: NoticeCreate, db: Session = Depends(get_db)):
    notice = Notice(**data.model_dump())
    db.add(notice)
    db.commit()
    db.refresh(notice)
    return notice


@router.post("/notices/parse-pdf", dependencies=[Depends(require_admin)])
def parse_pdf(file: UploadFile) -> PdfText:
    raw = file.file.read(MAX_PDF_BYTES + 1)
    if len(raw) > MAX_PDF_BYTES:
        raise HTTPException(413, "请上传不超过 10 MB 的 PDF")
    if not raw.startswith(b"%PDF-"):
        raise HTTPException(415, "需要 PDF 格式的文件")
    try:
        with pdf_lock, pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass:
                raise HTTPException(422, "请先解除 PDF 密码保护")
            if doc.page_count > 40:
                raise HTTPException(413, "PDF 最多支持 40 页")
            parts = []
            length = 0
            for page in doc:
                text = page.get_text("text", sort=True).strip()
                length += len(text)
                if length > 100_000:
                    raise HTTPException(413, "文字超过 10 万字，请拆分文件后上传")
                parts.append(text)
    except (pymupdf.FileDataError, ValueError, RuntimeError) as error:
        raise HTTPException(422, "PDF 无法解析，请检查文件是否损坏") from error
    content = "\n\n".join(parts).strip()
    if not content:
        raise HTTPException(422, "未提取到文字，扫描件请先进行 OCR 识别")
    return PdfText(text=content, pages=len(parts))


@router.get("/notices/{notice_id}", response_model=NoticeOut, dependencies=[Depends(current_user)])
def get_notice(notice_id: int, db: Session = Depends(get_db)):
    notice = db.get(Notice, notice_id)
    if notice is None:
        raise HTTPException(404, "通知不存在")
    return notice
