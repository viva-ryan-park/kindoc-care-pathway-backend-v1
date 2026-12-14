from typing import Annotated

from fastapi import Depends

from app.login_locks.repository import LoginLockRepository
from app.login_locks.service import LoginLockService


def get_login_lock_repository() -> LoginLockRepository:
    return LoginLockRepository()


def get_login_lock_service(
    repository: Annotated[LoginLockRepository, Depends(get_login_lock_repository)],
) -> LoginLockService:
    return LoginLockService(repository)
