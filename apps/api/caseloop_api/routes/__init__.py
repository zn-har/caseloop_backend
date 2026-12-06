from fastapi import APIRouter

from . import cases, demo, leads, operations

api_router = APIRouter()
for module in (cases, leads, operations, demo):
    api_router.include_router(module.router)
