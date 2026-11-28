import json
import logging
import os
from datetime import datetime

import pandas as pd

from cartola_bot.security import clean_bearer_token, decrypt_secret, encrypt_secret, extract_glbid_from_token

logger = logging.getLogger(__name__)

OFFICIAL_FILE = "data/time_oficial_ativo.json"
HISTORICO_DIR = "data/historico"


def is_gsheets_configured():
    """Verifica se as credenciais do Google Sheets estão configuradas no Streamlit Secrets."""
    try:
        import streamlit as st

        if hasattr(st, "secrets") and "connections" in st.secrets and "gsheets" in st.secrets["connections"]:
            return True
        if hasattr(st, "secrets") and "gcp_service_account" in st.secrets:
            return True
    except Exception:
        pass
    return False


def has_gsheets_write_permission():
    """Verifica se há credenciais completas de Service Account para escrita no Google Sheets."""
    try:
        import streamlit as st

        if hasattr(st, "secrets"):
            if "gcp_service_account" in st.secrets:
                return True
            gs_cfg = st.secrets.get("connections", {}).get("gsheets", {})
            if "service_account" in str(gs_cfg) or "private_key" in str(gs_cfg):
                return True
    except Exception:
        pass
    return False


def get_gsheets_connection():
    """Retorna a conexão GSheetsConnection do Streamlit."""
    try:
        import streamlit as st
        from streamlit_gsheets import GSheetsConnection

        conn = st.connection("gsheets", type=GSheetsConnection)
        return conn
    except Exception:
        return None


def _infer_formation_from_starters(starters_list: list[dict]) -> str:
    """Infere o esquema tático a partir da lista de titulares serializados."""
    counts = {"Lateral": 0, "Zagueiro": 0, "Meia": 0, "Atacante": 0}
    for s in starters_list:
        pos = s.get("Posicao")
        if pos in counts:
            counts[pos] += 1
    def_count = counts["Lateral"] + counts["Zagueiro"]
    if def_count > 0 and counts["Meia"] > 0 and counts["Atacante"] > 0:
        return f"{def_count}-{counts['Meia']}-{counts['Atacante']}"
    return "4-3-3"


def load_official_team(rodada=None):
    """
    Carrega os dados do time oficial escalado.
    Tenta primeiro o Google Sheets (se configurado), com fallback para arquivos JSON locais.
    """
    # 1. Tentar ler do Google Sheets
    if is_gsheets_configured():
        try:
            conn = get_gsheets_connection()
            if conn:
                df_hist = conn.read(worksheet="historico_rodadas", ttl=5)
                if df_hist is not None and not df_hist.empty:
                    if rodada is not None:
                        df_target = df_hist[df_hist["rodada"].astype(str) == str(rodada)]
                    else:
                        df_target = df_hist.sort_values(by="rodada", ascending=False).head(1)

                    if not df_target.empty and "snapshot_json" in df_target.columns:
                        json_str = df_target.iloc[0]["snapshot_json"]
                        parsed = json.loads(json_str)
                        if isinstance(parsed, dict) and not parsed.get("formation") and parsed.get("starters"):
                            parsed["formation"] = _infer_formation_from_starters(parsed["starters"])
                        return parsed
        except Exception as exc:
            logger.warning("Falha ao ler historico_rodadas do Google Sheets: %s", exc)

    # 2. Fallback: Arquivos JSON locais
    if rodada is not None:
        hist_path = os.path.join(HISTORICO_DIR, f"rodada_{rodada}.json")
        if os.path.exists(hist_path):
            try:
                with open(hist_path, "r", encoding="utf-8") as f:
                    parsed = json.load(f)
                    if isinstance(parsed, dict) and not parsed.get("formation") and parsed.get("starters"):
                        parsed["formation"] = _infer_formation_from_starters(parsed["starters"])
                    return parsed
            except Exception:
                pass

    if os.path.exists(OFFICIAL_FILE):
        try:
            with open(OFFICIAL_FILE, "r", encoding="utf-8") as f:
                parsed = json.load(f)
                if isinstance(parsed, dict) and not parsed.get("formation") and parsed.get("starters"):
                    parsed["formation"] = _infer_formation_from_starters(parsed["starters"])
                return parsed
        except Exception:
            pass

    # Default fallback
    return {
        "rodada": 25,
        "formation": "4-3-3",
        "starters_ids": [91101, 107093, 105531, 91772, 123445, 117632, 87747, 104783, 143193, 118844, 113103, 97341],
        "captain_id": 143193,
        "reserves_ids": {"Goleiro": 71631, "Lateral": 91706, "Zagueiro": 130307, "Meia": 84626, "Atacante": 114208},
        "super_sub_pos": "Atacante",
    }


def get_saved_rounds():
    """Retorna lista de todas as rodadas salvas (Google Sheets + JSON local)."""
    rounds = set()

    # 1. Google Sheets
    if is_gsheets_configured():
        try:
            conn = get_gsheets_connection()
            if conn:
                df_hist = conn.read(worksheet="historico_rodadas", ttl=5)
                if df_hist is not None and not df_hist.empty and "rodada" in df_hist.columns:
                    for r in df_hist["rodada"].dropna():
                        rounds.add(int(r))
        except Exception:
            pass

    # 2. Local
    os.makedirs(HISTORICO_DIR, exist_ok=True)
    if os.path.exists(OFFICIAL_FILE):
        try:
            with open(OFFICIAL_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if "rodada" in d:
                    rounds.add(int(d["rodada"]))
        except Exception:
            pass

    for f in os.listdir(HISTORICO_DIR):
        if f.startswith("rodada_") and f.endswith(".json"):
            try:
                r_num = int(f.replace("rodada_", "").replace(".json", ""))
                rounds.add(r_num)
            except Exception:
                pass

    return sorted(list(rounds), reverse=True)


def save_official_team(rodada, starters_df, captain_id, reserves_dict, super_sub_pos="Atacante", formation="4-3-3"):
    """
    Salva um snapshot completo e imutável da escalação oficial.
    Grava localmente (JSON) e sincroniza na planilha Google Sheets (se configurada com permissão de escrita).
    Retorna o dicionário salvo enriquecido com '_saved_cloud' e '_cloud_error'.
    """
    os.makedirs(HISTORICO_DIR, exist_ok=True)

    starters_list = []
    starters_names = []
    for _, row in starters_df.iterrows():
        p_id = int(row["ID"])
        is_cap = p_id == int(captain_id)
        nome = str(row["Nome"])
        pos = str(row["Posicao"])
        starters_names.append(f"{nome} ({pos}){' [C]' if is_cap else ''}")
        starters_list.append(
            {
                "ID": p_id,
                "Nome": nome,
                "Posicao": pos,
                "Clube": str(row["Clube"]),
                "Preco": float(row["Preco"]),
                "Media": float(row.get("Media", row["Media_Ajustada"])),
                "Min_Val": float(row.get("Min_Val", row["Preco"] * 0.37)),
                "Media_Ajustada": float(row["Media_Ajustada"]),
                "Upside": float(row.get("Upside", row["Media_Ajustada"])),
                "SG_Prob": float(row["SG_Prob"]) if pd.notna(row.get("SG_Prob")) else None,
                "Confronto": str(row.get("Confronto", "")),
                "Is_Capitao": is_cap,
                "Foto": str(row.get("Foto", "")),
                "Escudo": str(row.get("Escudo", "")),
            }
        )

    reserves_data = {}
    for pos, r in reserves_dict.items():
        if not hasattr(r, "get"):
            continue
        is_super = pos == super_sub_pos
        reserves_data[pos] = {
            "ID": int(r["ID"]),
            "Nome": str(r["Nome"]),
            "Posicao": str(r["Posicao"]),
            "Clube": str(r["Clube"]),
            "Preco": float(r["Preco"]),
            "Media_Ajustada": float(r.get("Media_Ajustada", 0.0)),
            "Upside": float(r.get("Upside", r.get("Media_Ajustada", 0.0))),
            "Is_Super_Sub": is_super,
            "Foto": str(r.get("Foto", "")),
            "Escudo": str(r.get("Escudo", "")),
        }

    total_cost = float(starters_df["Preco"].sum())
    cap_match = starters_df[starters_df["ID"] == int(captain_id)]
    cap_bonus = float(cap_match["Media_Ajustada"].iloc[0] * 0.5) if not cap_match.empty else 0.0
    total_xp = round(float(starters_df["Media_Ajustada"].sum() + cap_bonus), 2)

    inferred_form = formation or _infer_formation_from_starters(starters_list)

    data = {
        "rodada": int(rodada),
        "formation": inferred_form,
        "saved_at": datetime.now().isoformat(),
        "total_cost": total_cost,
        "total_xp_projected": total_xp,
        "captain_id": int(captain_id),
        "super_sub_pos": super_sub_pos,
        "starters_ids": [int(i) for i in starters_df["ID"].tolist()],
        "reserves_ids": {pos: int(r["ID"]) for pos, r in reserves_dict.items() if hasattr(r, "get")},
        "starters": starters_list,
        "reserves": reserves_data,
    }

    # 1. Salvar localmente
    with open(OFFICIAL_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    hist_file = os.path.join(HISTORICO_DIR, f"rodada_{int(rodada)}.json")
    with open(hist_file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    # 2. Sincronizar com Google Sheets
    saved_cloud = False
    cloud_error: str | None = None

    if is_gsheets_configured():
        if not has_gsheets_write_permission():
            cloud_error = "readonly"
        else:
            try:
                conn = get_gsheets_connection()
                if conn:
                    snapshot_json = json.dumps(data, ensure_ascii=False)
                    row_summary = {
                        "rodada": int(rodada),
                        "formacao": inferred_form,
                        "salvo_em": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                        "custo_total": total_cost,
                        "projecao_xp": total_xp,
                        "capitao_id": int(captain_id),
                        "super_sub": super_sub_pos,
                        "titulares": ", ".join(starters_names),
                        "snapshot_json": snapshot_json,
                    }
                    df_ativo = pd.DataFrame([row_summary])

                    try:
                        df_hist = conn.read(worksheet="historico_rodadas", ttl=0)
                        if df_hist is not None and not df_hist.empty and "rodada" in df_hist.columns:
                            df_hist = df_hist[df_hist["rodada"].astype(str) != str(rodada)]
                            df_hist = pd.concat([df_hist, df_ativo], ignore_index=True)
                        else:
                            df_hist = df_ativo
                        conn.update(worksheet="historico_rodadas", data=df_hist)
                    except Exception:
                        conn.update(worksheet="historico_rodadas", data=df_ativo)
                    saved_cloud = True
                else:
                    cloud_error = "Conexão GSheets indisponível."
            except Exception as e:
                if "Public Spreadsheet cannot be written to" in str(e):
                    cloud_error = "readonly"
                else:
                    cloud_error = str(e)
                    logger.warning("Erro ao sincronizar historico_rodadas com Google Sheets: %s", e)

    result = dict(data)
    result["_saved_cloud"] = saved_cloud
    result["_cloud_error"] = cloud_error
    return result


def load_auth_session():
    """Carrega a sessão salva da planilha do Google Sheets (aba sessao_cartola) descriptografando o token."""
    if not is_gsheets_configured():
        return None
    try:
        conn = get_gsheets_connection()
        if not conn:
            return None
        df_sess = conn.read(worksheet="sessao_cartola", ttl=2)
        if df_sess is None or df_sess.empty:
            return None
        row = df_sess.iloc[0].to_dict()

        enc_tok = row.get("encrypted_token")
        legacy_tok = row.get("token")
        raw_or_bearer = ""

        if enc_tok and pd.notna(enc_tok):
            raw_or_bearer = decrypt_secret(str(enc_tok))
        elif legacy_tok and pd.notna(legacy_tok):
            raw_or_bearer = decrypt_secret(str(legacy_tok))
            # Migração automática de token legado em texto puro quando escrita estiver habilitada
            if raw_or_bearer and has_gsheets_write_permission():
                row_migrated = dict(row)
                row_migrated["token"] = raw_or_bearer
                save_auth_session(row_migrated)

        auth_header, _ = clean_bearer_token(raw_or_bearer)
        if not auth_header:
            return None

        enc_refresh = row.get("encrypted_refresh_token")
        refresh_token = ""
        if enc_refresh and pd.notna(enc_refresh):
            refresh_token = decrypt_secret(str(enc_refresh))

        return {
            "token": auth_header,
            "glbid": extract_glbid_from_token(auth_header),
            "refresh_token": refresh_token,
            "authenticated_at": str(row.get("authenticated_at", "") or ""),
            "team_name": str(row.get("team_name", "M1TOS EC") or "M1TOS EC"),
            "patrimonio": float(row.get("patrimonio", 136.94) or 136.94),
            "email": str(row.get("email", "") or ""),
            "foto_perfil": str(row.get("foto_perfil", "") or ""),
            "url_escudo_svg": str(row.get("url_escudo_svg", "") or ""),
        }
    except Exception as exc:
        logger.warning("Falha ao carregar sessao_cartola do Google Sheets: %s", exc)
    return None


def save_auth_session(session_dict):
    """Salva a sessão criptografada na planilha do Google Sheets (aba sessao_cartola). Retorna (ok, err)."""
    if not is_gsheets_configured():
        return False, "not_configured"
    if not has_gsheets_write_permission():
        return False, "readonly"

    raw_tok = session_dict.get("token") or session_dict.get("glbid") or ""
    auth_header, _ = clean_bearer_token(raw_tok)
    if not auth_header:
        return False, "empty_token"

    try:
        encrypted_token = encrypt_secret(auth_header)
        raw_refresh = str(session_dict.get("refresh_token", "") or "").strip()
        encrypted_refresh = encrypt_secret(raw_refresh) if raw_refresh else ""
    except ValueError as exc:
        logger.warning("Sem chave para criptografar sessão na nuvem: %s", exc)
        return False, "no_encryption_key"

    safe_row = {
        "encrypted_token": encrypted_token,
        "encrypted_refresh_token": encrypted_refresh,
        "authenticated_at": session_dict.get("authenticated_at", datetime.now().isoformat()),
        "team_name": session_dict.get("team_name", "M1TOS EC"),
        "patrimonio": float(session_dict.get("patrimonio", 136.94) or 136.94),
        "foto_perfil": session_dict.get("foto_perfil", ""),
        "url_escudo_svg": session_dict.get("url_escudo_svg", ""),
    }

    try:
        conn = get_gsheets_connection()
        if not conn:
            return False, "no_connection"
        df_save = pd.DataFrame([safe_row])
        conn.update(worksheet="sessao_cartola", data=df_save)
        return True, None
    except Exception as e:
        if "Public Spreadsheet cannot be written to" in str(e):
            return False, "readonly"
        logger.warning("Erro ao salvar sessão no Google Sheets: %s", e)
        return False, str(e)


def clear_auth_session():
    """Limpa a sessão salva na planilha do Google Sheets."""
    if is_gsheets_configured() and has_gsheets_write_permission():
        try:
            conn = get_gsheets_connection()
            if conn:
                empty_df = pd.DataFrame(
                    columns=[
                        "encrypted_token",
                        "encrypted_refresh_token",
                        "authenticated_at",
                        "team_name",
                        "patrimonio",
                    ]
                )
                conn.update(worksheet="sessao_cartola", data=empty_df)
        except Exception as exc:
            logger.warning("Falha ao limpar sessao_cartola no Google Sheets: %s", exc)
