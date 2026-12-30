"""FastAPI app factory.

Wiring order matters:
1. Middleware (request id) — must be registered before the app starts taking
   requests so every request gets traced.
2. Exception handlers — must be registered before any router is included, so
   they catch errors from those routes.
3. Routers — mounted last.
4. Lifespan — runs the seed bootstrap on startup.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.middleware import RequestIdMiddleware
from app.core.seed import ensure_plugins, ensure_seed_users
from app.plugins.accounting.reminders import run_accounting_monthly_loop
from app.plugins.anniversary.reminders import run_anniversary_reminder_loop
from app.plugins.calendar.reminders import run_calendar_reminder_loop
from app.plugins.chat.cleanup import run_chat_cleanup_loop
from app.plugins.chat.push import run_chat_push_dispatcher
from app.plugins.expiry.reminders import run_expiry_reminder_loop
from app.plugins.pet.reminders import run_pet_reminder_loop
from app.plugins.plant.reminders import run_plant_reminder_loop
from app.plugins.plant.uploads import run_upload_cleanup
from app.plugins.registry import registry
from app.plugins.retirement.reminders import run_retirement_loop
from app.plugins.stock.reminders import run_stock_weekly_loop
from app.plugins.subscription.reminders import run_subscription_reminder_loop
from app.plugins.wealth.reminders import run_wealth_sync_loop
from app.services.anniversary_wechat import run_wechat_subscribe_loop
from app.services.calendar_wechat import run_calendar_wechat_loop
from app.services.chore_wechat import run_chore_wechat_loop
from app.services.expiry_wechat import run_expiry_wechat_loop
from app.services.pet_wechat import run_pet_wechat_loop
from app.services.plant_wechat import run_plant_wechat_loop
from app.services.push_dispatcher import run_push_dispatcher


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await ensure_seed_users()
    await ensure_plugins()

    # Background loops, each gated by its own flag (all off in dev/tests). A
    # single stop event shuts them all down cleanly on app teardown.
    stop = asyncio.Event()
    tasks: list[asyncio.Task[None]] = []
    if settings.wechat_subscribe_enabled:
        tasks.append(asyncio.create_task(run_wechat_subscribe_loop(stop)))
        tasks.append(asyncio.create_task(run_chore_wechat_loop(stop)))
        tasks.append(asyncio.create_task(run_calendar_wechat_loop(stop)))
        tasks.append(asyncio.create_task(run_expiry_wechat_loop(stop)))
        tasks.append(asyncio.create_task(run_pet_wechat_loop(stop)))
        tasks.append(asyncio.create_task(run_plant_wechat_loop(stop)))
    if settings.push_enabled:
        tasks.append(asyncio.create_task(run_push_dispatcher(stop)))
        tasks.append(asyncio.create_task(run_chat_push_dispatcher(stop)))
    tasks.append(asyncio.create_task(run_chat_cleanup_loop(stop)))
    tasks.append(asyncio.create_task(run_upload_cleanup(stop)))
    if settings.anniversary_reminder_enabled:
        tasks.append(asyncio.create_task(run_anniversary_reminder_loop(stop)))
    if settings.accounting_monthly_notice_enabled:
        tasks.append(asyncio.create_task(run_accounting_monthly_loop(stop)))
    if settings.stock_weekly_notice_enabled:
        tasks.append(asyncio.create_task(run_stock_weekly_loop(stop)))
    if settings.calendar_reminder_enabled:
        tasks.append(asyncio.create_task(run_calendar_reminder_loop(stop)))
    if settings.subscription_reminder_enabled:
        tasks.append(asyncio.create_task(run_subscription_reminder_loop(stop)))
    if settings.plant_reminder_enabled:
        tasks.append(asyncio.create_task(run_plant_reminder_loop(stop)))
    if settings.pet_reminder_enabled:
        tasks.append(asyncio.create_task(run_pet_reminder_loop(stop)))
    if settings.retirement_reminder_enabled:
        tasks.append(asyncio.create_task(run_retirement_loop(stop)))
    if settings.expiry_reminder_enabled:
        tasks.append(asyncio.create_task(run_expiry_reminder_loop(stop)))
    if settings.wealth_sync_enabled:
        tasks.append(asyncio.create_task(run_wealth_sync_loop(stop)))

    try:
        yield
    finally:
        stop.set()
        for task in tasks:
            await task


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)
    app.include_router(api_router)
    for _reg in registry.list_registrations():
        if _reg.public_router is not None:
            app.include_router(_reg.public_router)
    return app


app = create_app()
