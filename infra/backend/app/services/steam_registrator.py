import os
import re
import sys
from getpass import getpass
from secrets import token_hex
from urllib.parse import urlencode

from app.models.pairing import Pairing
from app.security.encryption_handler import EncryptionHandler
from app.services.provider_http import ProviderError, request_json


def _check_profile_name(vanity_url: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", vanity_url):
        raise ProviderError("invalid_profile_name")


def resolve_steam_id(vanity_url: str, *, api_key: str | None = None) -> str:
    """Resolve an existing public profile slug. This does not prove ownership."""
    _check_profile_name(vanity_url)
    key = (api_key if api_key is not None else os.getenv("STEAM_WEB_API_KEY", "")).strip()
    if not key or not key.isascii() or not key.isalnum():
        raise ProviderError("invalid_configuration")
    query = urlencode({"vanityurl": vanity_url, "url_type": 1})
    data = request_json(
        "GET", "api.steampowered.com", "/ISteamUser/ResolveVanityURL/v1/?" + query,
        headers={"X-WebAPI-Key": key},
    )
    profile = data.get("response")
    if not isinstance(profile, dict) or type(profile.get("success")) is not int:
        raise ProviderError("invalid_response")
    if profile["success"] != 1:
        raise ProviderError("profile_not_resolved")
    steam_id = profile.get("steamid")
    if not isinstance(steam_id, str) or not re.fullmatch(r"[1-9][0-9]{16}", steam_id):
        raise ProviderError("invalid_steam_id")
    return steam_id


class SimulatedSteamRegistrator:
    """Local simulator. Its IDs and codes are intentionally invalid outside the demo."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    def register_steam_account(self, pairing: Pairing) -> None:
        if pairing.details.get("source") != "simulation" or not pairing.email.endswith("@example.test"):
            raise ValueError("Expected a simulated task")
        pairing.steam_id = f"demo-{pairing.id}"
        pairing.steam_guard_r_code_encrypted = self.cipher.encrypt(
            "demo-" + token_hex(8), context=f"{pairing.id}:guard"
        )


def main() -> None:
    if not sys.stdin.isatty():
        sys.exit("Для проверки профиля нужен интерактивный терминал.")
    try:
        slug = input("Имя существующего профиля после steamcommunity.com/id/ → ").strip()
        if not slug:
            print("Поиск отменён.")
            return
        _check_profile_name(slug)
        key = os.getenv("STEAM_WEB_API_KEY") or getpass("Steam Web API key (ввод скрыт) → ")
        if not key.strip():
            print("Поиск отменён.")
            return
        print("SteamID", resolve_steam_id(slug, api_key=key))
    except ProviderError as exc:
        sys.exit(f"Не удалось получить SteamID ({exc}).")
    except (EOFError, KeyboardInterrupt):
        print("Поиск отменён.")


if __name__ == "__main__":
    main()
