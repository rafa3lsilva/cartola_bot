"""Módulo central de segurança: autenticação, criptografia, anti-XSS e validação de arquivos."""

from __future__ import annotations

import base64
import hmac
import html
import json
import os
import time
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAX_BACKUP_BYTES = 512 * 1024
ENC_PREFIX = "enc:v1:"
_PBKDF2_SALT = b"cartola-bot-v1-salt"


def esc(val: object) -> str:
    """Escapa strings dinâmicas para inserção segura em HTML."""
    if val is None:
        return ""
    return html.escape(str(val), quote=True)


def safe_url(url: object, fallback: str = "") -> str:
    """Valida esquema HTTP/HTTPS de URLs externas antes de renderizar em tags HTML."""
    raw = str(url or "").strip()
    if raw:
        parsed = urlparse(raw)
        if parsed.scheme in ("https", "http") and parsed.netloc:
            return html.escape(raw, quote=True)
    return html.escape(fallback, quote=True)


def clean_bearer_token(token: str | None) -> tuple[str, str]:
    """Normaliza o token devolvendo (header_com_bearer, raw_token_sem_bearer)."""
    if not token:
        return "", ""
    raw = str(token).strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    if not raw:
        return "", ""
    return f"Bearer {raw}", raw


def decode_jwt_claims(token: str | None) -> dict:
    """Decodifica o payload JSON de um JWT (sem verificar assinatura externa) com segurança."""
    _, raw = clean_bearer_token(token)
    if not raw:
        return {}
    parts = raw.split(".")
    if len(parts) != 3:
        return {}
    try:
        padded = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        claims = json.loads(decoded.decode("utf-8"))
        return claims if isinstance(claims, dict) else {}
    except Exception:
        return {}


def get_jwt_remaining_seconds(token: str | None, now_ts: float | None = None) -> int | None:
    """Retorna segundos restantes até `exp` do JWT, ou None se não for um JWT com `exp`."""
    claims = decode_jwt_claims(token)
    exp = claims.get("exp")
    if exp is None:
        return None
    try:
        current_ts = float(now_ts) if now_ts is not None else time.time()
        return int(float(exp) - current_ts)
    except (TypeError, ValueError):
        return None


def extract_glbid_from_token(token: str | None) -> str:
    """Extrai o claim `glbid` curto de dentro do JWT da Globo quando presente, ou retorna o token limpo."""
    claims = decode_jwt_claims(token)
    glbid_claim = claims.get("glbid")
    if glbid_claim and str(glbid_claim).strip():
        return str(glbid_claim).strip()
    _, raw = clean_bearer_token(token)
    return raw


def is_oidc_jwt(token: str | None) -> bool:
    """Indica se o token é um JWT OIDC completo da Globo (3 segmentos com payload JSON válido)."""
    _, raw = clean_bearer_token(token)
    if not raw or len(raw.split(".")) != 3:
        return False
    return bool(decode_jwt_claims(raw))


def build_globo_auth_headers(
    token: str | None,
    base_headers: dict | None = None,
    glbid: str | None = None,
    json_body: bool = False,
) -> tuple[dict, dict | None]:
    """
    Constrói headers e cookies adequados para rotas autenticadas do Cartola FC (/auth/*):
    - JWT OIDC (3 partes): usa padrão atual da Globo (`X-GLB-Auth: oidc`, `X-GLB-APP`, `Origin/Referer`) sem `X-GLB-Token`/`GLBID`.
    - Token opaco/legado: mantém fallback com `X-GLB-Token` e cookie `GLBID`.
    """
    auth_header, raw_token = clean_bearer_token(token)
    if not raw_token:
        return {}, None

    headers = dict(base_headers) if base_headers else {}
    if is_oidc_jwt(raw_token):
        headers.pop("X-GLB-Token", None)
        headers.update(
            {
                "Accept": "application/json, text/plain, */*",
                "Origin": "https://cartola.globo.com",
                "Referer": "https://cartola.globo.com/",
                "X-GLB-Auth": "oidc",
                "X-GLB-APP": "cartola_web",
                "X-GLB-Tag": "1502374855",
                "Authorization": auth_header,
            }
        )
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers, None

    _, raw_glbid = clean_bearer_token(glbid or extract_glbid_from_token(raw_token) or raw_token)
    headers["Authorization"] = auth_header
    headers["X-GLB-Token"] = raw_glbid
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers, {"GLBID": raw_glbid}


def is_streamlit_runtime_active() -> bool:
    """Indica se o código está sendo executado dentro de uma sessão Streamlit ativa."""
    try:
        import streamlit as st

        if hasattr(st, "runtime") and hasattr(st.runtime, "exists"):
            return bool(st.runtime.exists())
    except Exception:
        pass
    return False


def _find_secret_recursive(mapping, target_key: str) -> str:
    """Busca chave de forma case-insensitive na raiz do mapping e depois em sub-seções TOML."""
    if not hasattr(mapping, "items"):
        return ""
    target_lower = target_key.lower()

    # 1. Busca na raiz (case-insensitive)
    for k, v in mapping.items():
        if str(k).lower() == target_lower and not hasattr(v, "items"):
            val = str(v).strip() if v is not None else ""
            if val:
                return val

    # 2. Busca recursiva em sub-seções (ex.: caso app_password tenha sido colada abaixo de [connections.gsheets])
    for _, v in mapping.items():
        if hasattr(v, "items"):
            found = _find_secret_recursive(v, target_key)
            if found:
                return found

    return ""


def _read_secret_or_env(secret_key: str, env_key: str) -> str:
    """Lê configuração prioritariamente de st.secrets (inclusive sub-seções) e faz fallback para env."""
    try:
        import streamlit as st

        if hasattr(st, "secrets"):
            found = _find_secret_recursive(st.secrets, secret_key)
            if found:
                return found
    except Exception:
        pass
    return os.environ.get(env_key, "").strip()


def _get_fernet(secret_seed: str | None = None) -> Fernet | None:
    """Constrói instância Fernet a partir de fernet_key ou deriva de app_password."""
    explicit_key = _read_secret_or_env("fernet_key", "CARTOLA_FERNET_KEY")
    if explicit_key and not secret_seed:
        try:
            return Fernet(explicit_key.encode("utf-8"))
        except Exception:
            pass

    seed = (secret_seed or "").strip() or _read_secret_or_env("app_password", "CARTOLA_APP_PASSWORD")
    if not seed:
        return None

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_PBKDF2_SALT,
        iterations=200_000,
    )
    derived = base64.urlsafe_b64encode(kdf.derive(seed.encode("utf-8")))
    return Fernet(derived)


def encrypt_secret(plaintext: str | None, secret_seed: str | None = None) -> str:
    """Criptografa um segredo com Fernet; exige chave configurada para não salvar texto puro."""
    if not plaintext:
        return ""
    text = str(plaintext).strip()
    if not text:
        return ""
    if text.startswith(ENC_PREFIX):
        return text

    fernet = _get_fernet(secret_seed=secret_seed)
    if fernet is None:
        raise ValueError("Nenhuma chave (fernet_key ou app_password) disponível para criptografar segredo.")

    token_bytes = fernet.encrypt(text.encode("utf-8"))
    return f"{ENC_PREFIX}{token_bytes.decode('ascii')}"


def decrypt_secret(value: str | None, secret_seed: str | None = None) -> str:
    """Descriptografa valores 'enc:v1:...'; retorna strings legadas não criptografadas para migração."""
    if not value:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if not text.startswith(ENC_PREFIX):
        return text

    fernet = _get_fernet(secret_seed=secret_seed)
    if fernet is None:
        return ""

    payload = text[len(ENC_PREFIX) :].encode("ascii")
    try:
        return fernet.decrypt(payload).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def validate_backup_payload(raw_bytes: bytes, historico_dir: str = "data/historico") -> tuple[int, dict, str]:
    """
    Valida payload JSON de restauração de escalação contra limites de tamanho,
    schema esperado e Path Traversal.
    """
    if not raw_bytes:
        raise ValueError("Arquivo de backup vazio.")
    if len(raw_bytes) > MAX_BACKUP_BYTES:
        raise ValueError("Arquivo de backup excede o limite máximo de 512 KB.")

    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON inválido: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("Estrutura JSON inválida: esperado um objeto raiz.")

    raw_rodada = data.get("rodada")
    if isinstance(raw_rodada, bool) or raw_rodada is None:
        raise ValueError("Campo 'rodada' ausente ou inválido.")
    try:
        rodada = int(raw_rodada)
    except (ValueError, TypeError) as exc:
        raise ValueError("Campo 'rodada' deve ser um número inteiro.") from exc

    if not (1 <= rodada <= 38):
        raise ValueError("Número da rodada deve estar entre 1 e 38.")

    starters = data.get("starters")
    starters_ids = data.get("starters_ids")
    has_valid_starters = (
        isinstance(starters, list) and len(starters) > 0 and all(isinstance(item, dict) for item in starters)
    )
    has_valid_ids = (
        isinstance(starters_ids, list)
        and len(starters_ids) > 0
        and all(isinstance(x, int) and not isinstance(x, bool) for x in starters_ids)
    )
    if not has_valid_starters and not has_valid_ids:
        raise ValueError("Backup inválido: deve conter 'starters' ou 'starters_ids' válidos.")

    data["rodada"] = rodada

    base_real = os.path.realpath(historico_dir)
    target_path = os.path.realpath(os.path.join(base_real, f"rodada_{rodada}.json"))
    if not target_path.startswith(base_real + os.sep):
        raise ValueError("Caminho de destino inválido (bloqueio de segurança).")

    return rodada, data, target_path


def get_configured_app_password() -> str:
    """Obtém a senha mestra do painel via st.secrets ou variável de ambiente."""
    return _read_secret_or_env("app_password", "CARTOLA_APP_PASSWORD")


def require_app_auth() -> bool:
    """
    Gate de autenticação fail-closed para proteger o painel online no Streamlit.
    Retorna True somente quando o usuário digitou a senha mestra válida.
    """
    import streamlit as st

    configured_pwd = get_configured_app_password()
    if not configured_pwd:
        st.html(
            """
            <div class="auth-gate-box" style="border-color:#ef4444;">
                <div style="font-size:2.8rem; margin-bottom:8px;">🔒</div>
                <h2 style="margin:0; color:#f8fafc;">Painel Bloqueado por Segurança</h2>
                <p style="color:#cbd5e1; font-size:0.92rem; margin-top:10px;">
                    Nenhuma <code>app_password</code> foi configurada. Para impedir exposição da sua conta Globo online,
                    o acesso permanece bloqueado em modo <b>fail-closed</b>.
                </p>
            </div>
            """
        )
        col_l, col_m, col_r = st.columns([1, 2.2, 1])
        with col_m:
            st.error("⚠️ Configure `app_password` antes de liberar o painel.")
            st.code('app_password = "SUA_SENHA_FORTE_AQUI"', language="toml")
            st.caption(
                "No Streamlit Cloud: **Manage app → Settings → Secrets** — coloque `app_password = ...` na **1ª linha** "
                "(acima de `[connections.gsheets]`). Localmente: adicione em `.streamlit/secrets.toml` ou exporte `CARTOLA_APP_PASSWORD`."
            )
        return False

    if st.session_state.get("app_authenticated") is True:
        return True

    st.html(
        """
        <div class="auth-gate-box">
            <div style="font-size:3rem; margin-bottom:8px;">🛡️⚽</div>
            <h1 style="font-size:1.7rem; font-weight:800; color:#f8fafc; margin:0;">M1TOS EC • Acesso Protegido</h1>
            <p style="color:#94a3b8; font-size:0.92rem; margin-top:8px;">
                Digite a Senha Mestra do seu painel para liberar a sessão, escalação na Globo e histórico.
            </p>
        </div>
        """
    )

    now = time.time()
    lock_until = float(st.session_state.get("auth_lock_until", 0.0) or 0.0)
    failed_count = int(st.session_state.get("failed_auth_count", 0) or 0)

    col_l, col_m, col_r = st.columns([1, 1.8, 1])
    with col_m:
        if now < lock_until:
            wait_sec = max(1, int(lock_until - now))
            st.error(f"⏳ Muitas tentativas incorretas. Aguarde {wait_sec}s antes de tentar novamente.")
            if st.button("🔄 Verificar Desbloqueio", use_container_width=True, key="btn_check_auth_unlock"):
                st.rerun()
            return False

        with st.form("app_master_auth_form", clear_on_submit=False):
            typed_pwd = st.text_input(
                "🔐 Senha Mestra:",
                type="password",
                placeholder="Digite sua senha...",
                key="master_pwd_input",
            )
            submitted = st.form_submit_button("🔓 Desbloquear Painel", type="primary", use_container_width=True)

        if submitted:
            clean_typed = (typed_pwd or "").strip()
            if clean_typed and hmac.compare_digest(clean_typed.encode("utf-8"), configured_pwd.encode("utf-8")):
                st.session_state["app_authenticated"] = True
                st.session_state["failed_auth_count"] = 0
                st.session_state["auth_lock_until"] = 0.0
                st.session_state.pop("master_pwd_input", None)
                st.rerun()
            else:
                failed_count += 1
                st.session_state["failed_auth_count"] = failed_count
                if failed_count % 5 == 0:
                    st.session_state["auth_lock_until"] = time.time() + 15.0
                    st.error("❌ Senha incorreta. Bloqueio temporário de 15s ativado.")
                else:
                    st.error("❌ Senha incorreta.")

    return False
