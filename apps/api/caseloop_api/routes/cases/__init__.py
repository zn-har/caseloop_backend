from fastapi import APIRouter

from . import matters, documents, messages, calendar

router = APIRouter()
for module in (matters, documents, messages, calendar):
    router.include_router(module.router)
