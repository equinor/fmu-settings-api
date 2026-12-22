"""Dependencies injected into FastAPI."""

from fmu_settings_api.interfaces.smda_api import SmdaAPI

from .auth import AuthTokenDep
from .permissions import RefreshLockDep, WritePermissionDep
from .project import ProjectServiceDep, ProjectServiceForRestoreDep
from .resource import ResourceServiceDep
from .session import (
    ProjectSessionDep,
    ProjectSessionServiceDep,
    SessionDep,
    SessionServiceDep,
    get_session,
)
from .smda import (
    ProjectSmdaServiceDep,
    SmdaInterfaceDep,
    SmdaServiceDep,
)
from .sumo import SumoServiceDep
from .user_fmu import UserFMUDirDep
from .validation import ProjectValidationServiceDep

__all__ = [
    "AuthTokenDep",
    "UserFMUDirDep",
    "get_session",
    "SessionDep",
    "SessionServiceDep",
    "ProjectSessionDep",
    "ProjectSessionServiceDep",
    "RefreshLockDep",
    "SmdaInterfaceDep",
    "ProjectSmdaServiceDep",
    "SmdaServiceDep",
    "SumoServiceDep",
    "WritePermissionDep",
    "SmdaAPI",
    "ProjectServiceDep",
    "ProjectServiceForRestoreDep",
    "ResourceServiceDep",
    "ProjectValidationServiceDep",
]
