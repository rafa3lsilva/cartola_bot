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
        api.save_time_to_globo("Bearer eyJabc123", "4-3-3", 10, [10, 11], verify_after_save=False)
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


def test_oidc_jwt_headers_payload_schema_and_post_save_verification():
    cfg = load_config("cartola_bot/config.yaml")
    api = CartolaAPI(cfg)
    jwt_tok = _make_fake_jwt({"exp": int(time.time()) + 3600, "glbid": "SHORT_GLBID_XYZ"})

    starters = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21]
    reserves = {
        "Goleiro": {"ID": 101},
        "Lateral": {"ID": 102},
        "Atacante": {"ID": 105},
    }

    mock_post_resp = MagicMock(status_code=200)
    mock_post_resp.json.return_value = {"mensagem": "Time salvo!"}

    mock_get_match = MagicMock(status_code=200)
    mock_get_match.json.return_value = {
        "atletas": [{"atleta_id": aid} for aid in starters],
        "capitao_id": 19,
        "time": {"rodada_time_id": 38},
    }

    with (
        patch("cartola_bot.api.requests.post", return_value=mock_post_resp) as mock_post,
        patch("cartola_bot.api.requests.get", return_value=mock_get_match) as mock_get,
    ):
        ok, res = api.save_time_to_globo(
            f"Bearer {jwt_tok}",
            "3-4-3",
            19,
            starters,
            reserves_dict=reserves,
            super_sub_id=105,
        )

    assert ok is True
    assert res["_verified_on_globo"] is True
    assert res["_rodada_time_id"] == 38

    _, post_kwargs = mock_post.call_args
    assert post_kwargs["headers"]["Authorization"] == f"Bearer {jwt_tok}"
    assert post_kwargs["headers"]["X-GLB-Auth"] == "oidc"
    assert post_kwargs["headers"]["X-GLB-APP"] == "cartola_web"
    assert "X-GLB-Token" not in post_kwargs["headers"]
    assert post_kwargs["cookies"] is None

    sent_payload = post_kwargs["json"]
    assert sent_payload["esquema"] == 1
    assert sent_payload["atletas"] == starters
    assert sent_payload["capitao"] == 19
    assert sent_payload["reservas"] == {"1": 101, "5": 105}
    assert sent_payload["reserva_luxo_id"] == 105
    assert "reserva_luxo" not in sent_payload

    _, get_kwargs = mock_get.call_args
    assert get_kwargs["headers"]["X-GLB-Auth"] == "oidc"
    assert "X-GLB-Token" not in get_kwargs["headers"]
    assert get_kwargs["cookies"] is None

    # Se /auth/time devolver titulares antigos, save_time_to_globo deve reprovar (sem falso positivo!)
    mock_get_stale = MagicMock(status_code=200)
    mock_get_stale.json.return_value = {
        "atletas": [{"atleta_id": 999}],
        "capitao_id": 999,
        "time": {"rodada_time_id": 37},
    }
    with (
        patch("cartola_bot.api.requests.post", return_value=mock_post_resp),
        patch("cartola_bot.api.requests.get", return_value=mock_get_stale),
    ):
        ok_stale, err_stale = api.save_time_to_globo(
            f"Bearer {jwt_tok}",
            "4-3-3",
            19,
            starters,
            reserves_dict=reserves,
            super_sub_id=105,
        )

    assert ok_stale is False
    assert "NÃO foi atualizado na conta Globo" in err_stale

    # Se a API retornar HTTP 422 com mensagem de negócio, deve retornar False com a razão
    mock_post_err = MagicMock(status_code=422, text='{"mensagem": "Saldo insuficiente no cofre"}')
    mock_post_err.json.return_value = {"mensagem": "Saldo insuficiente no cofre"}
    with patch("cartola_bot.api.requests.post", return_value=mock_post_err):
        ok_err, msg_err = api.save_time_to_globo(f"Bearer {jwt_tok}", "4-3-3", 19, starters)

    assert ok_err is False
    assert "Saldo insuficiente no cofre" in msg_err
