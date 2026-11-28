from datetime import datetime

import pandas as pd
import streamlit as st

from cartola_bot.backtesting import save_round_snapshot
from cartola_bot.lineup_service import compute_live_effective_points, order_defensive_line
from ui.components import render_live_player_card, render_live_tactical_pitch


def _render_live_body(
    selected_df,
    reservas,
    captain_id,
    super_sub_pos_chosen,
    rodada_num,
    official_round,
    app_mode,
    api,
    partidas_data=None,
):
    active_round = official_round if app_mode == "oficial" else rodada_num

    col_l1, col_l2 = st.columns([3, 1])
    with col_l1:
        st.subheader(f"🔴 Parciais em Tempo Real • M1TOS EC (Rodada {active_round})")
    with col_l2:
        st.button("🔄 Atualizar Parciais", use_container_width=True, key="btn_refresh_live_fragment")

    try:
        pontuados_data = api.get_pontuados(active_round if active_round and active_round != "?" else None)
    except Exception:
        pontuados_data = api.get_pontuados()

    pontuados = pontuados_data.get("atletas", {}) if isinstance(pontuados_data, dict) else {}
    total_pontuados_count = len(pontuados)
    if total_pontuados_count > 0:
        save_round_snapshot(rodada=active_round, pontuados_data=pontuados_data)

    fetched_at = datetime.now().strftime("%H:%M:%S")
    if total_pontuados_count == 0:
        st.info(
            "ℹ️ Os jogos da rodada ainda não começaram ou os scouts ao vivo ainda não foram abertos pela Globo. "
            f"(Última verificação: {fetched_at})"
        )
    else:
        st.caption(
            f"📡 Dados ao vivo sincronizados com a Globo às **{fetched_at}** • "
            f"{total_pontuados_count} atletas pontuaram na Rodada {active_round}."
        )

    best_res_pos = super_sub_pos_chosen
    if not best_res_pos and reservas:
        max_upside = -1.0
        for pos, r in reservas.items():
            up = float(r.get("Luxury_Gain", r.get("Upside", r.get("Media_Ajustada", 0))) or 0)
            if up > max_upside:
                max_upside = up
                best_res_pos = pos

    live_summary = compute_live_effective_points(
        selected_df=selected_df,
        reservas=reservas,
        pontuados=pontuados,
        captain_id=captain_id,
        super_sub_pos=best_res_pos,
        partidas_data=partidas_data,
    )

    st.session_state["last_live_pontuados"] = pontuados
    st.session_state["last_live_best_res_pos"] = best_res_pos

    total_live_pts = live_summary["effective_points"]
    raw_live_pts = live_summary["raw_points"]
    jogadores_jogando = live_summary["playing_count"]
    valorizando_count = live_summary["valorizando_count"]
    desvalorizando_count = live_summary["desvalorizando_count"]

    col_metric1, col_metric2 = st.columns(2)
    with col_metric1:
        sub_raw = (
            f" • Bruta titulares: {raw_live_pts:.2f} pts"
            if abs(total_live_pts - raw_live_pts) > 0.01
            else ""
        )
        st.html(
            f"""
            <div class="metric-card" style="background:linear-gradient(135deg, #1e3a8a, #0f172a); border:2px solid #38bdf8; min-height:105px; display:flex; flex-direction:column; justify-content:center; box-sizing:border-box;">
                <div class="metric-title" style="color:#38bdf8; font-size:0.75rem;">⚡ PONTUAÇÃO PARCIAL EFETIVA</div>
                <div class="metric-value" style="font-size:1.85rem; color:#f8fafc; line-height:1.2;">{total_live_pts:.2f} <span style="font-size:1.0rem; color:#38bdf8;">pts</span></div>
                <div style="font-size:0.75rem; color:#94a3b8; margin-top:3px;">{jogadores_jogando} de 12 atletas atuaram{sub_raw}</div>
            </div>
            """
        )
    with col_metric2:
        val_pill = (
            f'<span style="color:#34d399;font-weight:800;">🟢 {valorizando_count}</span> '
            '<span style="color:#64748b;font-size:1.2rem;">/</span> '
            f'<span style="color:#f87171;font-weight:800;">🔴 {desvalorizando_count}</span>'
            if jogadores_jogando > 0
            else '<span style="color:#94a3b8;font-size:1.1rem;">Aguardando jogos</span>'
        )
        st.html(
            f"""
            <div class="metric-card" style="background:linear-gradient(135deg, #064e3b, #0f172a); border:2px solid #34d399; min-height:105px; display:flex; flex-direction:column; justify-content:center; box-sizing:border-box;">
                <div class="metric-title" style="color:#34d399; font-size:0.75rem;">📈 VALORIZAÇÃO EM TEMPO REAL</div>
                <div class="metric-value" style="font-size:1.85rem; color:#f8fafc; line-height:1.2;">{val_pill}</div>
                <div style="font-size:0.75rem; color:#94a3b8; margin-top:3px;">Atletas acima / abaixo do mínimo</div>
            </div>
            """
        )

    # Alertas das regras automáticas de banco e Reserva de Luxo
    for sw in live_summary["absence_swaps"]:
        st.info(
            f"🔄 **Substituição por Ausência ({sw['pos']}):** **{sw['out_name']}** não atuou e foi substituído por "
            f"**{sw['in_name']} (+{sw['pts_added']:.2f} pts)**."
        )

    lux = live_summary["luxury_swap"]
    if lux:
        st.success(
            f"⭐ **Reserva de Luxo Acionado ({lux['pos']})!** **{lux['in_name']} ({lux['in_pts']:.2f} pts)** superou "
            f"**{lux['out_name']} ({lux['out_pts']:.2f} pts)** e somou **+{lux['pts_added']:.2f} pts** ao time!"
        )
    elif best_res_pos and reservas and best_res_pos in reservas:
        super_res = reservas[best_res_pos]
        res_id_str = str(super_res.get("ID"))
        pts_res = float(pontuados[res_id_str].get("pontuacao", 0.0)) if res_id_str in pontuados else None
        if total_pontuados_count == 0:
            st.info(
                f"⭐ **Reserva de Luxo ({super_res.get('Posicao', best_res_pos)}):** **{super_res.get('Nome', '')}** "
                "substituirá o pior titular da posição caso pontue mais (além de cobrir eventuais ausências)."
            )
        elif pts_res is not None:
            st.caption(
                f"⭐ Reserva de Luxo (**{super_res.get('Nome', '')}** • {best_res_pos}): **{pts_res:.2f} pts** até o momento."
            )

    # Tabela detalhada de parciais
    live_rows = []
    for _, p in selected_df.iterrows():
        atleta_id = int(p["ID"])
        atleta_id_str = str(atleta_id)
        is_cap = captain_id is not None and atleta_id == int(captain_id)
        preco_p = float(p.get("Preco", 10.0) or 10.0)
        min_val_p = float(p.get("Min_Val", preco_p * 0.37) or preco_p * 0.37)

        if atleta_id_str in pontuados:
            pinfo = pontuados[atleta_id_str]
            pts_bruto = float(pinfo.get("pontuacao", 0.0) or 0.0)
            pts_calc = pts_bruto * 1.5 if is_cap else pts_bruto
            status_live = f"🟢 {pts_bruto:.2f} pts"

            diff_v = pts_bruto - min_val_p
            if diff_v >= 0:
                val_str = f"📈 Valorizando (+{diff_v:.2f} pts | Mín: {min_val_p:.2f})"
            else:
                val_str = f"📉 Desvalorizando (Faltam {abs(diff_v):.2f} pts | Mín: {min_val_p:.2f})"

            scouts_raw = pinfo.get("scout", {}) or {}
            scouts_str = ", ".join([f"{k}:{v}" for k, v in scouts_raw.items()]) if scouts_raw else "Em campo"
        else:
            pts_bruto = None
            pts_calc = 0.0
            status_live = "⏳ Aguardando jogo"
            val_str = f"⏳ Mínimo: {min_val_p:.2f} pts"
            scouts_str = "-"

        nome_disp = f"👑 {p['Nome']} [C]" if is_cap else p["Nome"]
        live_rows.append(
            {
                "Posição": p["Posicao"],
                "Jogador": nome_disp,
                "Clube": p["Clube"],
                "Status / Pontos": status_live,
                "Pontos c/ Capitão": f"{pts_calc:.2f} pts" if pts_bruto is not None else "-",
                "Valorização / Mínimo": val_str,
                "Scouts na Partida": scouts_str,
            }
        )

    live_view_mode = st.radio(
        "Visualização Ao Vivo:",
        options=["pitch", "cards", "table"],
        format_func=lambda x: (
            "🟩 Campinho 2D Ao Vivo"
            if x == "pitch"
            else ("🃏 Cards Detalhados" if x == "cards" else "📊 Tabela de Scouts")
        ),
        horizontal=True,
        label_visibility="collapsed",
        key="live_view_mode_v1",
    )

    if live_view_mode == "pitch":
        render_live_tactical_pitch(
            selected_df=selected_df,
            reservas=reservas,
            pontuados=pontuados,
            captain_id=captain_id,
            super_sub_pos=best_res_pos,
            live_summary=live_summary,
        )
    elif live_view_mode == "table":
        st.dataframe(pd.DataFrame(live_rows), use_container_width=True, hide_index=True)
    else:
        # ATAQUE AO VIVO
        atacantes = selected_df[selected_df["Posicao"] == "Atacante"]
        if not atacantes.empty:
            st.html('<div class="sector-header">⚡ ATAQUE AO VIVO</div>')
            cols_ata = st.columns(len(atacantes))
            for idx, (_, p) in enumerate(atacantes.iterrows()):
                with cols_ata[idx]:
                    pinfo = pontuados.get(str(int(p["ID"])))
                    render_live_player_card(p, pinfo=pinfo, is_captain=(int(p["ID"]) == int(captain_id)))

        # MEIO-CAMPO AO VIVO
        meias = selected_df[selected_df["Posicao"] == "Meia"]
        if not meias.empty:
            st.html('<div class="sector-header">🎯 MEIO-CAMPO AO VIVO</div>')
            cols_mei = st.columns(len(meias))
            for idx, (_, p) in enumerate(meias.iterrows()):
                with cols_mei[idx]:
                    pinfo = pontuados.get(str(int(p["ID"])))
                    render_live_player_card(p, pinfo=pinfo, is_captain=(int(p["ID"]) == int(captain_id)))

        # DEFESA AO VIVO
        defesa_raw = selected_df[selected_df["Posicao"].isin(["Lateral", "Zagueiro"])]
        if not defesa_raw.empty:
            defesa = order_defensive_line(defesa_raw)
            st.html('<div class="sector-header">🛡️ LINHA DEFENSIVA AO VIVO</div>')
            cols_def = st.columns(len(defesa))
            for idx, (_, p) in enumerate(defesa.iterrows()):
                with cols_def[idx]:
                    pinfo = pontuados.get(str(int(p["ID"])))
                    render_live_player_card(p, pinfo=pinfo, is_captain=(int(p["ID"]) == int(captain_id)))

        # GOLEIRO & TÉCNICO AO VIVO
        gol_tec = selected_df[selected_df["Posicao"].isin(["Goleiro", "Técnico"])]
        if not gol_tec.empty:
            st.html('<div class="sector-header">🧤 GOLEIRO & COMANDO TÉCNICO AO VIVO</div>')
            cols_base = st.columns([1, 1, 1, 1])
            goleiro_df = selected_df[selected_df["Posicao"] == "Goleiro"]
            tecnico_df = selected_df[selected_df["Posicao"] == "Técnico"]

            with cols_base[1]:
                if not goleiro_df.empty:
                    gp = goleiro_df.iloc[0]
                    render_live_player_card(
                        gp, pinfo=pontuados.get(str(int(gp["ID"]))), is_captain=(int(gp["ID"]) == int(captain_id))
                    )
            with cols_base[2]:
                if not tecnico_df.empty:
                    tp = tecnico_df.iloc[0]
                    render_live_player_card(tp, pinfo=pontuados.get(str(int(tp["ID"]))), is_captain=False)

        # BANCO DE RESERVAS AO VIVO (5 colunas fixas)
        if reservas:
            st.markdown("---")
            st.html('<div class="sector-header">🔄 BANCO DE RESERVAS AO VIVO</div>')
            res_cols = st.columns(5)
            for idx, pos in enumerate(["Goleiro", "Lateral", "Zagueiro", "Meia", "Atacante"]):
                with res_cols[idx]:
                    if pos in reservas and hasattr(reservas[pos], "get"):
                        r = reservas[pos]
                        is_super = pos == best_res_pos
                        rpinfo = pontuados.get(str(int(r["ID"])))
                        render_live_player_card(r, pinfo=rpinfo, is_super_sub=is_super)
                    else:
                        st.caption(f"Sem reserva ({pos})")

    if live_view_mode != "table":
        with st.expander("📊 Ver Tabela Detalhada de Parciais e Scouts", expanded=False):
            st.dataframe(pd.DataFrame(live_rows), use_container_width=True, hide_index=True)


_fragment = getattr(st, "fragment", getattr(st, "experimental_fragment", None))


if _fragment:

    @_fragment(run_every=60)
    def _live_fragment_auto(*args, **kwargs):
        _render_live_body(*args, **kwargs)

    @_fragment
    def _live_fragment_manual(*args, **kwargs):
        _render_live_body(*args, **kwargs)
else:
    _live_fragment_auto = _render_live_body
    _live_fragment_manual = _render_live_body


def render_live_tab(
    selected_df,
    reservas,
    captain_id,
    super_sub_pos_chosen,
    rodada_num,
    official_round,
    app_mode,
    api,
    partidas_data=None,
):
    """Renderiza painel ao vivo isolado via @st.fragment com auto-refresh opcional de 60s."""
    auto_refresh = st.toggle(
        "⏱️ Auto-atualizar parciais a cada 60s",
        value=False,
        key="live_auto_refresh_toggle",
        help="Atualiza apenas o bloco Ao Vivo sem recarregar o otimizador inteiro.",
    )

    if auto_refresh and _fragment:
        _live_fragment_auto(
            selected_df,
            reservas,
            captain_id,
            super_sub_pos_chosen,
            rodada_num,
            official_round,
            app_mode,
            api,
            partidas_data=partidas_data,
        )
    else:
        _live_fragment_manual(
            selected_df,
            reservas,
            captain_id,
            super_sub_pos_chosen,
            rodada_num,
            official_round,
            app_mode,
            api,
            partidas_data=partidas_data,
        )

    return (
        st.session_state.get("last_live_pontuados", {}),
        st.session_state.get("last_live_best_res_pos", super_sub_pos_chosen),
    )
