"""Tests the /api/v1/smda routes."""

from collections.abc import AsyncGenerator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx2
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from fmu.datamodels.common.masterdata import (
    CoordinateSystem,
    CountryItem,
    DiscoveryItem,
    StratigraphicColumn,
)
from fmu.settings._drogon import MASTERDATA as DROGON_MASTERDATA

from fmu_settings_api.__main__ import app
from fmu_settings_api.config import HttpHeader
from fmu_settings_api.deps.smda import get_project_smda_service, get_smda_service
from fmu_settings_api.models.smda import (
    SmdaFieldSearchResult,
    SmdaFieldUUID,
    SmdaSelectedField,
    SmdaWellHeadersResult,
)

ROUTE = "/api/v1/smda"


@pytest.fixture
async def mock_SmdaAPI_get() -> AsyncGenerator[AsyncMock]:
    """Mocks the get() method on SmdaAPI."""
    with patch("fmu_settings_api.deps.SmdaAPI.get", new_callable=AsyncMock) as get_mock:
        yield get_mock


@pytest.fixture
async def mock_SmdaAPI_post() -> AsyncGenerator[AsyncMock]:
    """Mocks the post() method on SmdaAPI."""
    with patch(
        "fmu_settings_api.deps.SmdaAPI.post", new_callable=AsyncMock
    ) as post_mock:
        yield post_mock


def test_get_health(client_with_session: TestClient, session_tmp_path: Path) -> None:
    """Test 401 returns when the user has no SMDA API key set in their configuration."""
    response = client_with_session.get(f"{ROUTE}/health")
    assert response.status_code == status.HTTP_401_UNAUTHORIZED, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "User SMDA API key is not configured"


def test_get_health_has_user_api_key(
    client_with_session: TestClient, session_tmp_path: Path
) -> None:
    """Test 401 returns when an API key exists but an SMDA access token is not set."""
    response = client_with_session.patch(
        "/api/v1/user/api_key",
        json={
            "id": "smda_subscription",
            "key": "secret",
        },
    )
    assert response.status_code == status.HTTP_200_OK, response.json()

    response = client_with_session.get(f"{ROUTE}/health")
    assert response.status_code == status.HTTP_401_UNAUTHORIZED, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "SMDA access token is not set"


async def test_get_health_has_user_api_key_and_access_token(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_get: AsyncMock,
) -> None:
    """Test 200 returns when an API key and SMDA access token are set."""
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = httpx2.codes.OK
    mock_response.json.return_value = {"status": "ok"}

    mock_SmdaAPI_get.return_value = mock_response

    response = client_with_smda_session.get(f"{ROUTE}/health")
    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["status"] == "ok"


async def test_get_health_request_failure_raises_exception(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_get: AsyncMock,
) -> None:
    """Tests the request to SMDA failing as a 500 error."""
    mock_request = MagicMock(spec=httpx2.Request)
    mock_request.url = "https://smda"
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 401
    mock_SmdaAPI_get.side_effect = httpx2.HTTPStatusError(
        "401 Client Error: Access Denied",
        request=mock_request,
        response=mock_response,
    )

    response = client_with_smda_session.get(f"{ROUTE}/health")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "SMDA error requesting https://smda"


async def test_get_health_invalid_subscription_key(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_get: AsyncMock,
) -> None:
    """Tests invalid SMDA subscription keys return a clear 401 detail."""
    mock_request = MagicMock(spec=httpx2.Request)
    mock_request.url = "https://smda"
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 401
    mock_response.text = "Access denied due to invalid subscription key."
    mock_SmdaAPI_get.side_effect = httpx2.HTTPStatusError(
        "401 Client Error: Access Denied",
        request=mock_request,
        response=mock_response,
    )

    response = client_with_smda_session.get(f"{ROUTE}/health")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "The SMDA API subscription key is invalid."


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (
            httpx2.ConnectTimeout("Connection timed out"),
            "SMDA API request timed out. Please try again later.",
        ),
        (
            httpx2.ReadTimeout("Response timed out"),
            "SMDA API request timed out. Please try again later.",
        ),
        (
            TimeoutError("Operation timed out"),
            "SMDA API request timed out. Please try again later.",
        ),
        (
            httpx2.ConnectError("Connection failed"),
            "Could not connect to SMDA. There may be a network or proxy "
            "problem. Please try again later.",
        ),
    ],
)
async def test_get_health_transport_failure_returns_503(
    client_with_smda_session: TestClient,
    error: Exception,
    detail: str,
) -> None:
    """Tests that transport failures return a clear 503 response."""
    smda_service = MagicMock()
    smda_service.check_health = AsyncMock(side_effect=error)
    app.dependency_overrides[get_smda_service] = lambda: smda_service

    response = client_with_smda_session.get(f"{ROUTE}/health")

    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == detail
    smda_service.check_health.assert_awaited_once_with()


async def test_post_field_succeeds_with_one(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests that posting a valid search returns a valid result."""
    uuid = uuid4()
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "data": {
            "hits": 1,
            "pages": 1,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": "TROLL",
                    "uuid": str(uuid),
                }
            ],
        }
    }

    mock_SmdaAPI_post.return_value = mock_response

    response = client_with_smda_session.post(
        f"{ROUTE}/field", json={"identifier": "TROLL"}
    )
    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert SmdaFieldSearchResult.model_validate(
        response.json()
    ) == SmdaFieldSearchResult(
        hits=1,
        pages=1,
        results=[
            SmdaFieldUUID(identifier="TROLL", uuid=uuid, country="Norway"),
        ],
    )


async def test_post_field_succeeds_with_none(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests that posting a valid but non-existent search returns an empty result."""
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "data": {
            "hits": 0,
            "pages": 0,
            "results": [],
        }
    }

    mock_SmdaAPI_post.return_value = mock_response

    response = client_with_smda_session.post(
        f"{ROUTE}/field", json={"identifier": "NONEXISTENT"}
    )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert SmdaFieldSearchResult.model_validate(
        response.json()
    ) == SmdaFieldSearchResult(
        hits=0,
        pages=0,
        results=[],
    )


async def test_post_field_drogon_uses_drogon_data(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests that Drogon field searches do not call SMDA and use Drogon data."""
    response = client_with_smda_session.post(
        f"{ROUTE}/field", json={"identifier": "Drogon"}
    )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert response.json() == {
        "hits": 1,
        "pages": 1,
        "results": [
            {
                "identifier": "DROGON",
                "uuid": "00000000-0000-0000-0000-000000000000",
                "country": "Norway",
            }
        ],
    }
    mock_SmdaAPI_post.assert_not_awaited()


@pytest.mark.parametrize(
    ("identifier", "smda_identifier"),
    [
        ("D*", "DRAKE"),
        ("DRO*", "DROSHKY"),
    ],
)
async def test_post_field_drogon_wildcard_adds_drogon_to_smda_results(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
    identifier: str,
    smda_identifier: str,
) -> None:
    """Tests that Drogon wildcard searches keep SMDA results."""
    uuid = uuid4()
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "data": {
            "hits": 1,
            "pages": 1,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": smda_identifier,
                    "uuid": str(uuid),
                }
            ],
        }
    }
    mock_SmdaAPI_post.return_value = mock_response

    response = client_with_smda_session.post(
        f"{ROUTE}/field", json={"identifier": identifier}
    )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert response.json() == {
        "hits": 2,
        "pages": 1,
        "results": [
            {
                "identifier": smda_identifier,
                "uuid": str(uuid),
                "country": "Norway",
            },
            {
                "identifier": "DROGON",
                "uuid": "00000000-0000-0000-0000-000000000000",
                "country": "Norway",
            },
        ],
    }
    mock_SmdaAPI_post.assert_awaited_once()


async def test_post_field_with_no_identifier_raises(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests that posting an empty field identifier is valid but returns no data."""
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "data": {
            "hits": 0,
            "pages": 0,
            "results": [],
        }
    }

    mock_SmdaAPI_post.return_value = mock_response
    response = client_with_smda_session.post(f"{ROUTE}/field", json={"identifier": ""})

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert SmdaFieldSearchResult.model_validate(
        response.json()
    ) == SmdaFieldSearchResult(
        hits=0,
        pages=0,
        results=[],
    )


async def test_post_field_has_bad_response_raises(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests that posting a valid response with an invalid response from SMDA fails."""
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {}

    mock_SmdaAPI_post.return_value = mock_response
    response = client_with_smda_session.post(f"{ROUTE}/field", json={"identifier": ""})

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR, (
        response.json()
    )
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert (
        response.json()["detail"]
        == "Malformed response from SMDA: no 'data' field present"
    )


async def test_post_field_with_no_json_fails(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests that posting without json causes Pydantic validation errors."""
    response = client_with_smda_session.post(f"{ROUTE}/field")

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, (
        response.json()
    )
    assert response.json()["detail"] == [
        {
            "input": None,
            "loc": ["body"],
            "msg": "Field required",
            "type": "missing",
        }
    ]


async def test_post_masterdata_success(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests successful post to masterdata."""
    mock_field_response = MagicMock(spec=httpx2.Response)
    mock_field_response.status_code = 200
    mock_field_response.json.return_value = {
        "data": {
            "hits": 1,
            "pages": 1,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": "TROLL",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32637",
                    "uuid": uuid4(),
                }
            ],
        }
    }

    with (
        patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_coordinate_systems",
            new_callable=AsyncMock,
        ) as mock_get_coordinate_systems,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_countries",
            new_callable=AsyncMock,
        ) as mock_get_countries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_discoveries",
            new_callable=AsyncMock,
        ) as mock_get_discoveries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_strat_column_areas",
            new_callable=AsyncMock,
        ) as mock_get_strat_column_areas,
    ):
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_field_response
        mock_smda_class.return_value = mock_smda_instance

        mock_get_coordinate_systems.return_value = [
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32637",
                uuid=uuid4(),
            ),
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32638",
                uuid=uuid4(),
            ),
        ]
        mock_get_countries.return_value = [
            CountryItem(identifier="Norway", uuid=uuid4())
        ]
        mock_get_discoveries.return_value = [
            DiscoveryItem(short_identifier="Drogon West", uuid=uuid4()),
            DiscoveryItem(short_identifier="Drogon East", uuid=uuid4()),
        ]
        mock_get_strat_column_areas.return_value = [
            StratigraphicColumn(identifier="LITHO_DROGON", uuid=uuid4()),
            StratigraphicColumn(identifier="LITHO_VISERION", uuid=uuid4()),
        ]
        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata", json=[{"identifier": "TROLL"}]
        )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    response_data = response.json()
    assert len(response_data["field"]) == 1
    assert response_data["field"][0]["identifier"] == "TROLL"
    assert (
        response_data["field_coordinate_system"]["identifier"]
        == "ST_WGS84_UTM37N_P32637"
    )

    mock_smda_instance.field.assert_called_once_with(
        ["TROLL"],
        columns=[
            "country_identifier",
            "identifier",
            "projected_coordinate_system",
            "uuid",
        ],
    )


async def test_post_masterdata_uses_selected_field_uuid_for_lookup(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests that masterdata requests use the selected field uuid for lookup."""
    selected_uuid = uuid4()
    mock_identifier_field_response = MagicMock(spec=httpx2.Response)
    mock_identifier_field_response.status_code = 200
    mock_identifier_field_response.json.return_value = {
        "data": {
            "hits": 1,
            "pages": 1,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": "TROLL",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32637",
                    "uuid": selected_uuid,
                },
            ],
        }
    }

    with (
        patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_coordinate_systems",
            new_callable=AsyncMock,
        ) as mock_get_coordinate_systems,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_countries",
            new_callable=AsyncMock,
        ) as mock_get_countries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_discoveries",
            new_callable=AsyncMock,
        ) as mock_get_discoveries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_strat_column_areas",
            new_callable=AsyncMock,
        ) as mock_get_strat_column_areas,
    ):
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_identifier_field_response
        mock_smda_class.return_value = mock_smda_instance

        mock_get_coordinate_systems.return_value = [
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32637",
                uuid=uuid4(),
            ),
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32638",
                uuid=uuid4(),
            ),
        ]
        mock_get_countries.return_value = [
            CountryItem(identifier="Norway", uuid=uuid4())
        ]
        mock_get_discoveries.return_value = []
        mock_get_strat_column_areas.return_value = []
        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata",
            json=[{"identifier": "TROLL", "uuid": str(selected_uuid)}],
        )

    assert response.status_code == status.HTTP_200_OK, response.json()
    response_data = response.json()
    assert len(response_data["field"]) == 1
    assert str(response_data["field"][0]["uuid"]) == str(selected_uuid)
    assert response_data["country"][0]["identifier"] == "Norway"

    mock_smda_instance.field.assert_called_once_with(
        field_uuid=selected_uuid,
        columns=[
            "country_identifier",
            "identifier",
            "projected_coordinate_system",
            "uuid",
        ],
    )


@pytest.mark.parametrize(
    "field",
    [
        {"identifier": "Drogon"},
        {
            "identifier": "any field but with Drogon uuid",
            "uuid": DROGON_MASTERDATA["smda"]["field"][0]["uuid"],
        },
    ],
)
async def test_post_masterdata_drogon_uses_drogon_data(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
    field: dict[str, str],
) -> None:
    """Tests that Drogon masterdata requests do not call SMDA and use Drogon data."""
    response = client_with_smda_session.post(f"{ROUTE}/masterdata", json=[field])

    assert response.status_code == status.HTTP_200_OK, response.json()
    response_data = response.json()
    assert response_data["field"] == DROGON_MASTERDATA["smda"]["field"]
    assert response_data["country"] == DROGON_MASTERDATA["smda"]["country"]
    assert (
        response_data["field_coordinate_system"]
        == DROGON_MASTERDATA["smda"]["coordinate_system"]
    )
    mock_SmdaAPI_post.assert_not_awaited()


async def test_post_masterdata_missing_coordinate_system(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests error when field coordinate system is not found."""
    mock_field_response = MagicMock(spec=httpx2.Response)
    mock_field_response.status_code = 200
    mock_field_response.json.return_value = {
        "data": {
            "hits": 0,
            "pages": 0,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": "TROLL",
                    "projected_coordinate_system": "UNKNOWN_CRS",
                    "uuid": uuid4(),
                }
            ],
        }
    }

    with (
        patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_coordinate_systems",
            new_callable=AsyncMock,
        ) as mock_get_coordinate_systems,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_countries",
            new_callable=AsyncMock,
        ) as mock_get_countries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_discoveries",
            new_callable=AsyncMock,
        ) as mock_get_discoveries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_strat_column_areas",
            new_callable=AsyncMock,
        ) as mock_get_strat_column_areas,
    ):
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_field_response
        mock_smda_class.return_value = mock_smda_instance

        # Coordinate systems do not contain field's coordinate system
        mock_get_coordinate_systems.return_value = [
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32637",
                uuid=uuid4(),
            ),
        ]

        mock_get_countries.return_value = []
        mock_get_discoveries.return_value = []
        mock_get_strat_column_areas.return_value = []
        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata", json=[{"identifier": "TROLL"}]
        )

    assert response.status_code == status.HTTP_404_NOT_FOUND, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    expected_msg = (
        "Coordinate system 'UNKNOWN_CRS' referenced by field 'TROLL' not found in SMDA."
    )
    assert expected_msg in response.json()["detail"]


async def test_post_masterdata_malformed_response(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests error handling for malformed SMDA response."""
    mock_field_response = MagicMock(spec=httpx2.Response)
    mock_field_response.status_code = 200
    mock_field_response.json.return_value = {
        "malformed": "response",
    }

    with patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class:
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_field_response
        mock_smda_class.return_value = mock_smda_instance

        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata", json=[{"identifier": "TROLL"}]
        )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR, (
        response.json()
    )
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "Malformed response from SMDA" in response.json()["detail"]


async def test_post_masterdata_multiple_fields(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests posting multiple fields with duplicate removal."""
    mock_field_response = MagicMock(spec=httpx2.Response)
    mock_field_response.status_code = 200
    mock_field_response.json.return_value = {
        "data": {
            "hits": 2,
            "pages": 1,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": "DROGON",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32637",
                    "uuid": uuid4(),
                },
                {
                    "country_identifier": "Norway",
                    "identifier": "VISERION",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32637",
                    "uuid": uuid4(),
                },
            ],
        }
    }

    with (
        patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_coordinate_systems",
            new_callable=AsyncMock,
        ) as mock_get_coordinate_systems,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_countries",
            new_callable=AsyncMock,
        ) as mock_get_countries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_discoveries",
            new_callable=AsyncMock,
        ) as mock_get_discoveries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_strat_column_areas",
            new_callable=AsyncMock,
        ) as mock_get_strat_column_areas,
    ):
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_field_response
        mock_smda_class.return_value = mock_smda_instance

        mock_get_coordinate_systems.return_value = [
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32637",
                uuid=uuid4(),
            ),
        ]
        mock_get_countries.return_value = [
            CountryItem(identifier="Norway", uuid=uuid4())
        ]
        mock_get_discoveries.return_value = []
        mock_get_strat_column_areas.return_value = []
        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata",
            json=[
                {"identifier": "DROGON"},
                {"identifier": "VISERION"},
                {"identifier": "DROGON"},
            ],
        )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    response_data = response.json()
    assert len(response_data["field"]) == 2  # noqa: PLR2004

    mock_smda_instance.field.assert_called_once_with(
        ["DROGON", "VISERION"],
        columns=[
            "country_identifier",
            "identifier",
            "projected_coordinate_system",
            "uuid",
        ],
    )


async def test_post_masterdata_multiple_fields_different_crs(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests that field coordinate systems are placed at the top of the list."""
    field_uuid_1 = uuid4()
    field_uuid_2 = uuid4()
    crs_uuid_1 = uuid4()
    crs_uuid_2 = uuid4()
    crs_uuid_3 = uuid4()

    mock_field_response = MagicMock(spec=httpx2.Response)
    mock_field_response.status_code = 200
    mock_field_response.json.return_value = {
        "data": {
            "hits": 2,
            "pages": 1,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": "DROGON",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32637",
                    "uuid": field_uuid_1,
                },
                {
                    "country_identifier": "Norway",
                    "identifier": "VISERION",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32638",
                    "uuid": field_uuid_2,
                },
            ],
        }
    }

    with (
        patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_coordinate_systems",
            new_callable=AsyncMock,
        ) as mock_get_coordinate_systems,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_countries",
            new_callable=AsyncMock,
        ) as mock_get_countries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_discoveries",
            new_callable=AsyncMock,
        ) as mock_get_discoveries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_strat_column_areas",
            new_callable=AsyncMock,
        ) as mock_get_strat_column_areas,
    ):
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_field_response
        mock_smda_class.return_value = mock_smda_instance

        mock_get_coordinate_systems.return_value = [
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32639",  # Not used by fields
                uuid=crs_uuid_3,
            ),
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32637",  # DROGON's CRS
                uuid=crs_uuid_1,
            ),
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32638",  # VISERION's CRS
                uuid=crs_uuid_2,
            ),
        ]
        mock_get_countries.return_value = [
            CountryItem(identifier="Norway", uuid=uuid4())
        ]
        mock_get_discoveries.return_value = []
        mock_get_strat_column_areas.return_value = []
        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata",
            json=[
                {"identifier": "DROGON"},
                {"identifier": "VISERION"},
            ],
        )

    assert response.status_code == status.HTTP_200_OK, response.json()
    response_data = response.json()

    assert (
        response_data["field_coordinate_system"]["identifier"]
        == "ST_WGS84_UTM37N_P32637"
    )
    assert str(response_data["field_coordinate_system"]["uuid"]) == str(crs_uuid_1)

    coordinate_systems = response_data["coordinate_systems"]
    assert len(coordinate_systems) == 3  # noqa: PLR2004

    assert coordinate_systems[0]["identifier"] == "ST_WGS84_UTM37N_P32637"
    assert str(coordinate_systems[0]["uuid"]) == str(crs_uuid_1)

    assert coordinate_systems[1]["identifier"] == "ST_WGS84_UTM37N_P32638"
    assert str(coordinate_systems[1]["uuid"]) == str(crs_uuid_2)

    assert coordinate_systems[2]["identifier"] == "ST_WGS84_UTM37N_P32639"
    assert str(coordinate_systems[2]["uuid"]) == str(crs_uuid_3)


async def test_post_masterdata_duplicate_field_crs(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests that duplicate field coordinate systems appear only once at top."""
    field_uuid_1 = uuid4()
    field_uuid_2 = uuid4()
    crs_uuid_1 = uuid4()
    crs_uuid_2 = uuid4()

    mock_field_response = MagicMock(spec=httpx2.Response)
    mock_field_response.status_code = 200
    mock_field_response.json.return_value = {
        "data": {
            "hits": 2,
            "pages": 1,
            "results": [
                {
                    "country_identifier": "Norway",
                    "identifier": "DROGON",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32637",
                    "uuid": field_uuid_1,
                },
                {
                    "country_identifier": "Norway",
                    "identifier": "VISERION",
                    "projected_coordinate_system": "ST_WGS84_UTM37N_P32637",  # Same CRS
                    "uuid": field_uuid_2,
                },
            ],
        }
    }

    with (
        patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_coordinate_systems",
            new_callable=AsyncMock,
        ) as mock_get_coordinate_systems,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_countries",
            new_callable=AsyncMock,
        ) as mock_get_countries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_discoveries",
            new_callable=AsyncMock,
        ) as mock_get_discoveries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_strat_column_areas",
            new_callable=AsyncMock,
        ) as mock_get_strat_column_areas,
    ):
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_field_response
        mock_smda_class.return_value = mock_smda_instance

        mock_get_coordinate_systems.return_value = [
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32637",
                uuid=crs_uuid_1,
            ),
            CoordinateSystem(
                identifier="ST_WGS84_UTM37N_P32639",
                uuid=crs_uuid_2,
            ),
        ]
        mock_get_countries.return_value = [
            CountryItem(identifier="Norway", uuid=uuid4())
        ]
        mock_get_discoveries.return_value = []
        mock_get_strat_column_areas.return_value = []
        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata",
            json=[
                {"identifier": "DROGON"},
                {"identifier": "VISERION"},
            ],
        )

    assert response.status_code == status.HTTP_200_OK, response.json()
    response_data = response.json()

    coordinate_systems = response_data["coordinate_systems"]
    assert len(coordinate_systems) == 2  # noqa: PLR2004

    assert coordinate_systems[0]["identifier"] == "ST_WGS84_UTM37N_P32637"

    assert coordinate_systems[1]["identifier"] == "ST_WGS84_UTM37N_P32639"

    field_crs_count = sum(
        1 for crs in coordinate_systems if crs["identifier"] == "ST_WGS84_UTM37N_P32637"
    )
    assert field_crs_count == 1


async def test_post_masterdata_empty_field_list(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests when a post with no fields is sent."""
    mock_field_response = MagicMock(spec=httpx2.Response)
    mock_field_response.status_code = 200
    mock_field_response.json.return_value = {
        "data": {
            "hits": 0,
            "pages": 0,
            "results": [],
        }
    }

    with (
        patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_coordinate_systems",
            new_callable=AsyncMock,
        ) as mock_get_coordinate_systems,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_countries",
            new_callable=AsyncMock,
        ) as mock_get_countries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_discoveries",
            new_callable=AsyncMock,
        ) as mock_get_discoveries,
        patch(
            "fmu_settings_api.services.smda.SmdaService._get_strat_column_areas",
            new_callable=AsyncMock,
        ) as mock_get_strat_column_areas,
    ):
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.return_value = mock_field_response
        mock_smda_class.return_value = mock_smda_instance

        mock_get_coordinate_systems.return_value = []
        mock_get_countries.return_value = []
        mock_get_discoveries.return_value = []
        mock_get_strat_column_areas.return_value = []
        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata",
            json=[],
        )

    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.json()


async def test_post_masterdata_request_fails(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests when a post when the fields initial request fails."""
    mock_request = MagicMock(spec=httpx2.Request)
    mock_request.url = "https://smda"
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 401
    mock_SmdaAPI_post.side_effect = httpx2.HTTPStatusError(
        "401 Client Error: Access Denied",
        request=mock_request,
        response=mock_response,
    )

    response = client_with_smda_session.post(
        f"{ROUTE}/masterdata",
        json=[{"identifier": "TROLL"}],
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "SMDA error requesting https://smda"


async def test_post_masterdata_request_timeout(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests when a post request to SMDA times out."""
    with patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class:
        mock_smda_instance = AsyncMock()
        mock_smda_instance.field.side_effect = TimeoutError("Request timed out")
        mock_smda_class.return_value = mock_smda_instance

        response = client_with_smda_session.post(
            f"{ROUTE}/masterdata",
            json=[{"identifier": "TROLL"}],
        )

    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "SMDA API request timed out. Please try again."


async def test_post_strat_units_success(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests successful post to strat_units with valid identifier."""
    strat_unit_uuid = uuid4()
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "data": {
            "results": [
                {
                    "identifier": "VIKING GP.",
                    "uuid": str(strat_unit_uuid),
                    "strat_unit_type": "group",
                    "strat_unit_level": 2,
                    "top": "VIKING GP. Top",
                    "base": "VIKING GP. Base",
                    "top_age": 2.58,
                    "base_age": 5.33,
                    "strat_unit_parent": None,
                    "strat_column_type": "lithostratigraphy",
                    "color_html": "#FFD700",
                    "color_r": 255,
                    "color_g": 215,
                    "color_b": 0,
                }
            ]
        }
    }

    mock_SmdaAPI_post.return_value = mock_response

    response = client_with_smda_session.post(
        f"{ROUTE}/strat_units",
        json={"strat_column_identifier": "LITHO_DROGON"},
    )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    response_data = response.json()
    assert len(response_data["stratigraphic_units"]) == 1
    assert response_data["stratigraphic_units"][0]["identifier"] == "VIKING GP."
    assert response_data["stratigraphic_units"][0]["strat_unit_type"] == "group"


async def test_post_strat_units_drogon_uses_drogon_data(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests that Drogon stratigraphic units do not call SMDA and use Drogon data."""
    response = client_with_smda_session.post(
        f"{ROUTE}/strat_units",
        json={"strat_column_identifier": "DROGON_HAS_NO_STRATCOLUMN"},
    )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert [unit["identifier"] for unit in response.json()["stratigraphic_units"]] == [
        "Valysar Fm.",
        "VOLANTIS GP.",
        "Therys Fm.",
        "Volon Fm.",
    ]
    mock_SmdaAPI_post.assert_not_awaited()


async def test_post_strat_units_empty_results(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests error when no stratigraphic units found for identifier."""
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {"data": {"results": []}}

    mock_SmdaAPI_post.return_value = mock_response

    response = client_with_smda_session.post(
        f"{ROUTE}/strat_units",
        json={"strat_column_identifier": "NONEXISTENT"},
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, (
        response.json()
    )
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "No stratigraphic units found" in response.json()["detail"]


async def test_post_strat_units_empty_identifier(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests 400 error when empty identifier is provided."""
    response = client_with_smda_session.post(
        f"{ROUTE}/strat_units",
        json={"strat_column_identifier": ""},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "must be provided" in response.json()["detail"]


async def test_post_strat_units_malformed_response(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests error handling for malformed SMDA response."""
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {"malformed": "response"}

    mock_SmdaAPI_post.return_value = mock_response

    response = client_with_smda_session.post(
        f"{ROUTE}/strat_units",
        json={"strat_column_identifier": "LITHO_DROGON"},
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR, (
        response.json()
    )
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "Malformed response from SMDA" in response.json()["detail"]


async def test_post_strat_units_request_timeout(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests when a post request to SMDA times out."""
    with patch("fmu_settings_api.deps.smda.SmdaAPI") as mock_smda_class:
        mock_smda_instance = AsyncMock()
        mock_smda_instance.strat_units.side_effect = TimeoutError("Request timed out")
        mock_smda_class.return_value = mock_smda_instance

        response = client_with_smda_session.post(
            f"{ROUTE}/strat_units",
            json={"strat_column_identifier": "LITHO_DROGON"},
        )

    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "SMDA API request timed out. Please try again."


async def test_post_strat_units_http_error(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
    mock_SmdaAPI_post: AsyncMock,
) -> None:
    """Tests when SMDA returns HTTP error."""
    mock_request = MagicMock(spec=httpx2.Request)
    mock_request.url = "https://smda/strat-units"
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 401
    mock_SmdaAPI_post.side_effect = httpx2.HTTPStatusError(
        "401 Client Error: Access Denied",
        request=mock_request,
        response=mock_response,
    )

    response = client_with_smda_session.post(
        f"{ROUTE}/strat_units",
        json={"strat_column_identifier": "LITHO_DROGON"},
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "SMDA error requesting" in response.json()["detail"]


async def test_post_well_headers_success(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests successful post to well_headers with a selected field."""
    field_uuid = uuid4()
    smda_service = MagicMock()
    smda_service.get_well_headers = AsyncMock(
        return_value=SmdaWellHeadersResult(well_headers=[])
    )
    app.dependency_overrides[get_project_smda_service] = lambda: smda_service

    response = client_with_smda_session.post(
        f"{ROUTE}/well_headers",
        json={"identifier": "TROLL", "uuid": str(field_uuid)},
    )

    assert response.status_code == status.HTTP_200_OK, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json() == {"well_headers": []}
    smda_service.get_well_headers.assert_awaited_once_with(
        SmdaSelectedField(identifier="TROLL", uuid=field_uuid)
    )


async def test_post_well_headers_empty_results(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests error when no well headers are found for a field identifier."""
    smda_service = MagicMock()
    smda_service.get_well_headers = AsyncMock(
        side_effect=ValueError("No well headers found for field identifier: TROLL")
    )
    app.dependency_overrides[get_project_smda_service] = lambda: smda_service

    response = client_with_smda_session.post(
        f"{ROUTE}/well_headers",
        json={"identifier": "TROLL"},
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, (
        response.json()
    )
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "No well headers found" in response.json()["detail"]
    smda_service.get_well_headers.assert_awaited_once_with(
        SmdaSelectedField(identifier="TROLL")
    )


async def test_post_well_headers_drogon_identifier_calls_service(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests posting Drogon calls the well header service with Drogon."""
    smda_service = MagicMock()
    smda_service.get_well_headers = AsyncMock(
        return_value=SmdaWellHeadersResult(well_headers=[])
    )
    app.dependency_overrides[get_project_smda_service] = lambda: smda_service

    response = client_with_smda_session.post(
        f"{ROUTE}/well_headers",
        json={"identifier": "Drogon"},
    )

    assert response.status_code == status.HTTP_200_OK, response.json()
    smda_service.get_well_headers.assert_awaited_once_with(
        SmdaSelectedField(identifier="Drogon")
    )


async def test_post_well_headers_empty_identifier(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests 400 error when empty field identifier is provided."""
    smda_service = MagicMock()
    smda_service.get_well_headers = AsyncMock(
        side_effect=ValueError("A field identifier must be provided")
    )
    app.dependency_overrides[get_project_smda_service] = lambda: smda_service

    response = client_with_smda_session.post(
        f"{ROUTE}/well_headers",
        json={"identifier": ""},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "must be provided" in response.json()["detail"]
    smda_service.get_well_headers.assert_awaited_once_with(
        SmdaSelectedField(identifier="")
    )


async def test_post_well_headers_malformed_response(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests error handling for malformed SMDA well header response."""
    smda_service = MagicMock()
    smda_service.get_well_headers = AsyncMock(side_effect=KeyError("data"))
    app.dependency_overrides[get_project_smda_service] = lambda: smda_service

    response = client_with_smda_session.post(
        f"{ROUTE}/well_headers",
        json={"identifier": "TROLL"},
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR, (
        response.json()
    )
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "Malformed response from SMDA" in response.json()["detail"]
    smda_service.get_well_headers.assert_awaited_once_with(
        SmdaSelectedField(identifier="TROLL")
    )


async def test_post_well_headers_request_timeout(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests when a well header request to SMDA times out."""
    smda_service = MagicMock()
    smda_service.get_well_headers = AsyncMock(
        side_effect=TimeoutError("Request timed out")
    )
    app.dependency_overrides[get_project_smda_service] = lambda: smda_service

    response = client_with_smda_session.post(
        f"{ROUTE}/well_headers",
        json={"identifier": "TROLL"},
    )

    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert response.json()["detail"] == "SMDA API request timed out. Please try again."
    smda_service.get_well_headers.assert_awaited_once_with(
        SmdaSelectedField(identifier="TROLL")
    )


async def test_post_well_headers_http_error(
    client_with_smda_session: TestClient,
    session_tmp_path: Path,
) -> None:
    """Tests when SMDA returns HTTP error for well headers."""
    mock_request = MagicMock(spec=httpx2.Request)
    mock_request.url = "https://smda/wellheaders"
    mock_response = MagicMock(spec=httpx2.Response)
    mock_response.status_code = 401
    smda_service = MagicMock()
    smda_service.get_well_headers = AsyncMock(
        side_effect=httpx2.HTTPStatusError(
            "401 Client Error: Access Denied",
            request=mock_request,
            response=mock_response,
        )
    )
    app.dependency_overrides[get_project_smda_service] = lambda: smda_service

    response = client_with_smda_session.post(
        f"{ROUTE}/well_headers",
        json={"identifier": "TROLL"},
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED, response.json()
    assert (
        response.headers[HttpHeader.UPSTREAM_SOURCE_KEY]
        == HttpHeader.UPSTREAM_SOURCE_SMDA
    )
    assert "SMDA error requesting" in response.json()["detail"]
    smda_service.get_well_headers.assert_awaited_once_with(
        SmdaSelectedField(identifier="TROLL")
    )
