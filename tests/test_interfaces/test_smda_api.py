"""Tests the SMDA API interface."""

from collections.abc import Awaitable, Callable, Generator
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID

import httpx2
import pytest

from fmu_settings_api.config import HttpHeader
from fmu_settings_api.interfaces.smda_api import SmdaAPI, SmdaRoutes

BASE_URL = "https://sumo.example.test/api/v1"
HEADERS = {HttpHeader.AUTHORIZATION_KEY: "Bearer token"}
FIELD_UUID = UUID("c8da9f15-f7d9-4d47-a2a3-60e34e9d15d7")


@pytest.fixture
def mock_httpx_get() -> Generator[MagicMock]:
    """Mocks the GET request made by SmdaAPI."""
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    with patch(
        "fmu_settings_api.interfaces.smda_api.httpx2.AsyncClient.get",
        return_value=mock_response,
    ) as get:
        yield get


async def test_smda_get(mock_httpx_get: MagicMock) -> None:
    """Tests the GET method queries Sumo with the user's Sumo access token."""
    api = SmdaAPI(f"{BASE_URL}/", "token")
    res = await api.get(SmdaRoutes.HEALTH)

    mock_httpx_get.assert_called_with(
        f"{BASE_URL}/{SmdaRoutes.HEALTH}", headers=HEADERS, params=None
    )
    res.raise_for_status.assert_called_once()  # type: ignore


async def test_smda_health_ok(mock_httpx_get: MagicMock) -> None:
    """Tests health returns True when status is OK."""
    api = SmdaAPI(BASE_URL, "token")
    mock_httpx_get.return_value.status_code = httpx2.codes.OK

    res = await api.health()

    assert res is True
    mock_httpx_get.assert_called_with(
        f"{BASE_URL}/{SmdaRoutes.HEALTH}", headers=HEADERS, params=None
    )


@pytest.mark.parametrize(
    ("search", "route", "params"),
    [
        (
            lambda api: api.field(["FIELD_A"]),
            SmdaRoutes.FIELDS,
            {"$select": "identifier,uuid", "identifier": ["FIELD_A"]},
        ),
        (
            lambda api: api.field(field_uuid=FIELD_UUID),
            SmdaRoutes.FIELDS,
            {"$select": "identifier,uuid", "uuid": str(FIELD_UUID)},
        ),
        (
            lambda api: api.discovery(["FIELD_A"]),
            SmdaRoutes.DISCOVERIES,
            {"$select": "identifier,uuid", "field_identifier": ["FIELD_A"]},
        ),
        (
            lambda api: api.well_headers(["FIELD_A"]),
            SmdaRoutes.WELL_HEADERS,
            {"$select": "identifier,uuid", "field_identifier": ["FIELD_A"]},
        ),
        (
            lambda api: api.well_headers(
                ["FIELD_A"], columns=["unique_well_identifier"]
            ),
            SmdaRoutes.WELL_HEADERS,
            {"$select": "unique_well_identifier", "field_identifier": ["FIELD_A"]},
        ),
        (
            lambda api: api.well_headers(field_uuid=FIELD_UUID),
            SmdaRoutes.WELL_HEADERS,
            {"$select": "identifier,uuid", "field_uuid": str(FIELD_UUID)},
        ),
        (
            lambda api: api.strat_column_areas(["FIELD_A"]),
            SmdaRoutes.STRAT_COLUMN_AREAS,
            {
                "$select": "identifier,uuid",
                "strat_area_identifier": ["FIELD_A"],
                "strat_column_status": "official",
            },
        ),
        (
            lambda api: api.strat_units("LITHO_DROGON"),
            SmdaRoutes.STRAT_UNITS,
            {
                "$select": "identifier,uuid",
                "strat_column_identifier": "LITHO_DROGON",
                "$sort": "strat_unit_level,top_age",
            },
        ),
        (
            lambda api: api.strat_units(
                "LITHO_DROGON", columns=["identifier", "uuid", "strat_unit_type"]
            ),
            SmdaRoutes.STRAT_UNITS,
            {
                "$select": "identifier,uuid,strat_unit_type",
                "strat_column_identifier": "LITHO_DROGON",
                "$sort": "strat_unit_level,top_age",
            },
        ),
        (
            lambda api: api.coordinate_system(
                crs_identifier=["EPSG:4326", "EPSG:25832"],
                columns=["identifier", "uuid", "name"],
            ),
            SmdaRoutes.COORDINATE_SYSTEMS,
            {
                "$select": "identifier,uuid,name",
                "identifier": ["EPSG:4326", "EPSG:25832"],
            },
        ),
        (
            lambda api: api.coordinate_system(),
            SmdaRoutes.COORDINATE_SYSTEMS,
            {"$select": "identifier,uuid"},
        ),
        (
            lambda api: api.surface("VIKING GP. Top"),
            SmdaRoutes.SURFACES,
            {"$select": "identifier,uuid", "identifier": "VIKING GP. Top"},
        ),
    ],
)
async def test_smda_search(
    mock_httpx_get: MagicMock,
    search: Callable[[SmdaAPI], Awaitable[list[dict[str, Any]]]],
    route: str,
    params: dict[str, Any],
) -> None:
    """Tests that each search queries the right Sumo route and returns its results."""
    results = [{"identifier": "something", "uuid": str(FIELD_UUID)}]
    mock_httpx_get.return_value.json.return_value = results

    res = await search(SmdaAPI(BASE_URL, "token"))

    assert res == results
    mock_httpx_get.assert_called_with(
        f"{BASE_URL}/{route}", headers=HEADERS, params=params
    )
    mock_httpx_get.return_value.raise_for_status.assert_called_once()


async def test_smda_country_search(mock_httpx_get: MagicMock) -> None:
    """Tests country search returns the requested ones of Sumo's countries."""
    norway = {"identifier": "Norway", "uuid": str(FIELD_UUID)}
    brazil = {"identifier": "Brazil", "uuid": str(FIELD_UUID)}
    mock_httpx_get.return_value.json.return_value = [norway, brazil]

    res = await SmdaAPI(BASE_URL, "token").country(["Norway"])

    assert res == [norway]
    mock_httpx_get.assert_called_with(
        f"{BASE_URL}/{SmdaRoutes.COUNTRIES}", headers=HEADERS, params=None
    )
