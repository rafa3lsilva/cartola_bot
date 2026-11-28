from unittest.mock import MagicMock, patch

import pytest

from cartola_bot.api import CartolaAPI
from cartola_bot.security import (
    _find_secret_recursive,
    clean_bearer_token,
    decrypt_secret,
    encrypt_secret,
    esc,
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
