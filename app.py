import hashlib
import json
import logging
import os
from datetime import datetime

import pandas as pd
import streamlit as st

from cartola_bot.api import CartolaAPI
from cartola_bot.auth_manager import AuthManager
from cartola_bot.backtesting import save_round_snapshot
from cartola_bot.gsheets_manager import (
    HISTORICO_DIR,
    OFFICIAL_FILE,
    get_saved_rounds,
    has_gsheets_write_permission,
    is_gsheets_configured,
    save_official_team,
)
from cartola_bot.lineup_service import (
    fetch_team_for_round,
    infer_formation,
    parse_globo_team_payload,
    validate_lineup_rules,
)
from cartola_bot.notifier import check_lineup_risks, minutes_until_close
from cartola_bot.scoring import Scorer
from cartola_bot.security import (
    esc,
    get_jwt_remaining_seconds,
    require_app_auth,
    safe_url,
    validate_backup_payload,
)
from cartola_bot.solver import TeamOptimizer
from cartola_bot.utils.config_loader import load_config
from ui.components import handle_globo_escalacao_result, render_login_screen
from ui.components import sync_team_from_globo_ui as sync_team_from_globo
from ui.styles import inject_custom_css
from ui.tabs.backtest import render_backtest_tab
from ui.tabs.cards import render_cards_tab
from ui.tabs.comparison import render_comparison_tab
from ui.tabs.consult import render_consult_tab
from ui.tabs.live import render_live_tab
from ui.tabs.market import render_market_tab

logger = logging.getLogger(__name__)

st.set_page_config(
    page_title="Cartola FC Optimizer Pro",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="auto",
)

inject_custom_css()


@st.cache_data(ttl=300, show_spinner=False)
def _load_app_data_cached():
    """Carrega dados da API (mercado, partidas e status) com cache de 5 min."""
    config = load_config()
    api = CartolaAPI(config)
    mercado_data = api.get_mercado(use_cache=True)
    partidas_data = api.get_partidas(use_cache=True)
    mercado_status = api.get_mercado_status()
    live_round = mercado_status.get("rodada_atual") or partidas_data.get("rodada")
    save_round_snapshot(
        rodada=live_round,
        mercado_data=mercado_data,
        partidas_data=partidas_data,
    )
    return config, mercado_data, partidas_data, mercado_status


def load_app_data(force_refresh: bool = False):
    """Carrega dados da aplicação, forçando renovação direta da Globo quando solicitado."""
    if force_refresh:
        st.cache_data.clear()
        config = load_config()
        api = CartolaAPI(config)
        mercado_data = api.get_mercado(use_cache=False)
        partidas_data = api.get_partidas(use_cache=False)
        mercado_status = api.get_mercado_status()
        live_round = mercado_status.get("rodada_atual") or partidas_data.get("rodada")
        save_round_snapshot(
            rodada=live_round,
            mercado_data=mercado_data,
            partidas_data=partidas_data,
        )
        return config, mercado_data, partidas_data, mercado_status
    return _load_app_data_cached()


def _populate_summary_from_payload(summary: dict, glb_data: dict) -> None:
    """Extrai metadados e escalação básica de um payload autenticado ou público da Globo."""
    glb_pat = (
        glb_data.get("patrimonio")
        or glb_data.get("time", {}).get("patrimonio")
        or glb_data.get("patrimonio_num")
    )
    if glb_pat is not None:
        summary["patrimonio"] = float(glb_pat)

    time_obj = glb_data.get("time", {}) if isinstance(glb_data.get("time"), dict) else {}
    glb_nome = time_obj.get("nome") or glb_data.get("nome")
    if glb_nome:
        summary["team_name"] = str(glb_nome)
    summary["escudo_url"] = time_obj.get("url_escudo_svg") or time_obj.get("url_escudo_png") or ""
    summary["foto_perfil"] = time_obj.get("foto_perfil") or ""

    raw_round_id = time_obj.get("rodada_time_id") or glb_data.get("rodada") or glb_data.get("rodada_atual")
    if raw_round_id is not None:
        try:
            summary["rodada_time_id"] = int(raw_round_id)
        except (TypeError, ValueError):
            pass

    parsed = parse_globo_team_payload(glb_data)
    summary["globo_starters_ids"] = parsed.get("starters_ids", [])
    summary["globo_captain_id"] = parsed.get("cap_id")
    summary["globo_super_sub_id"] = parsed.get("super_sub_id")


@st.cache_data(ttl=120, show_spinner=False)
def fetch_account_summary_cached(token: str, public_team_id: int | None):
    """Busca resumo da conta Globo (autenticada ou pública) com cache de 2 min."""
    config = load_config()
    api = CartolaAPI(config)
    default_name = config.get("team_profile", {}).get("default_team_name", "M1TOS EC")
    summary = {
        "team_name": default_name,
        "patrimonio": float(config.get("defaults", {}).get("budget", 136.94)),
        "escudo_url": "",
        "foto_perfil": "",
        "user_glb_team": None,
        "connected_ok": False,
        "rodada_time_id": None,
        "globo_starters_ids": [],
        "globo_captain_id": None,
        "globo_super_sub_id": None,
    }

    if token:
        try:
            user_glb_team = api.get_user_team(token)
            if user_glb_team:
                summary["user_glb_team"] = user_glb_team
                summary["connected_ok"] = True
                _populate_summary_from_payload(summary, user_glb_team)
                return summary
        except Exception as exc:
            logger.warning("Erro ao consultar conta Globo autenticada: %s", exc)

    if public_team_id:
        try:
            pub_team = api.get_public_team(int(public_team_id))
            if pub_team:
                _populate_summary_from_payload(summary, pub_team)
        except Exception as exc:
            logger.warning("Erro ao consultar time público %s: %s", public_team_id, exc)

    return summary


def _clear_custom_edits():
    for k in (
        "custom_starters_df",
        "custom_reserves",
        "custom_super_sub_pos",
        "select_captain_change",
        "quick_captain_id_select",
        "quick_super_sub_pos_select",
        "quick_super_sub_select_v2",
    ):
        st.session_state.pop(k, None)


def _resolve_live_token(active_token: str) -> str:
    """Retorna o token ativo válido, renovando via refresh_token OIDC ou recorrendo aos fallbacks salvos."""
    sess = st.session_state.get("cartola_session")
    if isinstance(sess, dict) and sess.get("token"):
        fresh = AuthManager.ensure_fresh_session(sess)
        if fresh and fresh.get("token"):
            st.session_state["cartola_session"] = fresh
            st.session_state["cartola_token"] = fresh["token"]
            return fresh["token"]

    if active_token:
        rem = get_jwt_remaining_seconds(active_token)
        if rem is None or rem > 0:
            return active_token

    loaded = AuthManager.load_active_session()
    if loaded and loaded.get("token"):
        st.session_state["cartola_session"] = loaded
        st.session_state["cartola_token"] = loaded["token"]
        return loaded["token"]

    try:
        if hasattr(st, "secrets"):
            sec_tok = st.secrets.get("cartola_token", "")
            if sec_tok:
                auth_h, _, _ = AuthManager.parse_token_input(sec_tok)
                rem_sec = get_jwt_remaining_seconds(auth_h)
                if auth_h and (rem_sec is None or rem_sec > 0):
                    return auth_h
    except Exception:
        pass
    return ""


def _format_market_pill(status_mercado: int, rodada: int | str) -> tuple[str, str]:
    if status_mercado == 1:
        return f"🟢 Mercado Aberto • R{rodada}", "#34d399"
    if status_mercado == 2:
        return f"🔴 Mercado Fechado • R{rodada}", "#f87171"
    if status_mercado == 6:
        return f"⚙️ Em Apuração • R{rodada}", "#fbbf24"
    return f"🟡 Status {status_mercado} • R{rodada}", "#fbbf24"


def main():
    # 0. Gate de Autenticação Fail-Closed (Senha Mestra)
    if not require_app_auth():
        return

    # Exibir aviso persistido da última ação após rerun
    last_notice = st.session_state.pop("last_action_notice", None)
    if last_notice:
        kind, msg = last_notice
        if kind == "success":
            st.toast(msg, icon="✅")
        elif kind == "warning":
            st.toast(msg, icon="⚠️")

    is_guest = st.session_state.get("guest_mode", False)
    is_logged_out = st.session_state.get("logged_out", False)

    if is_logged_out:
        session_data = None
        st.session_state["cartola_session"] = None
        st.session_state["cartola_token"] = ""
        has_active_auth = False
    else:
        session_data = st.session_state.get("cartola_session")
        if session_data:
            fresh_sess = AuthManager.ensure_fresh_session(session_data)
            if fresh_sess:
                session_data = fresh_sess
                st.session_state["cartola_session"] = fresh_sess
                st.session_state["cartola_token"] = fresh_sess.get("token", "")
            else:
                session_data = None
                st.session_state["cartola_session"] = None
                st.session_state["cartola_token"] = ""
                st.session_state["guest_mode"] = True
                is_guest = True
                st.toast("⏱️ Token da Globo expirou — renove na barra lateral para escalar/sincronizar.", icon="⚠️")
        else:
            session_data = AuthManager.load_active_session()
            if session_data:
                st.session_state["cartola_session"] = session_data
                st.session_state["cartola_token"] = session_data.get("token", "")

        has_active_auth = bool(session_data or st.session_state.get("cartola_token"))

    if not has_active_auth and not is_guest:
        render_login_screen()
        return

    st.html(
        '<div class="main-header">🛡️ M1TOS EC • Cartola Pro</div>'
        '<div class="sub-header">Otimizador Tático Inteligente com Pontuação Esperada (xP), Campinho 2D & Reserva de Luxo</div>'
    )

    try:
        force_refresh_once = bool(st.session_state.pop("force_api_refresh", False))
        config, mercado_data, partidas_data, mercado_status = load_app_data(force_refresh=force_refresh_once)
        api = CartolaAPI(config)
        scorer = Scorer(config)
        optimizer = TeamOptimizer(config)

        raw_live_round = mercado_status.get("rodada_atual") or partidas_data.get("rodada")
        try:
            live_round = int(raw_live_round) if raw_live_round and str(raw_live_round) != "?" else None
        except (TypeError, ValueError):
            live_round = None
        status_mercado = int(mercado_status.get("status_mercado", 1) or 1)

        team_profile_cfg = config.get("team_profile", {})
        public_team_id = None
        try:
            if hasattr(st, "secrets") and st.secrets.get("public_team_id"):
                public_team_id = int(st.secrets["public_team_id"])
            elif team_profile_cfg.get("public_team_id"):
                public_team_id = int(team_profile_cfg["public_team_id"])
        except Exception:
            public_team_id = team_profile_cfg.get("public_team_id")

        active_token = st.session_state.get("cartola_token", "")
        if session_data and not active_token:
            active_token = session_data.get("token", "")

        account_summary = fetch_account_summary_cached(active_token, public_team_id)
        team_name_disp = (
            account_summary.get("team_name")
            or (session_data.get("team_name") if session_data else None)
            or team_profile_cfg.get("default_team_name", "M1TOS EC")
        )
        patrimonio_real = float(account_summary.get("patrimonio", 136.94))
        escudo_real_url = account_summary.get("escudo_url") or (
            session_data.get("url_escudo_svg", "") if session_data else ""
        )

        # Descobrir rodadas consultáveis combinando salvos + rodada viva + histórico público Globo
        saved_rounds = get_saved_rounds()
        consultable_set = set(saved_rounds)
        if live_round:
            consultable_set.add(live_round)
            if public_team_id or active_token:
                for r_hist in range(max(1, live_round - 8), live_round + 1):
                    consultable_set.add(r_hist)
        consultable_rounds = sorted(consultable_set, reverse=True) or [live_round or 1]

        # Determinar se existe time oficial salvo/confirmado para a rodada viva
        glb_rodada_time_id = account_summary.get("rodada_time_id")
        has_live_team = bool(
            live_round
            and (
                (live_round in saved_rounds)
                or (glb_rodada_time_id is not None and str(glb_rodada_time_id) == str(live_round))
            )
        )

        # Resolução inicial inteligente (evita prender usuário na Rodada 32 quando nova rodada está aberta)
        if "app_mode_radio" not in st.session_state:
            if live_round and status_mercado == 1 and not has_live_team:
                st.session_state["app_mode_radio"] = "simulador"
            else:
                st.session_state["app_mode_radio"] = "oficial"

        if "selected_official_round" not in st.session_state or (
            st.session_state["selected_official_round"] not in consultable_rounds
        ):
            if live_round and (has_live_team or status_mercado != 1):
                st.session_state["selected_official_round"] = live_round
            else:
                st.session_state["selected_official_round"] = consultable_rounds[0]

        with st.sidebar:
            # 1. BLOCO 1: MEU CLUBE & MERCADO
            jwt_rem_sec = get_jwt_remaining_seconds(active_token) if active_token else None
            is_jwt_expired = jwt_rem_sec is not None and jwt_rem_sec <= 0
            has_auto_refresh = bool(session_data and session_data.get("refresh_token"))

            status_color = "#38bdf8" if (active_token and account_summary.get("connected_ok")) else ("#f87171" if is_jwt_expired else "#f59e0b")
            status_text = (
                "🟢 CONECTADO À GLOBO"
                if (active_token and account_summary.get("connected_ok"))
                else ("🔴 TOKEN EXPIRADO (RENOVE ABAIXO)" if is_jwt_expired else ("🟠 TOKEN INVÁLIDO / EXPIRADO" if active_token else "🟡 MODO SIMULADOR / PÚBLICO"))
            )
            ttl_pill_html = ""
            if active_token:
                if jwt_rem_sec is None:
                    ttl_lbl, ttl_col = "🔑 Sessão Globo Ativa", "#38bdf8"
                elif jwt_rem_sec > 600:
                    ttl_lbl, ttl_col = f"⏱️ Token válido por {jwt_rem_sec // 60} min", "#34d399"
                elif jwt_rem_sec > 0:
                    ttl_lbl, ttl_col = f"⚠️ Expira em {max(1, jwt_rem_sec // 60)} min", "#fbbf24"
                else:
                    ttl_lbl, ttl_col = f"🔴 Expirado há {max(1, abs(jwt_rem_sec) // 60)} min", "#f87171"
                if has_auto_refresh:
                    ttl_lbl += " • 🔄 Auto-Refresh"
                ttl_pill_html = (
                    f'<div class="market-status-pill" style="color:{ttl_col};border-color:{ttl_col}55;">'
                    f'{esc(ttl_lbl)}</div><br/>'
                )

            mkt_label, mkt_color = _format_market_pill(status_mercado, live_round or "?")
            safe_escudo = safe_url(escudo_real_url)
            shield_html = (
                f'<img src="{safe_escudo}" class="team-shield-img"/>'
                if safe_escudo
                else '<div class="team-shield">🏆</div>'
            )

            st.html(
                f"""
                <div class="team-profile-card">
                    {shield_html}
                    <div class="team-title">{esc(team_name_disp)}</div>
                    <div class="team-subtitle">Cartola FC • Temporada 2026</div>
                    <div class="market-status-pill" style="background:rgba(56,189,248,0.15);color:#38bdf8;border:1px solid rgba(56,189,248,0.3);">💰 PATRIMÔNIO: C$ {patrimonio_real:.2f}</div><br/>
                    <div class="market-status-pill" style="color:{mkt_color};border-color:{mkt_color}55;">{esc(mkt_label)}</div><br/>
                    {ttl_pill_html}
                    <div style="font-size:0.74rem; color:{status_color}; margin-top:4px; font-weight:700; text-align:center;">{esc(status_text)}</div>
                </div>
                """
            )

            if active_token:
                sb_c1, sb_c2 = st.columns(2)
                with sb_c1:
                    if st.button(
                        "📥 Sincronizar",
                        use_container_width=True,
                        key="btn_sync_sidebar",
                        help="Puxa o time salvo na sua conta do Cartola FC",
                    ):
                        st.session_state["trigger_sync_globo"] = True
                        st.rerun()
                with sb_c2:
                    if st.button("🚪 Desconectar", use_container_width=True, key="btn_logout_sidebar"):
                        AuthManager.logout()
                        st.session_state["cartola_session"] = None
                        st.session_state["cartola_token"] = ""
                        st.session_state["logged_out"] = True
                        st.session_state["guest_mode"] = False
                        st.rerun()
            else:
                if st.button("🔐 Conectar Conta Globo", type="primary", use_container_width=True, key="btn_login_sidebar"):
                    st.session_state["guest_mode"] = False
                    st.session_state["logged_out"] = False
                    st.rerun()

            with st.expander("🔑 Renovar Token da Globo", expanded=False):
                st.caption("Cole o `Bearer eyJ...` novo (dê F5 no site do Cartola antes!) ou o JSON da rota `token` para Auto-Refresh:")
                token_in = st.text_area(
                    "Novo Bearer Token ou JSON OIDC:",
                    height=85,
                    key="sidebar_token_renewal_input",
                    placeholder='Bearer eyJ... ou {"access_token":"...","refresh_token":"..."}',
                )
                if st.button("🔄 Validar e Salvar Novo Token", use_container_width=True, key="btn_apply_token"):
                    auth_in, glbid_in, ref_in = AuthManager.parse_token_input(token_in)
                    rem_in = get_jwt_remaining_seconds(auth_in)
                    if not auth_in:
                        st.warning("⚠️ Cole o token antes de atualizar.")
                    elif rem_in is not None and rem_in <= 0 and not ref_in:
                        st.error(
                            f"❌ Este token já expirou há {max(1, abs(rem_in) // 60)} min! "
                            "Aperte **F5** na aba do Cartola antes de copiar o `Authorization`."
                        )
                    else:
                        sess_cand = {
                            "email": session_data.get("email", "usuario@cartola.pro")
                            if session_data
                            else "usuario@cartola.pro",
                            "token": auth_in,
                            "glbid": glbid_in,
                            "refresh_token": ref_in,
                            "authenticated_at": datetime.now().isoformat(),
                        }
                        fresh_in = AuthManager.ensure_fresh_session(sess_cand)
                        if fresh_in:
                            auth_in = fresh_in["token"]
                            glbid_in = fresh_in.get("glbid", glbid_in)
                            ref_in = fresh_in.get("refresh_token", ref_in)

                        valid_t, team_t = AuthManager.validate_token(auth_in, glbid=glbid_in)
                        if valid_t:
                            new_team_name = team_t.get("nome", team_name_disp) if team_t else team_name_disp
                            new_patrimonio = float(team_t.get("patrimonio", patrimonio_real)) if team_t else patrimonio_real
                            sess_update = {
                                "email": session_data.get("email", "usuario@cartola.pro")
                                if session_data
                                else "usuario@cartola.pro",
                                "token": auth_in,
                                "glbid": glbid_in,
                                "refresh_token": ref_in,
                                "authenticated_at": datetime.now().isoformat(),
                                "team_name": new_team_name,
                                "patrimonio": new_patrimonio,
                                "foto_perfil": team_t.get("foto_perfil", "") if team_t else "",
                                "url_escudo_svg": team_t.get("url_escudo_svg", "") if team_t else "",
                            }
                            _, saved_cloud, cloud_err = AuthManager.save_session(sess_update, save_to_cloud=True)
                            st.session_state["cartola_session"] = sess_update
                            st.session_state["cartola_token"] = auth_in
                            st.session_state["logged_out"] = False
                            st.session_state["guest_mode"] = False
                            st.cache_data.clear()
                            rem_final = get_jwt_remaining_seconds(auth_in)
                            ttl_txt = f" ({rem_final // 60} min restantes)" if rem_final and rem_final > 0 else ""
                            msg = f"✅ Token renovado para {new_team_name}{ttl_txt}!"
                            if not saved_cloud and cloud_err == "readonly":
                                msg += " (Salvo localmente; GSheets em leitura)."
                            st.session_state["last_action_notice"] = ("success", msg)
                            st.rerun()
                        else:
                            st.error("❌ Token inválido ou expirado. Dê F5 no site do Cartola e tente novamente.")

            # 2. BLOCO 2: MODO & RODADA
            st.html('<div class="sidebar-section">📌 MODO & RODADA</div>')

            selected_round_preview = st.session_state.get("selected_official_round", consultable_rounds[0])
            app_mode = st.radio(
                "Modo de Operação:",
                options=["oficial", "simulador"],
                format_func=lambda x: (
                    f"🛡️ Time Oficial (R{selected_round_preview})"
                    if x == "oficial"
                    else f"🤖 Simulador (R{live_round or '?'})"
                ),
                key="app_mode_radio",
                help="No Time Oficial você acompanha a escalação da rodada selecionada; no Simulador você otimiza um novo time.",
            )

            official_round = selected_round_preview
            if app_mode == "oficial":
                chosen_round = st.selectbox(
                    "Rodada Consultada:",
                    options=consultable_rounds,
                    index=consultable_rounds.index(selected_round_preview)
                    if selected_round_preview in consultable_rounds
                    else 0,
                    format_func=lambda r: (
                        f"Rodada {r} (Atual • Globo)"
                        if live_round and int(r) == int(live_round)
                        else (f"Rodada {r} (Salva)" if r in saved_rounds else f"Rodada {r} (API Globo)")
                    ),
                    key="sidebar_round_selectbox",
                )
                if chosen_round != selected_round_preview:
                    st.session_state["selected_official_round"] = chosen_round
                    _clear_custom_edits()
                    st.rerun()
                official_round = chosen_round

            # 3. BLOCO 3: ESTRATÉGIA DO OTIMIZADOR
            strategies_cfg = config.get("strategies", {})
            strategy_mode = "mitada"
            budget = float(patrimonio_real)

            if app_mode == "simulador":
                st.html('<div class="sidebar-section">📋 ESTRATÉGIA DO OTIMIZADOR</div>')
                strategy_mode = st.selectbox(
                    "Perfil Estratégico:",
                    options=["mitada", "equilibrado", "valorizacao"],
                    format_func=lambda k: strategies_cfg.get(k, {}).get("label", k.title()),
                    index=0,
                    help="Mitada busca teto explosivo; Regularidade foca em xP consistente; Valorização prioriza ganho de cartoletas.",
                    key="sidebar_strategy_mode",
                )
                budget = st.number_input(
                    "💰 Orçamento / Cofre (C$):",
                    min_value=10.0,
                    max_value=1000.0,
                    value=min(1000.0, max(10.0, round(float(patrimonio_real), 2))),
                    step=1.0,
                    help="Valor máximo em cartoletas para montar o time.",
                    key="sidebar_budget_input",
                )
                available_formations = ["auto"] + list(config.get("formations", {}).keys())
                formation_option = st.selectbox(
                    "Esquema Tático:",
                    options=available_formations,
                    format_func=lambda x: (
                        "⭐ Automática (Melhor das 7)" if x == "auto" else f"Formação {x}"
                    ),
                    index=0,
                    help="A opção Automática testa todas as 7 formações oficiais e escolhe a melhor para a estratégia.",
                    key="sidebar_formation_select",
                )
                max_per_club = st.slider(
                    "Máx. Jogadores por Clube:",
                    min_value=2,
                    max_value=7,
                    value=int(config.get("defaults", {}).get("max_players_per_club", 5)),
                    key="sidebar_max_club_slider",
                )
                avoid_conflict = st.checkbox(
                    "🛡️ Evitar Ataque vs Defesa (Proteção SG)",
                    value=bool(config.get("defaults", {}).get("avoid_attack_vs_defense_conflict", True)),
                    key="sidebar_avoid_conflict",
                )

                tactical_sig = (round(float(budget), 2), formation_option, max_per_club, avoid_conflict, strategy_mode)
                last_sig = st.session_state.get("last_tactical_signature")
                if last_sig is not None and last_sig != tactical_sig and st.session_state.get("custom_mode_owner") == "simulador":
                    _clear_custom_edits()
                st.session_state["last_tactical_signature"] = tactical_sig
            else:
                formation_option = "4-3-3"
                max_per_club = int(config.get("defaults", {}).get("max_players_per_club", 5))
                avoid_conflict = True

            # 4. BLOCO 4: DADOS, NUVEM & EXPORTAÇÃO
            st.html('<div class="sidebar-section">🔄 DADOS & NUVEM</div>')
            if st.button("🔄 Atualizar Mercado & Conta", use_container_width=True, key="btn_force_refresh_sidebar"):
                st.session_state["force_api_refresh"] = True
                st.session_state["last_manual_refresh"] = datetime.now().strftime("%H:%M:%S")
                st.toast("Atualizando dados ao vivo da Globo...", icon="📡")
                st.rerun()

            if st.session_state.get("last_manual_refresh"):
                st.caption(f"Última atualização manual: {st.session_state['last_manual_refresh']}")

            export_sidebar_placeholder = st.sidebar.empty()

            if is_gsheets_configured():
                if has_gsheets_write_permission():
                    st.success("🟢 Google Sheets (CRUD Ativo)", icon="☁️")
                else:
                    st.warning("🟠 Google Sheets (Somente Leitura)", icon="☁️")
                    with st.expander("🔧 Como ativar Escrita (CRUD)"):
                        st.markdown(
                            "Seu `secrets.toml` possui apenas a URL pública (`spreadsheet`), permitindo **leitura** apenas. "
                            "Para gravar escalações e token criptografado na nuvem:\n"
                            "1. Crie uma **Service Account** no Google Cloud e ative a API Google Sheets.\n"
                            "2. Compartilhe a planilha privada como **Editor** apenas com o `client_email`.\n"
                            "3. Adicione no `[connections.gsheets]` dos **Secrets**:"
                        )
                        st.code(
                            '[connections.gsheets]\n'
                            'spreadsheet = "URL_DA_PLANILHA"\n'
                            'type = "service_account"\n'
                            'project_id = "seu-projeto"\n'
                            'private_key_id = "..."\n'
                            'private_key = "-----BEGIN PRIVATE KEY-----\\n...\\n-----END PRIVATE KEY-----\\n"\n'
                            'client_email = "bot@seu-projeto.iam.gserviceaccount.com"',
                            language="toml",
                        )
            else:
                st.info("💾 Armazenamento Local Ativo", icon="💾")

            backup_expander_placeholder = st.sidebar.empty()

            if st.button("🔒 Trancar Painel", use_container_width=True, key="btn_lock_panel"):
                st.session_state["app_authenticated"] = False
                st.rerun()

            st.html(
                '<div class="sidebar-footer">M1TOS EC • MILP + Dark Pro<br>© 2026 Cartola Bot Pro</div>'
            )

        rodada_num = live_round or partidas_data.get("rodada", "?")

        # Sincronização explícita disparada pela sidebar
        if st.session_state.get("trigger_sync_globo"):
            st.session_state["trigger_sync_globo"] = False
            token_to_use = _resolve_live_token(active_token)
            with st.spinner("📥 Sincronizando escalação diretamente da Globo..."):
                sync_ok, sync_msg = sync_team_from_globo(
                    api,
                    token_to_use,
                    rodada_num,
                    mercado_data,
                    partidas_data,
                    scorer,
                    formations_cfg=config.get("formations"),
                )
                if sync_ok:
                    st.cache_data.clear()
                    st.session_state["last_action_notice"] = ("success", sync_msg)
                    st.rerun()
                else:
                    st.error(f"❌ {sync_msg}")

        # Resolver dados do Time Oficial na rodada consultada (Snapshot salvo -> API Globo -> Público)
        official_data = None
        if app_mode == "oficial":
            official_data = fetch_team_for_round(
                api=api,
                token=active_token,
                public_team_id=public_team_id,
                target_round=int(official_round),
                live_round=live_round,
                status_mercado=status_mercado,
                mercado_data=mercado_data,
                partidas_data=partidas_data,
                scorer=scorer,
                formations_cfg=config.get("formations"),
            )
            if not official_data:
                official_data = {
                    "rodada": official_round,
                    "formation": "4-3-3",
                    "starters_ids": [],
                    "captain_id": 0,
                    "reserves_ids": {},
                    "super_sub_pos": "Atacante",
                }
        else:
            official_data = {
                "rodada": rodada_num,
                "formation": formation_option if formation_option != "auto" else "4-3-3",
                "starters_ids": [],
                "captain_id": 0,
                "reserves_ids": {},
                "super_sub_pos": "Atacante",
            }

        official_starters_ids = official_data.get("starters_ids", [])
        official_captain_id = official_data.get("captain_id", 0)
        official_reserves_ids = official_data.get("reserves_ids", {})
        official_super_sub_pos = official_data.get("super_sub_pos", "Atacante")

        # Preencher expander de Backup/Restauração agora que official_data está pronto
        with backup_expander_placeholder.expander("📥 Backup & Restauração (.json)"):
            curr_team_json = json.dumps(official_data, indent=2, ensure_ascii=False)
            st.download_button(
                label=f"💾 Baixar Escalação R{official_round} (.json)",
                data=curr_team_json,
                file_name=f"escalacao_m1tos_rodada_{official_round}.json",
                mime="application/json",
                use_container_width=True,
            )
            uploaded_json = st.file_uploader("Restaurar arquivo .json:", type=["json"], key="upload_backup_team")
            if uploaded_json is not None:
                raw_bytes = uploaded_json.getvalue()
                file_sha = hashlib.sha256(raw_bytes).hexdigest()
                if st.session_state.get("last_uploaded_backup_sha256") != file_sha:
                    try:
                        r_num, restored_data, target_hist_path = validate_backup_payload(
                            raw_bytes, historico_dir=HISTORICO_DIR
                        )
                        os.makedirs(HISTORICO_DIR, exist_ok=True)
                        with open(target_hist_path, "w", encoding="utf-8") as f:
                            json.dump(restored_data, f, indent=2, ensure_ascii=False)
                        with open(OFFICIAL_FILE, "w", encoding="utf-8") as f:
                            json.dump(restored_data, f, indent=2, ensure_ascii=False)
                        st.session_state["last_uploaded_backup_sha256"] = file_sha
                        st.session_state["selected_official_round"] = r_num
                        st.session_state["app_mode_radio"] = "oficial"
                        _clear_custom_edits()
                        st.session_state["last_action_notice"] = (
                            "success",
                            f"✅ Escalação da Rodada {r_num} restaurada com sucesso!",
                        )
                        st.rerun()
                    except Exception as exc:
                        st.session_state["last_uploaded_backup_sha256"] = file_sha
                        st.error(f"Arquivo inválido: {exc}")

        target_ids = (official_starters_ids + list(official_reserves_ids.values())) if app_mode == "oficial" else None
        with st.spinner("Processando dados dos atletas e confrontos..."):
            df = scorer.process_data(mercado_data, partidas_data, target_athlete_ids=target_ids)

            if df.empty:
                st.error("Nenhum atleta disponível para processamento.")
                return

            all_formations_summary = None

            if app_mode == "oficial":
                if live_round and int(official_round) != int(live_round):
                    st.info(
                        f"📜 **Histórico Oficial (Rodada {official_round})** — A rodada atual na Globo é a **Rodada {live_round}**. "
                        "Use o **Simulador** na barra lateral para montar a escalação atual!"
                    )
                elif official_data.get("_source") == "globo_api":
                    st.success(f"🛡️ **Time Oficial (Rodada {official_round})** — Sincronizado diretamente da API da Globo.")
                else:
                    st.success(f"🛡️ **Time Oficial (Rodada {official_round})** — Escalação salva em histórico.")

                if official_data.get("starters"):
                    selected_df = pd.DataFrame(official_data["starters"])
                    reservas = {pos: pd.Series(r) for pos, r in official_data.get("reserves", {}).items()}
                elif official_starters_ids:
                    selected_df = df[df["ID"].isin(official_starters_ids)].copy()
                    selected_df["Is_Capitao"] = selected_df["ID"] == official_captain_id
                    reservas = {}
                    for pos, r_id in official_reserves_ids.items():
                        r_sub = df[df["ID"] == r_id]
                        if not r_sub.empty:
                            r_series = r_sub.iloc[0].copy()
                            starter_pos = selected_df[selected_df["Posicao"] == pos]
                            non_cap = starter_pos[starter_pos["ID"] != official_captain_id]
                            worst_xp = float(non_cap["Media_Ajustada"].min()) if not non_cap.empty else 0.0
                            r_series["Worst_Starter_XP"] = worst_xp
                            r_xp = float(r_series.get("Media_Ajustada", 0.0) or 0.0)
                            r_up = float(r_series.get("Upside", r_xp) or r_xp)
                            gain = TeamOptimizer.compute_luxury_gain(
                                pos=pos,
                                res_xp=r_xp,
                                res_upside=r_up,
                                sg_prob_pct=r_series.get("SG_Prob"),
                                worst_target_xp=worst_xp,
                                n_non_cap_starters=len(non_cap),
                            )
                            r_series["Expected_Gain"] = gain
                            r_series["Luxury_Gain"] = gain
                            reservas[pos] = r_series
                else:
                    st.warning(
                        f"⚠️ Nenhuma escalação oficial encontrada para a Rodada {official_round}. "
                        "Mude para o **Simulador** ou clique em **📥 Puxar da Globo**."
                    )
                    return

                chosen_formation = official_data.get("formation") or infer_formation(
                    selected_df, config.get("formations")
                )
            else:
                optimizer.avoid_attack_vs_defense_conflict = avoid_conflict
                if formation_option == "auto":
                    chosen_formation, selected_df, _, all_formations_summary = optimizer.optimize_best_formation(
                        df,
                        budget=budget,
                        max_players_per_club=max_per_club,
                        avoid_attack_vs_defense_conflict=avoid_conflict,
                        strategy_mode=strategy_mode,
                    )
                else:
                    chosen_formation = formation_option
                    selected_df = optimizer.optimize(
                        df,
                        budget=budget,
                        formation_name=chosen_formation,
                        max_players_per_club=max_per_club,
                        avoid_attack_vs_defense_conflict=avoid_conflict,
                        strategy_mode=strategy_mode,
                    )

                if selected_df is None or selected_df.empty:
                    st.error(
                        "Não foi possível montar um time completo com esse orçamento e restrições. "
                        "Aumente o orçamento ou selecione Formação Automática."
                    )
                    return

                cap_init = (
                    int(selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"])
                    if "Is_Capitao" in selected_df.columns and selected_df["Is_Capitao"].any()
                    else int(selected_df.iloc[0]["ID"])
                )
                reservas = optimizer.get_reservas(df, selected_df, captain_id=cap_init)

            # Aplicar edições manuais de sessão
            has_draft_edits = False
            if "custom_starters_df" in st.session_state and st.session_state.get("custom_mode_owner") == app_mode:
                selected_df = st.session_state["custom_starters_df"]
                has_draft_edits = True
                chosen_formation = infer_formation(selected_df, config.get("formations"))
                cap_tmp = (
                    int(selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"])
                    if "Is_Capitao" in selected_df.columns and selected_df["Is_Capitao"].any()
                    else None
                )
                reservas = optimizer.get_reservas(df, selected_df, captain_id=cap_tmp)

        reservas = reservas or {}
        if "custom_reserves" in st.session_state and st.session_state.get("custom_mode_owner") == app_mode:
            has_draft_edits = True
            reservas = dict(reservas)
            for pos_name, r_cand in st.session_state["custom_reserves"].items():
                reservas[pos_name] = r_cand

        if "custom_super_sub_pos" in st.session_state:
            has_draft_edits = True

        # Identificação segura de Capitão por ID (excluindo Técnico)
        non_coach_df = selected_df[selected_df["Posicao"] != "Técnico"]
        cap_pool_df = non_coach_df if not non_coach_df.empty else selected_df
        if "Is_Capitao" in cap_pool_df.columns and cap_pool_df["Is_Capitao"].any():
            capitao_row = cap_pool_df[cap_pool_df["Is_Capitao"]].iloc[0]
        else:
            capitao_row = cap_pool_df.sort_values(by="Media_Ajustada", ascending=False).iloc[0]

        captain_id = int(capitao_row["ID"])
        capitao_nome = str(capitao_row["Nome"])
        capitao_extra = float(capitao_row["Media_Ajustada"]) * 0.5
        total_xp = float(selected_df["Media_Ajustada"].sum() + capitao_extra)
        total_cost = float(selected_df["Preco"].sum())
        budget_left = float(budget) - total_cost

        # Controles Rápidos: Capitão (por ID, sem Técnico), Reserva de Luxo & Reset
        with st.container():
            ctrl_c1, ctrl_c2, ctrl_c3 = st.columns([3, 3, 2])
            with ctrl_c1:
                cap_options_ids = [int(x) for x in cap_pool_df["ID"].tolist()]
                cap_map = {int(row["ID"]): row for _, row in cap_pool_df.iterrows()}
                cap_idx = cap_options_ids.index(captain_id) if captain_id in cap_options_ids else 0
                new_cap_id = st.selectbox(
                    "👑 Capitão (1.5x Pontos):",
                    options=cap_options_ids,
                    index=cap_idx,
                    format_func=lambda cid, cmap=cap_map: (
                        f"{cmap[int(cid)]['Nome']} ({cmap[int(cid)]['Clube']} • xP {float(cmap[int(cid)]['Media_Ajustada']):.2f})"
                        if int(cid) in cmap
                        else str(cid)
                    ),
                    key="quick_captain_id_select",
                )
                if int(new_cap_id) != captain_id:
                    updated_df = selected_df.copy()
                    updated_df["Is_Capitao"] = updated_df["ID"].astype(int) == int(new_cap_id)
                    st.session_state["custom_starters_df"] = updated_df
                    st.session_state["custom_mode_owner"] = app_mode
                    st.rerun()

            with ctrl_c2:
                replaced_gk_super_sub = False
                if reservas:
                    all_reservas = {k: v for k, v in reservas.items() if hasattr(v, "get")}
                    sub_res_keys = list(all_reservas.keys())
                    outfield_res_keys = [k for k in sub_res_keys if k != "Goleiro"]
                    auto_best_super = optimizer.select_best_super_sub(all_reservas, selected_df, captain_id=captain_id)

                    if app_mode == "oficial" and official_super_sub_pos in sub_res_keys:
                        if official_super_sub_pos == "Goleiro" and outfield_res_keys:
                            default_super_pos = auto_best_super or outfield_res_keys[0]
                            replaced_gk_super_sub = True
                            has_draft_edits = True
                        else:
                            default_super_pos = official_super_sub_pos
                    else:
                        default_super_pos = auto_best_super or (sub_res_keys[0] if sub_res_keys else "Atacante")

                    if "custom_super_sub_pos" not in st.session_state:
                        if st.session_state.get("quick_super_sub_select_v2") == "Goleiro" and outfield_res_keys:
                            st.session_state.pop("quick_super_sub_select_v2", None)

                    super_sub_pos_chosen = st.session_state.get("custom_super_sub_pos", default_super_pos)
                    if super_sub_pos_chosen not in sub_res_keys:
                        super_sub_pos_chosen = auto_best_super or (sub_res_keys[0] if sub_res_keys else "Meia")

                    curr_res_idx = sub_res_keys.index(super_sub_pos_chosen) if super_sub_pos_chosen in sub_res_keys else 0
                    chosen_pos = st.selectbox(
                        "⭐ Reserva de Luxo (Banco):",
                        options=sub_res_keys,
                        index=curr_res_idx,
                        format_func=lambda p_key, ares=all_reservas: (
                            f"{ares[p_key].get('Nome')} ({p_key} - {ares[p_key].get('Clube')} • "
                            f"+{float(ares[p_key].get('Luxury_Gain', ares[p_key].get('Expected_Gain', 0))):.2f})"
                            if p_key in ares
                            else str(p_key)
                        ),
                        key="quick_super_sub_select_v2",
                    )
                    if chosen_pos != super_sub_pos_chosen:
                        st.session_state["custom_super_sub_pos"] = chosen_pos
                        st.rerun()
                else:
                    super_sub_pos_chosen = "Atacante"

            with ctrl_c3:
                st.write("")
                st.write("")
                if has_draft_edits:
                    if st.button("⏪ Resetar Modificações", use_container_width=True, key="btn_reset_custom_team"):
                        _clear_custom_edits()
                        st.rerun()

        super_sub_id = None
        super_sub_name = ""
        if reservas and super_sub_pos_chosen in reservas and hasattr(reservas[super_sub_pos_chosen], "get"):
            r_active = reservas[super_sub_pos_chosen]
            super_sub_id = int(r_active["ID"]) if r_active.get("ID") is not None else None
            super_sub_name = str(r_active.get("Nome", ""))

        # Cards de Resumo no Topo
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.html(
                f'<div class="metric-card"><div class="metric-title">🚀 Pontuação Esperada</div>'
                f'<div class="metric-value">{total_xp:.2f} pts</div></div>'
            )
        with c2:
            st.html(
                f'<div class="metric-card"><div class="metric-title">💎 Custo dos Titulares</div>'
                f'<div class="metric-value">C$ {total_cost:.2f}</div></div>'
            )
        with c3:
            if budget_left < 0:
                st.html(
                    f'<div class="metric-card" style="border:1px solid #ef4444;">'
                    f'<div class="metric-title" style="color:#ef4444;">⚠️ Saldo Estourado</div>'
                    f'<div class="metric-value" style="color:#ef4444;">C$ {budget_left:.2f}</div></div>'
                )
            else:
                st.html(
                    f'<div class="metric-card"><div class="metric-title">🏦 Sobra no Caixa</div>'
                    f'<div class="metric-value">C$ {budget_left:.2f}</div></div>'
                )
        with c4:
            st.html(
                f'<div class="metric-card"><div class="metric-title">📋 Formação Tática</div>'
                f'<div class="metric-value">{esc(chosen_formation)}</div></div>'
            )

        if active_token and total_cost > patrimonio_real:
            st.warning(
                f"⚠️ **Atenção ao Cofre:** O custo dos titulares (**C$ {total_cost:.2f}**) ultrapassa o patrimônio da sua conta Globo "
                f"(**C$ {patrimonio_real:.2f}**). Ajuste o orçamento e reotimize antes de enviar."
            )

        if replaced_gk_super_sub:
            st.info(
                f"🛡️ **Reserva de Luxo ajustado automaticamente:** O time salvo tinha **Goleiro** no Reserva de Luxo "
                f"(alto risco de perda de SG) e foi redefinido para **{super_sub_pos_chosen} ({super_sub_name})**. "
                "Clique em **🚀 Salvar & Escalar no Cartola** (ou **💾 Salvar Só no App (Rascunho)**) para gravar a mudança."
            )

        # Monitor Automático de Alterações de Última Hora
        current_team_payload = {
            "starters": selected_df.to_dict(orient="records"),
            "reserves": {
                pos: (r.to_dict() if hasattr(r, "to_dict") else dict(r))
                for pos, r in (reservas or {}).items()
                if hasattr(r, "get")
            },
        }
        lineup_risks = check_lineup_risks(current_team_payload, mercado_data)
        if lineup_risks:
            mins_left = minutes_until_close(mercado_status)
            tempo_badge = f" • ⏰ Mercado fecha em **{int(mins_left)} min**" if mins_left is not None else ""
            risk_lines = "\n".join(
                f"- **[{r['role']}] {r['nome']}** ({r['clube']} - {r['posicao']}): `{r['status_nome']}`"
                for r in lineup_risks
            )
            st.error(
                f"🚨 **Alteração de Última Hora Detectada ({len(lineup_risks)} atleta(s) fora de 'Provável')**{tempo_badge}\n\n"
                f"{risk_lines}"
            )
            if st.button("🔄 Atualizar Mercado", key="btn_refresh_market_risk"):
                st.session_state["force_api_refresh"] = True
                st.rerun()

        # Barra Única de Comando
        active_round_banner = official_round if app_mode == "oficial" else rodada_num
        if has_draft_edits:
            pill_html = '<span class="mode-pill mode-pill-draft">✏️ Rascunho Modificado (Não Salvo)</span>'
        elif app_mode == "oficial":
            pill_html = f'<span class="mode-pill mode-pill-official">🛡️ Time Oficial • R{esc(active_round_banner)}</span>'
        else:
            strat_lbl = config.get("strategies", {}).get(strategy_mode, {}).get("label", strategy_mode)
            pill_html = f'<span class="mode-pill mode-pill-sim">🤖 Simulador • {esc(strat_lbl)}</span>'

        sync_pill_html = ""
        try:
            banner_round_int = int(active_round_banner) if active_round_banner != "?" else None
        except (TypeError, ValueError):
            banner_round_int = None

        if live_round and (app_mode == "simulador" or (banner_round_int is not None and banner_round_int == int(live_round))):
            if glb_rodada_time_id is not None and int(glb_rodada_time_id) < int(live_round):
                sync_pill_html = (
                    f' <span class="mode-pill" style="background:rgba(239,68,68,0.18);color:#fca5a5;border:1px solid rgba(239,68,68,0.45);">'
                    f'⚠️ NÃO ESCALADO NO CARTOLA (R{esc(live_round)}) • Conta Globo ainda na R{esc(glb_rodada_time_id)}</span>'
                )
            elif glb_rodada_time_id is not None and int(glb_rodada_time_id) == int(live_round):
                cur_ids = {int(x) for x in selected_df["ID"].tolist()}
                glb_ids = {int(x) for x in (account_summary.get("globo_starters_ids") or [])}
                glb_cap = account_summary.get("globo_captain_id")
                glb_sub = account_summary.get("globo_super_sub_id")
                same_lineup = (
                    bool(glb_ids)
                    and glb_ids == cur_ids
                    and (glb_cap is None or int(glb_cap) == int(captain_id))
                    and (not super_sub_id or (glb_sub is not None and int(glb_sub) == int(super_sub_id)))
                )
                if same_lineup:
                    sync_pill_html = (
                        f' <span class="mode-pill" style="background:rgba(16,185,129,0.18);color:#6ee7b7;border:1px solid rgba(16,185,129,0.45);">'
                        f'✅ CONFIRMADO NO CARTOLA FC • R{esc(live_round)}</span>'
                    )
                else:
                    sync_pill_html = (
                        ' <span class="mode-pill" style="background:rgba(245,158,11,0.18);color:#fcd34d;border:1px solid rgba(245,158,11,0.45);">'
                        '🟠 DIFERENTE DO CARTOLA FC • Clique em "🚀 Salvar &amp; Escalar no Cartola"</span>'
                    )

        super_sub_badge_txt = (
            f" | ⭐ Reserva de Luxo: <b>{esc(super_sub_name)} ({esc(super_sub_pos_chosen)})</b>"
            if super_sub_name
            else ""
        )
        st.html(
            f"""
            <div class="command-bar">
                <div style="margin-bottom:4px;">{pill_html}{sync_pill_html}</div>
                <div style="font-size:0.88rem;color:#e2e8f0;">
                    🛡️ <b>{esc(team_name_disp)} • Rodada {esc(active_round_banner)}</b> |
                    Projeção: <b>{total_xp:.2f} pts</b> |
                    Custo: <b>C$ {total_cost:.2f}</b> |
                    Capitão: <b>👑 {esc(capitao_nome)}</b>{super_sub_badge_txt}
                </div>
            </div>
            """
        )

        act_b1, act_b2, act_b3 = st.columns(3)
        with act_b1:
            clicked_escalar = st.button(
                "🚀 Salvar & Escalar no Cartola",
                type="primary",
                use_container_width=True,
                key="btn_main_autoscale_banner",
                disabled=(status_mercado != 1),
                help=(
                    "O mercado está fechado no momento."
                    if status_mercado != 1
                    else "Envia titulares, capitão, reservas e reserva de luxo para sua conta oficial do Cartola FC e confirma a gravação."
                ),
            )
        with act_b2:
            clicked_save_local = st.button(
                "💾 Salvar Só no App (Rascunho)",
                use_container_width=True,
                key="btn_main_save_banner",
                help="Salva apenas no histórico deste painel/Google Sheets, SEM enviar para o Cartola FC.",
            )
        with act_b3:
            clicked_pull = st.button(
                "📥 Puxar da Globo",
                use_container_width=True,
                key="btn_main_sync_banner",
                help="Importa a escalação salva no app oficial do Cartola FC",
            )

        action_feedback = st.container()
        with action_feedback:
            if clicked_save_local:
                saved_meta = save_official_team(
                    rodada=active_round_banner,
                    starters_df=selected_df,
                    captain_id=captain_id,
                    reserves_dict=reservas,
                    super_sub_pos=super_sub_pos_chosen or "Atacante",
                    formation=chosen_formation,
                )
                _clear_custom_edits()
                msg = (
                    f"💾 Rascunho da R{active_round_banner} ({chosen_formation}) salvo apenas no App/Sheets — "
                    "NÃO enviado ao Cartola FC! Use '🚀 Salvar & Escalar no Cartola' para confirmar no jogo."
                )
                if not saved_meta.get("_saved_cloud") and saved_meta.get("_cloud_error") == "readonly":
                    msg += " (Localmente; GSheets em leitura)"
                st.session_state["last_action_notice"] = ("warning", msg)
                st.rerun()

            if clicked_escalar:
                valid_lineup, val_errors = validate_lineup_rules(
                    selected_df,
                    reservas,
                    formation_name=chosen_formation,
                    formations_cfg=config.get("formations"),
                    captain_id=captain_id,
                    super_sub_id=super_sub_id,
                    max_per_club=max_per_club,
                )
                if not valid_lineup:
                    for err in val_errors:
                        st.error(f"❌ {err}")
                else:
                    token_to_use = _resolve_live_token(active_token)
                    if not token_to_use:
                        st.warning(
                            "⚠️ **Token da Globo ausente ou expirado.** Sua escalação ainda NÃO foi enviada ao Cartola FC! "
                            "Renove em **'🔑 Renovar Token da Globo'** na barra lateral e tente novamente."
                        )
                    else:
                        with st.spinner("Enviando escalação diretamente para o Cartola FC e conferindo na Globo..."):
                            success, resp_globo = api.save_time_to_globo(
                                token=token_to_use,
                                esquema_name=chosen_formation,
                                captain_id=captain_id,
                                starters_ids=selected_df["ID"].tolist(),
                                reserves_dict=reservas,
                                super_sub_id=super_sub_id,
                            )
                            handle_globo_escalacao_result(
                                success,
                                resp_globo,
                                rodada_num,
                                selected_df,
                                capitao_row,
                                reservas,
                                super_sub_pos=super_sub_pos_chosen,
                                formation=chosen_formation,
                            )

            if clicked_pull:
                token_to_use = _resolve_live_token(active_token)
                with st.spinner("📥 Sincronizando time direto da sua conta Globo..."):
                    sync_ok, sync_msg = sync_team_from_globo(
                        api,
                        token_to_use,
                        rodada_num,
                        mercado_data,
                        partidas_data,
                        scorer,
                        formations_cfg=config.get("formations"),
                    )
                    if sync_ok:
                        st.cache_data.clear()
                        st.session_state["last_action_notice"] = ("success", sync_msg)
                        st.rerun()
                    else:
                        st.error(f"❌ {sync_msg}")

        # 5 Abas Enxutas abrindo direto em 'Meu Time'
        tab_team, tab_consult, tab_market, tab_live, tab_lab = st.tabs(
            [
                "🏟️ Meu Time",
                "🔍 Consultor Tático",
                "🛒 Mercado",
                "🔴 Parciais Ao Vivo",
                "🧪 Estratégia & Backtest",
            ]
        )

        with tab_team:
            render_cards_tab(
                df=df,
                selected_df=selected_df,
                reservas=reservas,
                captain_id=captain_id,
                super_sub_pos_chosen=super_sub_pos_chosen,
                app_mode=app_mode,
            )

        with tab_consult:
            render_consult_tab(
                df=df,
                selected_df=selected_df,
                captain_id=captain_id,
                rodada_num=active_round_banner,
                budget=budget,
                max_per_club=max_per_club,
                app_mode=app_mode,
                optimizer=optimizer,
            )

        with tab_market:
            render_market_tab(df, selected_df, rodada_num, app_mode)

        with tab_live:
            pontuados, best_res_pos = render_live_tab(
                selected_df=selected_df,
                reservas=reservas,
                captain_id=captain_id,
                super_sub_pos_chosen=super_sub_pos_chosen,
                rodada_num=rodada_num,
                official_round=official_round,
                app_mode=app_mode,
                api=api,
                partidas_data=partidas_data,
            )

        with tab_lab:
            lab_mode = st.radio(
                "Ferramenta Estratégica:",
                options=["comp", "backtest"],
                format_func=lambda x: "📈 Comparativo das 7 Formações" if x == "comp" else "🧪 Backtesting & Calibração",
                horizontal=True,
                label_visibility="collapsed",
                key="lab_subview_radio",
            )
            if lab_mode == "comp":
                render_comparison_tab(
                    df=df,
                    rodada_num=rodada_num,
                    budget=budget,
                    max_per_club=max_per_club,
                    avoid_conflict=avoid_conflict,
                    strategy_mode=strategy_mode,
                    chosen_formation=chosen_formation,
                    all_formations_summary=all_formations_summary,
                    optimizer=optimizer,
                )
            else:
                render_backtest_tab(config)

        # Relatório CSV da Rodada na Sidebar (identificação por ID)
        report_rows = []
        for _, p in selected_df.iterrows():
            p_id = int(p["ID"])
            is_cap = p_id == captain_id
            xp_exp = float(p["Media_Ajustada"]) * 1.5 if is_cap else float(p["Media_Ajustada"])
            pinfo = pontuados.get(str(p_id)) if pontuados else None

            if pinfo is not None:
                pts_b = float(pinfo.get("pontuacao", 0.0) or 0.0)
                pts_r = pts_b * 1.5 if is_cap else pts_b
                diff_pts = round(pts_r - xp_exp, 2)
                if diff_pts > 0.5:
                    status_perf = "🔥 Superou xP"
                elif diff_pts < -0.5:
                    status_perf = "❄️ Ficou Abaixo"
                else:
                    status_perf = "🎯 Na Meta"
                scouts_d = ", ".join([f"{k}:{v}" for k, v in (pinfo.get("scout") or {}).items()])
            else:
                pts_r = None
                diff_pts = None
                status_perf = "⏳ Aguardando Jogo"
                scouts_d = "-"

            report_rows.append(
                {
                    "Tipo": "Titular",
                    "Posição": p["Posicao"],
                    "Jogador": f"👑 {p['Nome']} [C]" if is_cap else p["Nome"],
                    "Clube": p["Clube"],
                    "Preço (C$)": round(float(p["Preco"]), 2),
                    "xP Projetado": round(xp_exp, 2),
                    "Pontos Reais": round(pts_r, 2) if pts_r is not None else "",
                    "Saldo (Real - xP)": diff_pts if diff_pts is not None else "",
                    "Desempenho": status_perf,
                    "Scouts na Rodada": scouts_d,
                }
            )

        if reservas:
            for pos, r in reservas.items():
                if not hasattr(r, "get"):
                    continue
                is_super = pos == best_res_pos
                xp_exp = float(r.get("Media_Ajustada", 0.0) or 0.0)
                rpinfo = pontuados.get(str(int(r["ID"]))) if pontuados else None

                if rpinfo is not None:
                    pts_r = float(rpinfo.get("pontuacao", 0.0) or 0.0)
                    diff_pts = round(pts_r - xp_exp, 2)
                    status_perf = (
                        "🔥 Superou xP"
                        if diff_pts > 0.5
                        else ("❄️ Ficou Abaixo" if diff_pts < -0.5 else "🎯 Na Meta")
                    )
                    scouts_d = ", ".join([f"{k}:{v}" for k, v in (rpinfo.get("scout") or {}).items()])
                else:
                    pts_r = None
                    diff_pts = None
                    status_perf = "⏳ Aguardando Jogo"
                    scouts_d = "-"

                nome_res_disp = f"⭐ {r['Nome']} [Reserva Luxo]" if is_super else r["Nome"]
                report_rows.append(
                    {
                        "Tipo": "Reserva",
                        "Posição": r["Posicao"],
                        "Jogador": nome_res_disp,
                        "Clube": r["Clube"],
                        "Preço (C$)": round(float(r["Preco"]), 2),
                        "xP Projetado": round(xp_exp, 2),
                        "Pontos Reais": round(pts_r, 2) if pts_r is not None else "",
                        "Saldo (Real - xP)": diff_pts if diff_pts is not None else "",
                        "Desempenho": status_perf,
                        "Scouts na Rodada": scouts_d,
                    }
                )

        report_df = pd.DataFrame(report_rows)
        csv_report_data = report_df.to_csv(index=False).encode("utf-8-sig")

        with export_sidebar_placeholder.container():
            st.download_button(
                label="📥 Baixar Relatório (xP x Real)",
                data=csv_report_data,
                file_name=f"Relatorio_Desempenho_Rodada_{active_round_banner}_M1TOS_EC.csv",
                mime="text/csv",
                type="secondary",
                use_container_width=True,
            )

    except Exception:
        logger.exception("Erro no processamento principal do Cartola Bot")
        st.error(
            "❌ Ocorreu um erro interno ao processar os dados da rodada. "
            "Tente clicar em **🔄 Atualizar Mercado & Conta** na barra lateral."
        )


if __name__ == "__main__":
    main()
