import math

import pandas as pd
import streamlit as st

from ui.components import render_market_player_card

PAGE_SIZE = 20


def render_market_tab(df, selected_df, rodada_num, app_mode):
    """Renderiza mercado oficial paginado com troca segura por ID e grid fixo de 4 colunas."""
    st.subheader(f"🛒 Mercado Oficial de Atletas • Rodada {rodada_num}")
    st.caption("Explore os atletas com tags de recomendação geradas pelo modelo matemático. Use os filtros e paginação abaixo.")

    f_col1, f_col2, f_col3, f_col4 = st.columns([1.4, 1.4, 1.4, 2.4])
    with f_col1:
        pos_filter = st.selectbox(
            "Posição:", ["Todas", "Goleiro", "Lateral", "Zagueiro", "Meia", "Atacante", "Técnico"], index=0
        )
    with f_col2:
        club_list = ["Todos"] + sorted(list(df["Clube"].unique()))
        club_filter = st.selectbox("Clube:", club_list, index=0)
    with f_col3:
        tag_filter = st.selectbox("Tag do Modelo:", ["Todas", "Excelente", "Boa Opção", "Aposta", "Evitar"], index=0)
    with f_col4:
        search_query = st.text_input("🔍 Buscar Atleta:", placeholder="Digite o nome do jogador...")

    ord_col1, _ = st.columns([2, 2])
    with ord_col1:
        sort_by = st.selectbox(
            "Ordenar por:",
            [
                "Maior xP (Projetado)",
                "Maior Margem Valorização",
                "Menor Preço",
                "Maior Preço",
                "Maior Média Histórica",
                "Maior Teto (Upside)",
            ],
            index=0,
        )

    m_df = df.copy()
    if "Is_Valid_Match" in m_df.columns:
        m_df = m_df[m_df["Is_Valid_Match"] == True]  # noqa: E712
    if pos_filter != "Todas":
        m_df = m_df[m_df["Posicao"] == pos_filter]
    if club_filter != "Todos":
        m_df = m_df[m_df["Clube"] == club_filter]
    if tag_filter != "Todas":
        m_df = m_df[m_df["Tag"] == tag_filter]
    if search_query:
        m_df = m_df[m_df["Nome"].str.contains(search_query, case=False, na=False)]

    if sort_by == "Maior xP (Projetado)":
        m_df = m_df.sort_values(by="Media_Ajustada", ascending=False)
    elif sort_by == "Maior Margem Valorização" and "Val_Margin" in m_df.columns:
        m_df = m_df.sort_values(by="Val_Margin", ascending=False)
    elif sort_by == "Menor Preço":
        m_df = m_df.sort_values(by="Preco", ascending=True)
    elif sort_by == "Maior Preço":
        m_df = m_df.sort_values(by="Preco", ascending=False)
    elif sort_by == "Maior Média Histórica":
        m_df = m_df.sort_values(by="Media", ascending=False)
    elif sort_by == "Maior Teto (Upside)":
        m_df = m_df.sort_values(by="Upside", ascending=False)

    # Resetar página quando filtros mudarem
    filter_sig = (pos_filter, club_filter, tag_filter, search_query.strip().lower(), sort_by)
    if st.session_state.get("market_last_filter_sig") != filter_sig:
        st.session_state["market_last_filter_sig"] = filter_sig
        st.session_state["market_page"] = 1

    total_items = len(m_df)
    total_pages = max(1, math.ceil(total_items / PAGE_SIZE))
    curr_page = min(max(1, int(st.session_state.get("market_page", 1))), total_pages)
    st.session_state["market_page"] = curr_page

    p_c1, p_c2, p_c3, p_c4 = st.columns([2.5, 1, 1.4, 1])
    with p_c1:
        st.write(f"Exibindo **{total_items}** atletas (página **{curr_page}** de **{total_pages}**)")
    with p_c2:
        if st.button("⬅️ Anterior", disabled=(curr_page <= 1), use_container_width=True, key="mkt_prev_top"):
            st.session_state["market_page"] = curr_page - 1
            st.rerun()
    with p_c3:
        chosen_p = st.selectbox(
            "Página:",
            options=list(range(1, total_pages + 1)),
            index=curr_page - 1,
            format_func=lambda x: f"Pág. {x} / {total_pages}",
            label_visibility="collapsed",
            key="mkt_page_sel",
        )
        if chosen_p != curr_page:
            st.session_state["market_page"] = chosen_p
            st.rerun()
    with p_c4:
        if st.button("Próxima ➡️", disabled=(curr_page >= total_pages), use_container_width=True, key="mkt_next_top"):
            st.session_state["market_page"] = curr_page + 1
            st.rerun()

    start_idx = (curr_page - 1) * PAGE_SIZE
    end_idx = start_idx + PAGE_SIZE
    page_df = m_df.iloc[start_idx:end_idx]

    grid_cols_num = 4
    selected_ids_set = {int(x) for x in selected_df["ID"].tolist()}
    m_list = page_df.to_dict("records")

    for i in range(0, len(m_list), grid_cols_num):
        row_athletes = m_list[i : i + grid_cols_num]
        cols = st.columns(grid_cols_num)
        for idx, ath in enumerate(row_athletes):
            with cols[idx]:
                render_market_player_card(ath)
                ath_id = int(ath.get("ID"))
                ath_pos = ath.get("Posicao")
                ath_name = ath.get("Nome")

                if ath_id in selected_ids_set:
                    st.html(
                        '<div style="text-align:center; padding:4px 0; font-size:0.80rem; font-weight:700; color:#10b981;">✅ Já Escalado</div>'
                    )
                else:
                    pos_starters = selected_df[selected_df["Posicao"] == ath_pos]
                    if not pos_starters.empty:
                        starter_ids = [int(x) for x in pos_starters["ID"].tolist()]
                        starter_map = {int(row["ID"]): row for _, row in pos_starters.iterrows()}
                        with st.popover(f"➕ Escalar ({str(ath_pos)[:3].upper()})", use_container_width=True):
                            st.write(f"**Escalar {ath_name}** no lugar de:")
                            target_starter_id = st.selectbox(
                                "Substituir quem?",
                                options=starter_ids,
                                format_func=lambda sid, smap=starter_map: (
                                    f"{smap[int(sid)]['Nome']} ({smap[int(sid)]['Clube']} • "
                                    f"C$ {float(smap[int(sid)]['Preco']):.2f})"
                                    if int(sid) in smap
                                    else str(sid)
                                ),
                                key=f"market_sub_target_{ath_id}_{curr_page}_{i}",
                            )
                            if st.button(
                                "Confirmar Substituição",
                                key=f"btn_confirm_market_sub_{ath_id}_{curr_page}_{i}",
                                type="primary",
                                use_container_width=True,
                            ):
                                out_p = starter_map[int(target_starter_id)]
                                new_row = pd.Series(ath).copy()
                                new_row["Is_Capitao"] = bool(out_p.get("Is_Capitao", False))
                                new_df = selected_df[selected_df["ID"] != int(target_starter_id)].copy()
                                new_df = pd.concat([new_df, pd.DataFrame([new_row])], ignore_index=True)
                                st.session_state["custom_starters_df"] = new_df
                                st.session_state["custom_mode_owner"] = app_mode
                                st.toast(f"✅ {out_p['Nome']} substituído por {ath_name}!", icon="🔄")
                                st.rerun()
                    else:
                        st.caption("Posição não usada nesta formação")
