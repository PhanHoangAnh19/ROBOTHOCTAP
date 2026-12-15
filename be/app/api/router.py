# Tầng API: gộp router phiên bản mới và giữ riêng các URL tương thích cũ.
from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_admin, get_current_device
from app.api.routes import (
    accounts, announcements, auth, devices, invites, events, family, health, llm_logs, prompts, providers, settings, stats,
)

legacy_router = APIRouter()
legacy_router.include_router(events.router)
legacy_router.include_router(stats.legacy_router)
legacy_router.include_router(llm_logs.router)
legacy_router.include_router(llm_logs.history_router)

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(auth.router)
router.include_router(accounts.router)
router.include_router(devices.claim_router)
router.include_router(devices.router)
router.include_router(providers.router)
router.include_router(prompts.router)
router.include_router(settings.router)
router.include_router(family.students_router)
router.include_router(family.classes_router)
router.include_router(family.events_router)
router.include_router(family.homework_router)
router.include_router(announcements.router)
router.include_router(invites.router)
router.include_router(events.device_router)
router.include_router(stats.legacy_router, dependencies=[Depends(get_current_admin)])
router.include_router(stats.router, dependencies=[Depends(get_current_admin)])
router.include_router(llm_logs.router, dependencies=[Depends(get_current_device)])
router.include_router(llm_logs.history_router, dependencies=[Depends(get_current_admin)])
