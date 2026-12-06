from fastapi import APIRouter

from . import advocates, proposals

router = APIRouter()
for module in (advocates, proposals):
    router.include_router(module.router)
