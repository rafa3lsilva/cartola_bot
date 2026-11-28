import json
import logging
import os
from datetime import datetime

import requests

from cartola_bot.security import clean_bearer_token, is_streamlit_runtime_active

logger = logging.getLogger(__name__)

SESSION_FILE = ".session_cache.json"


class AuthManager:
    """Gerencia autenticação na Globo, ciclo de vida de tokens e persistência de sessão."""

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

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
                _, clean_glbid = clean_bearer_token(glbid or raw_token)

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

        _, raw_glbid = clean_bearer_token(glbid or raw_token)

        url = "https://api.cartola.globo.com/auth/time/info"
        headers = dict(AuthManager.HEADERS)
        headers["Authorization"] = auth_header
        headers["X-GLB-Token"] = raw_token

        cookies = {"GLBID": raw_glbid or raw_token}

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
        Carrega a sessão ativa prioritariamente de:
        1. st.secrets (cartola_token)
        2. Google Sheets (nuvem, criptografada)
        3. Arquivo local .session_cache.json
        No Streamlit ativo, só carrega após aprovação pelo gate da Senha Mestra.
        """
        if is_streamlit_runtime_active():
            try:
                import streamlit as st

                if not st.session_state.get("app_authenticated", False):
                    return None
            except Exception:
                return None

        # 1. Checar Streamlit Secrets (modo automático pós-autenticação)
        try:
            import streamlit as st

            if hasattr(st, "secrets"):
                secret_token = st.secrets.get("cartola_token", "")
                if secret_token:
                    auth_header, raw_token = clean_bearer_token(secret_token)
                    valid, team_info = AuthManager.validate_token(auth_header)
                    if valid:
                        return {
                            "email": "secrets@cartola.pro",
                            "token": auth_header,
                            "glbid": raw_token,
                            "authenticated_at": datetime.now().isoformat(),
                            "team_name": team_info.get("nome", "M1TOS EC") if team_info else "M1TOS EC",
                            "nome_cartola": team_info.get("nome_cartola", "") if team_info else "",
                            "patrimonio": float(team_info.get("patrimonio", 136.94)) if team_info else 136.94,
                            "foto_perfil": team_info.get("foto_perfil", "") if team_info else "",
                            "url_escudo_svg": team_info.get("url_escudo_svg", "") if team_info else "",
                        }
        except Exception:
            pass

        # 2. Google Sheets
        try:
            from cartola_bot.gsheets_manager import load_auth_session

            session_data = load_auth_session()
            if session_data and session_data.get("token"):
                return session_data
        except Exception:
            pass

        # 3. Cache local
        if os.path.exists(SESSION_FILE):
            try:
                with open(SESSION_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if data.get("token"):
                        auth_header, raw_token = clean_bearer_token(data["token"])
                        data["token"] = auth_header
                        data["glbid"] = raw_token
                        return data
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
