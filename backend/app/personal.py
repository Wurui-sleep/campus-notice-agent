from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, contains_eager
from sqlalchemy.orm.exc import StaleDataError

from .auth import current_user
from .db import get_db
from .models import Favorite, Notice, Task, User, now_cn
from .schemas import NoticeOut, TaskCreate, TaskOut, TaskUpdate

router = APIRouter(tags=["个人待办与收藏"])


def get_notice(db: Session, notice_id: int) -> Notice:
    notice = db.get(Notice, notice_id)
    if notice is None:
        raise HTTPException(404, "通知不存在")
    return notice


@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = (select(Task).join(Task.notice).options(contains_eager(Task.notice))
             .where(Task.user_id == user.id).order_by(Task.done, Notice.deadline, Task.id))
    return db.scalars(query).all()


@router.post("/tasks", response_model=TaskOut)
def add_task(data: TaskCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    existing = select(Task).where(Task.user_id == user.id, Task.notice_id == data.notice_id)
    if task := db.scalar(existing):
        return task
    notice = get_notice(db, data.notice_id)
    if notice.deadline <= now_cn():
        raise HTTPException(409, "报名已截止")
    task = Task(user_id=user.id, notice=notice)
    db.add(task)
    try:
        db.commit()
    except IntegrityError:
        # 两台设备同时添加同一个待办时，返回已经成功创建的记录。
        db.rollback()
        return db.scalars(existing).one()
    return task


def owned_task(db: Session, user: User, task_id: int, version: int) -> Task:
    task = db.scalar(select(Task).where(Task.id == task_id, Task.user_id == user.id))
    if not task:
        raise HTTPException(404, "待办不存在")
    if task.version != version:
        raise HTTPException(409, "待办有更新，请刷新后重试")
    return task


def commit_task(db: Session):
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(409, "待办有更新，请刷新后重试")


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: int, data: TaskUpdate, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    task = owned_task(db, user, task_id, data.version)
    if data.checked is not None:
        if any(i >= len(task.notice.materials) for i in data.checked):
            raise HTTPException(422, "材料下标超出清单范围")
        task.checked = sorted(set(data.checked))
    if data.done is not None:
        task.done = data.done
    commit_task(db)
    return task


@router.delete("/tasks/{task_id}", status_code=204)
def remove_task(task_id: int, version: int = Query(ge=1),
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(owned_task(db, user, task_id, version))
    commit_task(db)


@router.get("/favorites", response_model=list[NoticeOut])
def favorites(user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = (select(Notice).join(Favorite).where(Favorite.user_id == user.id)
             .order_by(Favorite.created_at.desc(), Notice.id.desc()))
    return db.scalars(query).all()


@router.put("/favorites/{notice_id}", status_code=204)
def save_favorite(notice_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    get_notice(db, notice_id)
    key = (user.id, notice_id)
    if not db.get(Favorite, key):
        db.add(Favorite(user_id=user.id, notice_id=notice_id))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if not db.get(Favorite, key):
                raise


@router.delete("/favorites/{notice_id}", status_code=204)
def remove_favorite(notice_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(Favorite).where(Favorite.user_id == user.id, Favorite.notice_id == notice_id))
    db.commit()
