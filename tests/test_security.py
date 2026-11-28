import base64
import json
import time
from unittest.mock import MagicMock, patch

import pytest

from cartola_bot.api import CartolaAPI
from cartola_bot.auth_manager import AuthManager
from cartola_bot.security import (
    _find_secret_recursive,
    clean_bearer_token,
    decode_jwt_claims,
    decrypt_secret,
    encrypt_secret,
    esc,
    extract_glbid_from_token,
    get_jwt_remaining_seconds,
    safe_url,
    validate_backup_payload,
)
from cartola_bot.utils.config_loader import load_config


def test_esc_and_safe_url_prevent_xss():
    raw = '<script>alert("xss")</script>'
    escaped = esc(raw)
    assert "<script>" not in escaped
    assert "&lt;script&gt;" in escaped
    assert "&quot;" in escaped

    assert safe_url("javascript:alert(1)", fallback="https://safe.test/img.png") == "https://safe.test/img.png"
    assert safe_url("data:text/html,<svg onload=alert(1)>", fallback="") == ""
    assert safe_url("https://s3.glbimg.com/foto.png?a=1&b=2") == "https://s3.glbimg.com/foto.png?a=1&amp;b=2"


def test_encrypt_and_decrypt_secret_roundtrip_and_legacy():
    encrypted = encrypt_secret("Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", secret_seed="senha-super-forte")
    assert encrypted.startswith("enc:v1:")
    assert "eyJhbGci" not in encrypted

    decrypted = decrypt_secret(encrypted, secret_seed="senha-super-forte")
    assert decrypted == "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"

    # Senha errada não descriptografa
    assert decrypt_secret(encrypted, secret_seed="senha-errada") == ""

    # Legado em texto puro continua legível para migração
    assert decrypt_secret("Bearer legacy-token", secret_seed="senha-super-forte") == "Bearer legacy-token"

    with pytest.raises(ValueError):
        encrypt_secret("segredo", secret_seed="")


def test_validate_backup_payload_blocks_path_traversal_and_invalid_schemas(tmp_path):
    hist_dir = tmp_path / "historico"
    hist_dir.mkdir()

    # Path traversal no campo rodada
    with pytest.raises(ValueError):
        validate_backup_payload(b'{"rodada": "../../etc/passwd", "starters_ids": [1, 2]}', historico_dir=str(hist_dir))

    # Bool no campo rodada
    with pytest.raises(ValueError):
        validate_backup_payload(b'{"rodada": true, "starters_ids": [1, 2]}', historico_dir=str(hist_dir))

    # Rodada fora do campeonato (1..38)
    with pytest.raises(ValueError):
        validate_backup_payload(b'{"rodada": 99, "starters_ids": [1, 2]}', historico_dir=str(hist_dir))

    # Sem starters nem starters_ids
    with pytest.raises(ValueError):
        validate_backup_payload(b'{"rodada": 35}', historico_dir=str(hist_dir))

    # Payload legítimo
    r_num, data, target = validate_backup_payload(
        b'{"rodada": "35", "starters_ids": [10, 20, 30]}',
        historico_dir=str(hist_dir),
    )
    assert r_num == 35
    assert data["rodada"] == 35
    assert target.endswith("/rodada_35.json")


def test_clean_bearer_token_and_api_headers_strip_bearer_prefix():
    auth_header, raw = clean_bearer_token("Bearer eyJabc123")
    assert auth_header == "Bearer eyJabc123"
    assert raw == "eyJabc123"

    auth_header2, raw2 = clean_bearer_token("  eyJxyz789  ")
    assert auth_header2 == "Bearer eyJxyz789"
    assert raw2 == "eyJxyz789"

    cfg = load_config("cartola_bot/config.yaml")
    api = CartolaAPI(cfg)
    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = {"time": {"nome": "M1TOS EC"}}

    with patch("cartola_bot.api.requests.get", return_value=mock_resp) as mock_get:
        api.get_user_team("Bearer eyJabc123")
        _, kwargs = mock_get.call_args
        assert kwargs["headers"]["Authorization"] == "Bearer eyJabc123"
        assert kwargs["headers"]["X-GLB-Token"] == "eyJabc123"
        assert kwargs["cookies"]["GLBID"] == "eyJabc123"

    mock_post_resp = MagicMock(status_code=200)
    mock_post_resp.json.return_value = {"mensagem": "OK"}
    with patch("cartola_bot.api.requests.post", return_value=mock_post_resp) as mock_post:
        api.save_time_to_globo("Bearer eyJabc123", "4-3-3", 10, [10, 11])
        _, kwargs = mock_post.call_args
        assert kwargs["headers"]["Authorization"] == "Bearer eyJabc123"
        assert kwargs["headers"]["X-GLB-Token"] == "eyJabc123"
        assert kwargs["cookies"]["GLBID"] == "eyJabc123"


def test_find_secret_recursive_supports_root_uppercase_and_nested_toml():
    assert _find_secret_recursive({"app_password": "  abc123  "}, "app_password") == "abc123"
    assert _find_secret_recursive({"APP_PASSWORD": "upper"}, "app_password") == "upper"
    nested = {
        "connections": {
            "gsheets": {
                "spreadsheet": "https://docs.google.com/...",
                "app_password": "nested-password",
            }
        }
    }
    assert _find_secret_recursive(nested, "app_password") == "nested-password"
    assert _find_secret_recursive({"connections": {"gsheets": {"spreadsheet": "url"}}}, "app_password") == ""


def _make_fake_jwt(claims: dict) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').decode("ascii").rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).decode("ascii").rstrip("=")
    return f"{header}.{body}.sig"


def test_jwt_claims_ttl_glbid_and_parse_token_input():
    now = int(time.time())
    jwt_tok = _make_fake_jwt({"exp": now + 1800, "glbid": "SHORT_GLBID_123"})

    claims = decode_jwt_claims(f"Bearer {jwt_tok}")
    assert claims["glbid"] == "SHORT_GLBID_123"
    assert extract_glbid_from_token(f"Bearer {jwt_tok}") == "SHORT_GLBID_123"
    rem = get_jwt_remaining_seconds(jwt_tok, now_ts=now)
    assert rem == 1800

    json_payload = json.dumps({"access_token": jwt_tok, "refresh_token": "REF_999"})
    auth_h, glbid, ref = AuthManager.parse_token_input(json_payload)
    assert auth_h == f"Bearer {jwt_tok}"
    assert glbid == "SHORT_GLBID_123"
    assert ref == "REF_999"


def test_ensure_fresh_session_discards_expired_and_auto_refreshes():
    now = int(time.time())
    expired_jwt = _make_fake_jwt({"exp": now - 120, "glbid": "OLD_GLB"})
    fresh_jwt = _make_fake_jwt({"exp": now + 3600, "glbid": "NEW_GLB"})

    # 1. Expirado sem refresh_token é descartado
    assert AuthManager.ensure_fresh_session({"token": f"Bearer {expired_jwt}"}) is None

    # 2. Expirado com refresh_token renova automaticamente via goidc.globo.com
    mock_post_resp = MagicMock(status_code=200)
    mock_post_resp.json.return_value = {"access_token": fresh_jwt, "refresh_token": "ROTATED_REF"}
    mock_get_resp = MagicMock(status_code=200)
    mock_get_resp.json.return_value = {"time": {"nome": "M1TOS EC", "patrimonio": 150.0}}

    with (
        patch("cartola_bot.auth_manager.requests.post", return_value=mock_post_resp),
        patch("cartola_bot.auth_manager.requests.get", return_value=mock_get_resp),
        patch("cartola_bot.auth_manager.AuthManager.save_session", return_value=(True, False, None)),
    ):
        renewed = AuthManager.ensure_fresh_session(
            {"token": f"Bearer {expired_jwt}", "refresh_token": "OLD_REF"}
        )

    assert renewed is not None
    assert renewed["token"] == f"Bearer {fresh_jwt}"
    assert renewed["glbid"] == "NEW_GLB"
    assert renewed["refresh_token"] == "ROTATED_REF"
    assert renewed["patrimonio"] == 150.0
