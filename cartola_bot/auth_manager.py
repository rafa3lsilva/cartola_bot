import json
import logging
import os
from datetime import datetime

import requests

from cartola_bot.security import (
    clean_bearer_token,
    extract_glbid_from_token,
    get_jwt_remaining_seconds,
    is_streamlit_runtime_active,
)

logger = logging.getLogger(__name__)

SESSION_FILE = ".session_cache.json"


class AuthManager:
    """Gerencia autenticação na Globo, ciclo de vida de tokens (JWT + Refresh) e persistência."""

    OIDC_TOKEN_URL = "https://goidc.globo.com/auth/realms/globo.com/protocol/openid-connect/token"
    OIDC_CLIENT_ID = "cartola-web@apps.globoid"

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    @staticmethod
    def parse_token_input(raw_input: str | None) -> tuple[str, str, str]:
        """
        Aceita tanto 'Bearer eyJ...' / 'eyJ...' quanto o JSON completo retornado pela rota
        /openid-connect/token (contendo access_token e refresh_token).
        Retorna (auth_header, glbid, refresh_token).
        """
        if not raw_input:
            return "", "", ""
        text = str(raw_input).strip()
        refresh_token = ""

        if text.startswith("{"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    text = str(
                        parsed.get("access_token") or parsed.get("token") or parsed.get("id_token") or ""
                    ).strip()
                    refresh_token = str(parsed.get("refresh_token") or "").strip()
            except json.JSONDecodeError:
                pass

        auth_header, raw_tok = clean_bearer_token(text)
        if not raw_tok:
            return "", "", ""
        glbid_val = extract_glbid_from_token(auth_header)
        return auth_header, glbid_val, refresh_token

    @staticmethod
    def refresh_access_token(refresh_token: str) -> dict | None:
        """Usa o refresh_token do GloboID (goidc.globo.com) para emitir um novo JWT de 60 min."""
        clean_ref = str(refresh_token or "").strip()
        if not clean_ref:
            return None

        payload = {
            "grant_type": "refresh_token",
            "client_id": AuthManager.OIDC_CLIENT_ID,
            "refresh_token": clean_ref,
        }
        headers = {
            "User-Agent": AuthManager.HEADERS["User-Agent"],
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        try:
            resp = requests.post(AuthManager.OIDC_TOKEN_URL, data=payload, headers=headers, timeout=8)
            if resp.status_code != 200:
                logger.warning("GloboID refresh_token retornou HTTP %s", resp.status_code)
                return None
            data = resp.json()
            access = data.get("access_token") or data.get("token") or ""
            auth_header, raw_tok = clean_bearer_token(access)
            if not raw_tok:
                return None
            new_refresh = str(data.get("refresh_token") or clean_ref).strip()
            return {
                "token": auth_header,
                "glbid": extract_glbid_from_token(auth_header),
                "refresh_token": new_refresh,
            }
        except Exception as exc:
            logger.warning("Erro ao renovar token via GloboID OIDC: %s", exc)
            return None

    @staticmethod
    def ensure_fresh_session(session_dict: dict | None, refresh_margin_seconds: int = 90) -> dict | None:
        """
        Verifica a validade real (`exp`) do JWT da sessão.
        Se estiver próximo de vencer (<= margin) e houver `refresh_token`, renova automaticamente.
        Se já estiver expirado (`<= 0`) sem possibilidade de renovação, retorna None.
        """
        if not session_dict or not session_dict.get("token"):
            return None

        auth_header, raw_tok = clean_bearer_token(session_dict.get("token"))
        if not raw_tok:
            return None

        updated = dict(session_dict)
        updated["token"] = auth_header
        if not updated.get("glbid"):
            updated["glbid"] = extract_glbid_from_token(auth_header)

        rem = get_jwt_remaining_seconds(auth_header)
        if rem is not None and rem <= refresh_margin_seconds:
            ref_tok = str(updated.get("refresh_token") or "").strip()
            if ref_tok:
                refreshed = AuthManager.refresh_access_token(ref_tok)
                if refreshed:
                    updated["token"] = refreshed["token"]
                    updated["glbid"] = refreshed["glbid"]
                    updated["refresh_token"] = refreshed["refresh_token"]
                    updated["authenticated_at"] = datetime.now().isoformat()
                    valid, team_info = AuthManager.validate_token(updated["token"], glbid=updated["glbid"])
                    if valid and team_info:
                        updated["team_name"] = team_info.get("nome", updated.get("team_name", "M1TOS EC"))
                        if team_info.get("patrimonio") is not None:
                            updated["patrimonio"] = float(team_info["patrimonio"])
                    AuthManager.save_session(updated, save_to_cloud=True)
                    return updated

            if rem <= 0:
                return None

        return updated

    @staticmethod
    def login_with_credentials(email, password):
        """
        Realiza login direto na API de autenticação da Globo (login.globo.com).
        Retorna (sucesso: bool, dados_sessao_ou_erro: dict/str)
        """
        if not email or not password:
            return False, "E-mail e senha são obrigatórios."

        url = "https://login.globo.com/api/authentication"
        payload = {
            "payload": {
                "email": email.strip(),
                "password": password.strip(),
                "serviceId": 438,
            }
        }

        try:
            resp = requests.post(url, json=payload, headers=AuthManager.HEADERS, timeout=12)

            if resp.status_code == 200:
                data = resp.json()
                user_info = data.get("user", {})
                glbid = user_info.get("glbId", "")
                token = user_info.get("token", "") or glbid

                cookies = resp.cookies.get_dict()
                if "GLBID" in cookies:
                    glbid = cookies["GLBID"]

                auth_token, raw_token = clean_bearer_token(token)
                _, clean_glbid = clean_bearer_token(glbid or extract_glbid_from_token(auth_token) or raw_token)

                _, team_info = AuthManager.validate_token(auth_token, glbid=clean_glbid)

                session_data = {
                    "email": email.strip(),
                    "token": auth_token,
                    "glbid": clean_glbid,
                    "authenticated_at": datetime.now().isoformat(),
                    "team_name": team_info.get("nome", "M1TOS EC") if team_info else "M1TOS EC",
                    "nome_cartola": team_info.get("nome_cartola", "") if team_info else "",
                    "patrimonio": float(team_info.get("patrimonio", 141.66)) if team_info else 141.66,
                    "foto_perfil": team_info.get("foto_perfil", "") if team_info else "",
                    "url_escudo_svg": team_info.get("url_escudo_svg", "") if team_info else "",
                }
                return True, session_data

            if resp.status_code == 401 or "InvalidUserOrPassword" in resp.text:
                return False, "E-mail ou senha incorretos na conta Globo."
            if "captcha" in resp.text.lower():
                return False, "A Globo solicitou verificação de segurança (Captcha). Você pode colar seu token diretamente."
            return False, f"Resposta da Globo ({resp.status_code}): {resp.text[:150]}"

        except requests.exceptions.Timeout:
            return False, "Tempo de resposta esgotado ao conectar à Globo. Tente novamente."
        except Exception as e:
            return False, f"Erro inesperado no login: {str(e)}"

    @staticmethod
    def validate_token(token, glbid=None):
        """
        Verifica se um Bearer token ou GLBID é válido consultando os dados do time do usuário.
        Retorna (valido: bool, time_info: dict)
        """
        auth_header, raw_token = clean_bearer_token(token)
        if not raw_token:
            return False, None

        rem = get_jwt_remaining_seconds(auth_header)
        if rem is not None and rem <= 0:
            return False, None

        _, raw_glbid = clean_bearer_token(glbid or extract_glbid_from_token(auth_header) or raw_token)

        url = "https://api.cartola.globo.com/auth/time/info"
        headers = dict(AuthManager.HEADERS)
        headers["Authorization"] = auth_header
        headers["X-GLB-Token"] = raw_glbid

        cookies = {"GLBID": raw_glbid}

        try:
            resp = requests.get(url, headers=headers, cookies=cookies, timeout=8)
            if resp.status_code == 200:
                data = resp.json()
                time_data = data.get("time", {})
                return True, time_data
            return False, None
        except Exception:
            return False, None

    @staticmethod
    def load_active_session():
        """
        Carrega a sessão ativa (descartando JWTs já vencidos e renovando via refresh_token se disponível) de:
        1. Google Sheets (nuvem, criptografada)
        2. Arquivo local .session_cache.json
        3. st.secrets (cartola_token / cartola_refresh_token)
        """
        if is_streamlit_runtime_active():
            try:
                import streamlit as st

                if not st.session_state.get("app_authenticated", False):
                    return None
            except Exception:
                return None

        # 1. Google Sheets (costuma ter o token mais recente renovado pelo app)
        try:
            from cartola_bot.gsheets_manager import load_auth_session

            session_data = AuthManager.ensure_fresh_session(load_auth_session())
            if session_data and session_data.get("token"):
                return session_data
        except Exception:
            pass

        # 2. Cache local
        if os.path.exists(SESSION_FILE):
            try:
                with open(SESSION_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                fresh_local = AuthManager.ensure_fresh_session(data)
                if fresh_local and fresh_local.get("token"):
                    return fresh_local
            except Exception:
                pass

        # 3. Checar Streamlit Secrets (fallback se ainda estiver dentro do prazo ou tiver refresh_token)
        try:
            import streamlit as st

            if hasattr(st, "secrets"):
                secret_token = st.secrets.get("cartola_token", "")
                secret_refresh = str(st.secrets.get("cartola_refresh_token", "") or "").strip()
                if secret_token or secret_refresh:
                    auth_header, glbid_val, parsed_ref = AuthManager.parse_token_input(secret_token)
                    candidate = {
                        "email": "secrets@cartola.pro",
                        "token": auth_header,
                        "glbid": glbid_val,
                        "refresh_token": secret_refresh or parsed_ref,
                        "authenticated_at": datetime.now().isoformat(),
                    }
                    fresh_sec = AuthManager.ensure_fresh_session(candidate)
                    if fresh_sec and fresh_sec.get("token"):
                        valid, team_info = AuthManager.validate_token(fresh_sec["token"], glbid=fresh_sec.get("glbid"))
                        if valid:
                            fresh_sec["team_name"] = team_info.get("nome", "M1TOS EC") if team_info else "M1TOS EC"
                            fresh_sec["nome_cartola"] = team_info.get("nome_cartola", "") if team_info else ""
                            fresh_sec["patrimonio"] = (
                                float(team_info.get("patrimonio", 136.94)) if team_info else 136.94
                            )
                            fresh_sec["foto_perfil"] = team_info.get("foto_perfil", "") if team_info else ""
                            fresh_sec["url_escudo_svg"] = team_info.get("url_escudo_svg", "") if team_info else ""
                            return fresh_sec
        except Exception:
            pass

        return None

    @staticmethod
    def save_session(session_dict, save_to_cloud=True):
        """Salva a sessão localmente (0o600) e no Google Sheets. Retorna (saved_local, saved_cloud, cloud_err)."""
        saved_local = False
        saved_cloud = False
        cloud_err: str | None = None

        try:
            fd = os.open(SESSION_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(session_dict, f, indent=2, ensure_ascii=False)
            os.chmod(SESSION_FILE, 0o600)
            saved_local = True
        except Exception as exc:
            logger.warning("Falha ao gravar %s: %s", SESSION_FILE, exc)

        if save_to_cloud:
            try:
                from cartola_bot.gsheets_manager import save_auth_session

                saved_cloud, cloud_err = save_auth_session(session_dict)
            except Exception as exc:
                cloud_err = str(exc)

        return saved_local, saved_cloud, cloud_err

    @staticmethod
    def logout():
        """Limpa a sessão local e da nuvem."""
        if os.path.exists(SESSION_FILE):
            try:
                os.remove(SESSION_FILE)
            except Exception:
                pass
        try:
            from cartola_bot.gsheets_manager import clear_auth_session

            clear_auth_session()
        except Exception:
            pass
