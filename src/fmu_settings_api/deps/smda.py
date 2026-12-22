"""SMDA dependencies."""

from typing import Annotated

from fastapi import Depends, HTTPException

from fmu_settings_api.interfaces.smda_api import SmdaAPI
from fmu_settings_api.interfaces.sumo_api import (
    SumoApi,
    SumoAuthenticationRequiredError,
    SumoUnavailableError,
)
from fmu_settings_api.services.smda import SmdaService

from .session import ProjectSessionDep, SessionDep


def get_smda_api() -> SmdaAPI:
    """Returns an Smda api object querying SMDA through Sumo as the current user.

    This is not a coroutine, as getting access to Sumo does blocking work.
    """
    try:
        sumo_access = SumoApi().get_access()
    except SumoAuthenticationRequiredError as e:
        raise HTTPException(status_code=424, detail=str(e)) from e
    except SumoUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e

    return SmdaAPI(
        base_url=sumo_access.base_url,
        access_token=sumo_access.access_token,
    )


def get_smda_interface(session: SessionDep) -> SmdaAPI:
    """Returns an Smda interface for the .fmu session."""
    return get_smda_api()


SmdaInterfaceDep = Annotated[SmdaAPI, Depends(get_smda_interface)]


def get_project_smda_interface(session: ProjectSessionDep) -> SmdaAPI:
    """Returns an Smda interface for the project .fmu session."""
    return get_smda_api()


ProjectSmdaInterfaceDep = Annotated[SmdaAPI, Depends(get_project_smda_interface)]


async def get_smda_service(smda_api: SmdaInterfaceDep) -> SmdaService:
    """Returns an SmdaService instance for the session."""
    return SmdaService(smda_api)


SmdaServiceDep = Annotated[SmdaService, Depends(get_smda_service)]


async def get_project_smda_service(smda_api: ProjectSmdaInterfaceDep) -> SmdaService:
    """Returns an SmdaService instance for the project session."""
    return SmdaService(smda_api)


ProjectSmdaServiceDep = Annotated[SmdaService, Depends(get_project_smda_service)]
