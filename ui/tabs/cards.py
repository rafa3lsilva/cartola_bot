import streamlit as st

from cartola_bot.lineup_service import order_defensive_line
from cartola_bot.solver import TeamOptimizer
from ui.components import render_player_card, render_tactical_pitch
from ui.tabs.table import render_table_tab


def render_cards_tab(
    df,
    selected_df,
    reservas,
    captain_id,
    super_sub_pos_chosen,
    app_mode,
):
    """Aba principal 'Meu Time' com alternador Campinho 2D (primário) | Cards Táticos | Tabela e Banco de Reservas."""
    view_mode = st.radio(
        "Visualização do Time:",
        options=["pitch", "cards", "table"],
        format_func=lambda x: (
            "🟩 Campinho 2D" if x == "pitch" else ("🃏 Cards Táticos" if x == "cards" else "📊 Tabela Detalhada")
        ),
        horizontal=True,
        label_visibility="collapsed",
        key="team_view_mode_v2",
    )

    if view_mode == "pitch":
        render_tactical_pitch(selected_df, reservas, captain_id, super_sub_pos_chosen)
    elif view_mode == "table":
        render_table_tab(selected_df, captain_id=captain_id)
    else:
        # ATAQUE
        atacantes = selected_df[selected_df["Posicao"] == "Atacante"]
        if not atacantes.empty:
            st.html('<div class="sector-header">⚡ ATAQUE</div>')
            cols_ata = st.columns(len(atacantes))
            for idx, (_, p) in enumerate(atacantes.iterrows()):
                with cols_ata[idx]:
                    render_player_card(p, is_captain=(int(p["ID"]) == int(captain_id)))

        # MEIO-CAMPO
        meias = selected_df[selected_df["Posicao"] == "Meia"]
        if not meias.empty:
            st.html('<div class="sector-header">🎯 MEIO-CAMPO</div>')
            cols_mei = st.columns(len(meias))
            for idx, (_, p) in enumerate(meias.iterrows()):
                with cols_mei[idx]:
                    render_player_card(p, is_captain=(int(p["ID"]) == int(captain_id)))

        # DEFESA (Laterais & Zagueiros)
        defesa_raw = selected_df[selected_df["Posicao"].isin(["Lateral", "Zagueiro"])]
        if not defesa_raw.empty:
            defesa = order_defensive_line(defesa_raw)
            st.html('<div class="sector-header">🛡️ LINHA DEFENSIVA</div>')
            cols_def = st.columns(len(defesa))
            for idx, (_, p) in enumerate(defesa.iterrows()):
                with cols_def[idx]:
                    render_player_card(p, is_captain=(int(p["ID"]) == int(captain_id)))

        # GOLEIRO & TÉCNICO
        gol_tec = selected_df[selected_df["Posicao"].isin(["Goleiro", "Técnico"])]
        if not gol_tec.empty:
            st.html('<div class="sector-header">🧤 GOLEIRO & COMANDO TÉCNICO</div>')
            cols_base = st.columns([1, 1, 1, 1])
            goleiro_df = selected_df[selected_df["Posicao"] == "Goleiro"]
            tecnico_df = selected_df[selected_df["Posicao"] == "Técnico"]

            with cols_base[1]:
                if not goleiro_df.empty:
                    gp = goleiro_df.iloc[0]
                    render_player_card(gp, is_captain=(int(gp["ID"]) == int(captain_id)))
            with cols_base[2]:
                if not tecnico_df.empty:
                    render_player_card(tecnico_df.iloc[0], is_captain=False)

    # GESTÃO DO BANCO DE RESERVAS (grid fixo de 5 colunas para evitar cards esticados)
    if reservas:
        st.markdown("---")
        st.html('<div class="sector-header">🔄 BANCO DE RESERVAS & RESERVA DE LUXO</div>')

        bench_order = ["Goleiro", "Lateral", "Zagueiro", "Meia", "Atacante"]
        res_cols = st.columns(5)

        for idx, pos in enumerate(bench_order):
            with res_cols[idx]:
                starter_pos_players = selected_df[selected_df["Posicao"] == pos]
                if pos not in reservas or starter_pos_players.empty:
                    st.caption(f"Sem reserva ({pos})")
                    continue

                r = reservas[pos]
                is_super = pos == super_sub_pos_chosen
                gain = r.get("Luxury_Gain", r.get("Expected_Gain", 0)) if (is_super and hasattr(r, "get")) else 0

                if view_mode != "pitch":
                    render_player_card(
                        r,
                        is_super_sub=is_super,
                        sub_gain=gain,
                        role_label=None if is_super else "🛡️ Suplente",
                    )
                else:
                    role_txt = f"⭐ Luxo (+{float(gain):.2f})" if is_super else "🛡️ Suplente"
                    st.markdown(f"**{pos}** — {r.get('Nome', '')} (`{role_txt}`)")

                cheapest_price = round(float(starter_pos_players["Preco"].min()), 2)
                curr_res_price = float(r.get("Preco", 0.0) or 0.0)
                if curr_res_price > cheapest_price:
                    st.error(f"⚠️ C$ {curr_res_price:.2f} > máx C$ {cheapest_price:.2f}")

                cond_pos = df["Posicao"] == pos
                cond_not_starter = ~df["ID"].isin(selected_df["ID"].tolist())
                cond_price = df["Preco"] <= cheapest_price
                cond_status = (df["Status_ID"] == 7) if "Status_ID" in df.columns else True
                cond_valid = (df["Is_Valid_Match"] == True) if "Is_Valid_Match" in df.columns else True  # noqa: E712

                available_bench = df[cond_pos & cond_not_starter & cond_price & cond_status & cond_valid].copy()

                if not available_bench.empty:
                    with st.popover(f"🔄 Trocar {pos[:3]}", use_container_width=True):
                        st.caption(f"Opções **Prováveis** para {pos} (máx. C$ {cheapest_price:.2f}):")
                        cand_list = available_bench.sort_values(by=["Upside", "Media_Ajustada"], ascending=[False, False])
                        cand_ids = cand_list["ID"].tolist()
                        cand_map = {int(row["ID"]): row for _, row in cand_list.iterrows()}
                        current_res_id = int(r["ID"]) if hasattr(r, "get") and r.get("ID") is not None else None
                        default_idx = cand_ids.index(current_res_id) if current_res_id in cand_ids else 0

                        chosen_cand_id = st.selectbox(
                            f"Selecione {pos}:",
                            options=cand_ids,
                            index=default_idx,
                            format_func=lambda cid, cmap=cand_map: (
                                f"{cmap[int(cid)]['Nome']} ({cmap[int(cid)]['Clube']} • "
                                f"C$ {cmap[int(cid)]['Preco']:.2f} • xP {cmap[int(cid)]['Media_Ajustada']:.2f})"
                                if int(cid) in cmap
                                else str(cid)
                            ),
                            key=f"sel_bench_{pos}",
                        )
                        if st.button("Confirmar Reserva", key=f"btn_apply_bench_{pos}", use_container_width=True):
                            cand_selected_row = cand_map[int(chosen_cand_id)].copy()
                            non_cap_pos = starter_pos_players[starter_pos_players["ID"] != int(captain_id)]
                            worst_starter_xp = (
                                float(non_cap_pos["Media_Ajustada"].min())
                                if not non_cap_pos.empty
                                else float(starter_pos_players["Media_Ajustada"].min()) * 1.5
                            )
                            cand_selected_row["Worst_Starter_XP"] = round(worst_starter_xp, 2)
                            r_xp = float(cand_selected_row.get("Media_Ajustada", 0.0) or 0.0)
                            r_up = float(cand_selected_row.get("Upside", r_xp) or r_xp)
                            gain_val = TeamOptimizer.compute_luxury_gain(
                                pos=pos,
                                res_xp=r_xp,
                                res_upside=r_up,
                                sg_prob_pct=cand_selected_row.get("SG_Prob"),
                                worst_target_xp=worst_starter_xp,
                                n_non_cap_starters=len(non_cap_pos),
                            )
                            cand_selected_row["Expected_Gain"] = gain_val
                            cand_selected_row["Luxury_Gain"] = gain_val
                            if "custom_reserves" not in st.session_state:
                                st.session_state["custom_reserves"] = dict(reservas)
                            st.session_state["custom_reserves"][pos] = cand_selected_row
                            st.session_state["custom_mode_owner"] = app_mode
                            st.toast(f"✅ {cand_selected_row['Nome']} definido como reserva de {pos}!", icon="🔄")
                            st.rerun()

        if super_sub_pos_chosen in reservas and hasattr(reservas[super_sub_pos_chosen], "get"):
            super_r = reservas[super_sub_pos_chosen]
            st.success(
                f"⭐ **Reserva de Luxo Ativo:** **{super_r['Nome']} ({super_r['Posicao']} - {super_r['Clube']})** "
                f"| Teto: **{float(super_r.get('Upside', 0)):.2f} pts** • "
                f"Ganho esperado: **+{float(super_r.get('Luxury_Gain', super_r.get('Expected_Gain', 0))):.2f} pts**"
            )
