"""Routes for querying SMDA's API."""

from collections.abc import Generator
from textwrap import dedent
from typing import Final

import httpx2
from fastapi import APIRouter, Depends, HTTPException, Response

from fmu_settings_api.config import HttpHeader
from fmu_settings_api.deps import (
    ProjectSmdaServiceDep,
    SmdaServiceDep,
)
from fmu_settings_api.models import Ok
from fmu_settings_api.models.smda import (
    SmdaField,
    SmdaFieldSearchResult,
    SmdaMasterdataResult,
    SmdaSelectedField,
    SmdaStratColumn,
    SmdaStratigraphicUnitsResult,
    SmdaWellHeadersResult,
)
from fmu_settings_api.v1.responses import (
    GetSessionResponses,
    Responses,
    add_response_example,
    inline_add_response,
)

SmdaUpstreamErrorResponses: Final[Responses] = {
    **inline_add_response(
        400,
        "Invalid parameters are provided to SMDA API",
        [
            {"detail": "At least one SMDA field must be provided"},
            {"detail": "A stratigraphic column identifier must be provided"},
            {"detail": "A field identifier must be provided"},
        ],
    ),
    **inline_add_response(
        404,
        "A requested resource is not found in SMDA",
        [
            {"detail": "Field '{field_name}' not found in SMDA"},
            {"detail": "No fields found for identifiers: {identifiers}"},
        ],
    ),
    **inline_add_response(
        422,
        dedent(
            """
            SMDA returns valid data but it doesn't meet expected criteria,
            or no results are found for a valid query.
            """
        ),
        [
            {"detail": "No fields found for identifiers: {identifiers}"},
            {"detail": "No stratigraphic units found for column: {identifier}"},
            {"detail": "No well headers found for field identifier: {identifier}"},
            {"detail": "No well headers found for field UUID: {uuid}"},
        ],
    ),
    **inline_add_response(
        500,
        dedent(
            """
            SMDA returns a malformed response that doesn't match
            the expected structure.
            """
        ),
        [
            {"detail": "Malformed response from SMDA: no 'data' field present"},
            {"detail": "Malformed response from SMDA: {error_details}"},
        ],
    ),
    **inline_add_response(
        503,
        dedent(
            """
            An API call to SMDA times out or the service is unavailable.
            """
        ),
        [
            {"detail": "SMDA API request timed out. Please try again."},
            {"detail": "SMDA error requesting {url}"},
        ],
    ),
}


def _is_invalid_smda_subscription_key_error(error: httpx2.HTTPStatusError) -> bool:
    """Returns whether an upstream HTTP error indicates an invalid SMDA key."""
    return error.response.status_code == 401 and "invalid subscription key" in str(
        error.response.text
    )


def _add_response_headers(response: Response) -> Generator[None]:
    """Adds headers specific to the /smda route."""
    response.headers[HttpHeader.UPSTREAM_SOURCE_KEY] = HttpHeader.UPSTREAM_SOURCE_SMDA
    yield


router = APIRouter(
    prefix="/smda", tags=["smda"], dependencies=[Depends(_add_response_headers)]
)


@router.get(
    "/health",
    response_model=Ok,
    summary="Checks whether or not the current session is capable of querying SMDA",
    description=dedent(
        """
        A route to check whether the client is capable of querying SMDA APIs
        with their current session. The requirements for querying the SMDA API via
        this API are:

        1. A valid session
        2. A valid SMDA subscription key in the user's .fmu API key configuration
        3. A valid SMDA access token scoped to SMDA's user_impersonation scope

        A successful response from this route indicates that all other routes on the
        SMDA router can be used."""
    ),
    responses={
        **add_response_example(
            GetSessionResponses,
            401,
            {"detail": "The SMDA API subscription key is invalid."},
        ),
        **inline_add_response(
            503,
            "SMDA API is unreachable or returns an error",
            [
                {"detail": "SMDA API request timed out. Please try again later."},
                {
                    "detail": (
                        "Could not connect to SMDA. There may be a network or proxy "
                        "problem. Please try again later."
                    )
                },
                {"detail": "SMDA error requesting {url}"},
            ],
        ),
    },
)
async def get_health(smda_service: SmdaServiceDep) -> Ok:
    """Returns a simple 200 OK if able to query SMDA."""
    try:
        await smda_service.check_health()
        return Ok()
    except httpx2.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=(
                "The SMDA API subscription key is invalid."
                if _is_invalid_smda_subscription_key_error(e)
                else f"SMDA error requesting {e.request.url}"
            ),
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except (httpx2.TimeoutException, TimeoutError) as e:
        raise HTTPException(
            status_code=503,
            detail="SMDA API request timed out. Please try again later.",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except httpx2.ConnectError as e:
        raise HTTPException(
            status_code=503,
            detail=(
                "Could not connect to SMDA. There may be a network or proxy "
                "problem. Please try again later."
            ),
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e


@router.post(
    "/field",
    response_model=SmdaFieldSearchResult,
    summary="Searches for a field identifier in SMDA",
    description=dedent(
        """
        A route to search SMDA for a field (asset) by its named identifier.

        This endpoint applies a projection to the SMDA query so that only the relevant
        data is returned: an identifier known by SMDA, its corresponding UUID, and the
        main country the field belongs to, not a list of countries where the field
        exists. The UUID should be used by other endpoints required the collection of
        data by a field, i.e. this route is a dependency for most other routes.

        The number of results (hits) and number of pages those results span over is also
        returned in the result. This endpoint does not implement pagination. The
        current expectation is that a user would refine their search rather than page
        through different results.
        """
    ),
    responses={
        **GetSessionResponses,
        **inline_add_response(
            500,
            "SMDA returns a malformed response",
            [
                {"detail": "Malformed response from SMDA: no 'data' field present"},
            ],
        ),
        **inline_add_response(
            503,
            "An API call to SMDA times out or fails",
            [
                {"detail": "SMDA API request timed out. Please try again."},
                {"detail": "SMDA error requesting {url}"},
            ],
        ),
    },
)
async def post_field(
    smda_service: SmdaServiceDep, field: SmdaField
) -> SmdaFieldSearchResult:
    """Searches for a field identifier in SMDA."""
    try:
        return await smda_service.search_field(field)
    except httpx2.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=f"SMDA error requesting {e.request.url!r}",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except KeyError as e:
        raise HTTPException(
            status_code=500,
            detail="Malformed response from SMDA: no 'data' field present",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except TimeoutError as e:
        raise HTTPException(
            status_code=503,
            detail="SMDA API request timed out. Please try again.",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e


@router.post(
    "/masterdata",
    response_model=SmdaMasterdataResult,
    summary="Retrieves masterdata for fields to be confirmed in the GUI",
    description=dedent(
        """
        A route to gather prospective SMDA masterdata relevant to FMU.

        This route receives a list of valid field names and returns masterdata that
        pertains to them. The field names should be valid as returned from the
        `smda/field` route. Callers may also provide a field UUID to disambiguate
        fields that share the same identifier. If the first field does not include
        a UUID, the endpoint searches for all provided field identifiers. If the
        first field includes a UUID, the endpoint looks up only that field, even if
        more fields are included in the request.

        The data returned from this endpoint is meant to be confirmed by the user who
        may need to do some additional selection or pruning based upon the model they
        are working from.

        One example of this is changing the coordinate system. A model may use a
        coordinate system different from the one set as the field's default coordinate
        system in SMDA. To match the way this works on SMDA, every coordinate system
        known to SMDA is returned.

        This endpoint does multiple calls to the SMDA API, any of which may possibly
        fail. In any of these calls fails incomplete data will _not_ be returned; that
        is, a successful code with partial data will not be returned.
        """
    ),
    responses={
        **GetSessionResponses,
        **SmdaUpstreamErrorResponses,
    },
)
async def post_masterdata(
    smda_fields: list[SmdaSelectedField],
    smda_service: ProjectSmdaServiceDep,
) -> SmdaMasterdataResult:
    """Queries SMDA masterdata for .fmu project configuration."""
    try:
        return await smda_service.get_masterdata(smda_fields)
    except ValueError as e:
        error_msg = str(e)
        match error_msg:
            case msg if "At least one SMDA field must be provided" in msg:
                status_code = 400
            case msg if "No fields found for identifiers" in msg:
                status_code = 422
            case msg if "not found in SMDA" in msg:
                status_code = 404
            case _:
                status_code = 400
        raise HTTPException(
            status_code=status_code,
            detail=error_msg,
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except httpx2.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=f"SMDA error requesting {e.request.url}",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except KeyError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Malformed response from SMDA: {e}",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except TimeoutError as e:
        raise HTTPException(
            status_code=503,
            detail="SMDA API request timed out. Please try again.",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e


@router.post(
    "/strat_units",
    response_model=SmdaStratigraphicUnitsResult,
    summary="Retrieves stratigraphic units for a stratigraphic column",
    description=dedent(
        """
        A route to gather stratigraphic units from SMDA for a specified
        stratigraphic column.

        This route receives a valid stratigraphic column identifier
        and returns stratigraphic units associated with it. The identifier
        should be obtained from the `stratigraphic_columns` field in the
        `smda/masterdata` response.
        """
    ),
    responses={
        **GetSessionResponses,
        **SmdaUpstreamErrorResponses,
    },
)
async def post_strat_units(
    strat_column: SmdaStratColumn,
    smda_service: ProjectSmdaServiceDep,
) -> SmdaStratigraphicUnitsResult:
    """Queries SMDA stratigraphic units for a specified stratigraphic column."""
    try:
        return await smda_service.get_stratigraphic_units(
            strat_column.strat_column_identifier
        )
    except ValueError as e:
        error_msg = str(e)
        match error_msg:
            case msg if "A stratigraphic column identifier must be provided" in msg:
                status_code = 400
            case msg if "No stratigraphic units found" in msg:
                status_code = 422
            case _:
                status_code = 400
        raise HTTPException(
            status_code=status_code,
            detail=error_msg,
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except httpx2.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=f"SMDA error requesting {e.request.url}",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except KeyError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Malformed response from SMDA: {e}",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except TimeoutError as e:
        raise HTTPException(
            status_code=503,
            detail="SMDA API request timed out. Please try again.",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e


@router.post(
    "/well_headers",
    response_model=SmdaWellHeadersResult,
    summary="Retrieves well headers for a field",
    description=dedent(
        """
        A route to gather well header data from SMDA for a specified field.

        This route receives a selected SMDA field and returns the well header
        attributes needed to identify and map SMDA wellbores against model well
        names. When provided, the field UUID is used to find well headers for the
        selected SMDA field. If no field UUID is provided, the field identifier is
        used instead.
        """
    ),
    responses={
        **GetSessionResponses,
        **SmdaUpstreamErrorResponses,
    },
)
async def post_well_headers(
    field: SmdaSelectedField,
    smda_service: ProjectSmdaServiceDep,
) -> SmdaWellHeadersResult:
    """Queries SMDA well headers for a specified SMDA field."""
    try:
        return await smda_service.get_well_headers(field)
    except ValueError as e:
        error_msg = str(e)
        match error_msg:
            case msg if "A field identifier must be provided" in msg:
                status_code = 400
            case msg if "No well headers found" in msg:
                status_code = 422
            case _:  # pragma: no cover
                status_code = 400
        raise HTTPException(
            status_code=status_code,
            detail=error_msg,
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except httpx2.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=f"SMDA error requesting {e.request.url}",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except KeyError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Malformed response from SMDA: {e}",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
    except TimeoutError as e:
        raise HTTPException(
            status_code=503,
            detail="SMDA API request timed out. Please try again.",
            headers={HttpHeader.UPSTREAM_SOURCE_KEY: HttpHeader.UPSTREAM_SOURCE_SMDA},
        ) from e
