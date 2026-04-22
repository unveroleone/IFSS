from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import get_pool, close_pool
from app.routes import auth, files
from app.routes import share


@asynccontextmanager
async def lifespan(app: FastAPI):
    await get_pool()
    yield
    await close_pool()


app = FastAPI(
    title="IFSS – File Hosting Service",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(files.router)
app.include_router(share.router)


@app.get("/health", tags=["health"])
async def health():
    return {"status": "ok"}
