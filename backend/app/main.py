import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from . import assistant, auth, notices, personal
from .db import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(
    title="知校 · 校园通知与报名待办助手",
    version="1.0.0",
    description="手机和电脑共用同一组接口。时间统一使用北京时间（UTC+8）。登录后通过 Authorize 填入 access_token。",
    lifespan=lifespan,
)
origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[url.strip() for url in origins.split(",") if url.strip()],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(RequestValidationError)
async def input_error(request, error):
    # 参数错误中省略原始输入，以免把密码或整篇通知回传给客户端。
    fields = [{k: item[k] for k in ("loc", "msg", "type")} for item in error.errors()]
    return JSONResponse(status_code=422, content={"detail": fields})


@app.get("/api/v1/health", tags=["服务"])
def health() -> dict[str, str]:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}


for module in (auth, notices, assistant, personal):
    app.include_router(module.router, prefix="/api/v1")
