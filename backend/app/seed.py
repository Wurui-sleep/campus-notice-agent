"""显式导入虚构的课堂通知，已有通知与待办不会被覆盖。"""
import os
from datetime import timedelta

from sqlalchemy import select

from .auth import passwords
from .db import Base, engine, SessionLocal
from .models import Notice, User, now_cn

SAMPLES = [
    dict(title="大学生计算机设计大赛校内选拔赛报名通知", department="计算机科学与技术学院",
         category="竞赛", days=3, team_min=2, team_max=5,
         content="本次选拔设软件开发、人工智能应用和数字媒体三个方向。每队须提交原创作品，说明团队分工。",
         requirements="在读本科生可跨专业组队，每队 2 至 5 人，每人限加入一队。",
         method="由队长在校内竞赛平台提交报名表和作品材料。",
         materials=["团队报名表", "作品说明书（PDF）", "三分钟演示视频"]),
    dict(title="大学生数学建模竞赛校内选拔报名通知", department="数学学院",
         category="竞赛", days=6, team_min=3, team_max=3,
         content="采用线上发题、限时提交论文的方式进行，赛前安排培训。",
         requirements="面向全校本科生，须 3 人组队，允许跨学院组队。队员不能重复报名。",
         method="队长提交队伍登记表与联系方式。", materials=["队伍登记表", "队员联系方式"]),
    dict(title="全国大学英语四、六级考试报名通知", department="教务处",
         category="考试", days=1, content="本期开放四级和六级笔试报名，请先核验学籍信息。",
         requirements="本校在籍本科生，报考六级须四级成绩不低于 425 分。",
         method="在考试系统核对资料，选择级别并缴费。", materials=["有效身份证件", "电子照片"]),
    dict(title="学术讲座：大语言模型与智能体的前沿探索", department="人工智能学院",
         category="讲座", days=2, content="地点为图书馆报告厅，分享检索增强和工具调用案例。",
         requirements="全校师生，每人限一个座位。", method="在学院讲座预约页登记。",
         materials=["校园卡", "预约记录"]),
    dict(title="图书馆志愿者招募及服务时间安排", department="校团委",
         category="活动", days=5, content="岗位包括图书归架和读者引导，周末每班两小时。",
         requirements="面向全校学生，须参加岗前培训。", method="在志愿服务平台提交班次。",
         materials=["志愿者登记表", "空闲时间表"]),
]


def seed():
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        password = os.getenv("ADMIN_PASSWORD")
        if password and not db.scalar(select(User.id).where(User.username == "admin")):
            if not 8 <= len(password) <= 128:
                raise ValueError("ADMIN_PASSWORD 长度要求 8 至 128 位")
            db.add(User(username="admin", password_hash=passwords.hash(password), is_admin=True))
        titles = set(db.scalars(select(Notice.title).where(Notice.is_demo.is_(True))))
        base = now_cn().replace(hour=17, minute=0, second=0, microsecond=0)
        count = 0
        for sample in SAMPLES:
            if sample["title"] in titles:
                continue
            fields = sample.copy()
            deadline = base + timedelta(days=fields.pop("days"))
            db.add(Notice(**fields, deadline=deadline, is_demo=True))
            count += 1
        db.commit()
        print(f"Inserted {count} demo notices.")


if __name__ == "__main__":
    seed()
