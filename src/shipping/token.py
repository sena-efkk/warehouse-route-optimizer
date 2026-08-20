"""Faz S2 - Navlungo token katmani.

- NAVLUNGO_USERNAME / NAVLUNGO_PASSWORD / NAVLUNGO_BASE_URL yalnizca env'den okunur.
- Anahtar yoksa MockTokenProvider calisir ve token acikca SIMULATION etiketlidir;
  gercek token ile asla karismaz (data provenance ilkesi).
- Gercek istek urllib ile atilir (harici bagimlilik yok).
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass

from src.config.config import Config


@dataclass(frozen=True)
class TokenResult:
    access_token: str
    kaynak: str   # CANLI | SIMULATION


MOCK_TOKEN = "SIMULATION_TOKEN_mock_ozdilek_test_token_12345"


class NavlungoTokenProvider:
    """Gercek Navlungo oauth/token POST istegi (Navlungo v2.1 dokuman yapisi)."""

    def __init__(self, base_url: str, username: str, password: str, timeout: int = 10):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout

    def al(self) -> TokenResult:
        payload = {"username": self.username, "password": self.password}
        req = urllib.request.Request(
            f"{self.base_url}/oauth/token",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        token = data.get("access_token")
        if not token:
            raise RuntimeError("Navlungo token yanitinda access_token bulunamadi")
        return TokenResult(access_token=str(token), kaynak="CANLI")


class MockTokenProvider:
    """Sentetik token - gercek kimlik bilgisi yokken kullanilir."""

    def al(self) -> TokenResult:
        return TokenResult(access_token=MOCK_TOKEN, kaynak="SIMULATION")


def get_token_provider(config: Config) -> object:
    """Env degiskenleri varsa gercek, yoksa mock provider doner."""
    username = os.environ.get(str(config.get("shipping.token.username_env", "NAVLUNGO_USERNAME")), "")
    password = os.environ.get(str(config.get("shipping.token.password_env", "NAVLUNGO_PASSWORD")), "")
    base_url = os.environ.get(
        str(config.get("shipping.token.navlungo_base_url_env", "NAVLUNGO_BASE_URL")),
        str(config.get("shipping.token.navlungo_base_url", "https://navlungo.com")),
    )
    if username and password:
        return NavlungoTokenProvider(base_url, username, password)
    return MockTokenProvider()


def get_token(config: Config) -> TokenResult:
    """Hatadan kurtarir: canli istek basarisiz olursa acikca SIMULATION'a duser."""
    try:
        return get_token_provider(config).al()
    except Exception:  # noqa: BLE001 - token alinamadigi simülasyonu durdurmaz
        return TokenResult(access_token=MOCK_TOKEN, kaynak="SIMULATION")
