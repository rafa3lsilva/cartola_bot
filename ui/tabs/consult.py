import pandas as pd
import streamlit as st

from cartola_bot.security import esc
from ui.components import render_consult_player_card


def render_consult_tab(
    df,
    selected_df,
    captain_id,
    rodada_num,
    budget,
    max_per_club,
    app_mode,
    optimizer,
):
    """Renderiza diagnóstico atleta por atleta e aplica trocas recomendadas por ID."""
    st.subheader(f"🔍 Consultor Tático & Diagnóstico do Time (Rodada {rodada_num})")

    advisor_res = optimizer.analyze_user_lineup(
        df=df,
        selected_df=selected_df,
        captain_id=captain_id,
        budget=budget,
        max_players_per_club=max_per_club,
    )

    if advisor_res:
        rating_color = esc(advisor_res["rating_color"])
        rating_title = esc(advisor_res["rating"])
        rating_desc = esc(advisor_res["rating_desc"])

        st.html(
            f"""
            <div style="background:linear-gradient(135deg, #0f172a, #1e293b); border:2px solid {rating_color}; border-radius:14px; padding:16px 20px; margin-bottom:20px;">
                <div style="font-size:1.30rem; font-weight:900; color:{rating_color}; margin-bottom:4px;">
                    {rating_title}
                </div>
                <div style="font-size:0.90rem; color:#cbd5e1; margin-bottom:12px;">
                    {rating_desc}
                </div>
                <div style="display:flex; flex-wrap:wrap; gap:10px;">
                    <span class="consult-badge consult-badge-manter">✅ {int(advisor_res['manter_count'])} Atletas Recomendados</span>
                    <span class="consult-badge consult-badge-atencao">⚠️ {int(advisor_res['atencao_count'])} Em Atenção / Aposta</span>
                    <span class="consult-badge consult-badge-trocar">❌ {int(advisor_res['trocar_count'])} Sugestões de Troca</span>
                </div>
            </div>
            """
        )

        if advisor_res["total_gain_potential"] > 0:
            st.info(
                f"💡 **Potencial de Ganho:** Aplicando as substituições recomendadas pelo modelo abaixo, "
                f"seu time pode ganhar aproximadamente **+{advisor_res['total_gain_potential']:.2f} pts** "
                "sem repetir atletas e respeitando o seu orçamento!"
            )

        starters_list = advisor_res["starters"]
        c_left, c_right = st.columns(2)
        for idx, s in enumerate(starters_list):
            target_col = c_left if idx % 2 == 0 else c_right
            with target_col:
                render_consult_player_card(s)
                sug = s.get("Sugestao_Troca")
                if sug:
                    if st.button(
                        f"🔄 Aplicar Troca: Entra {sug['Nome']}",
                        key=f"btn_apply_sug_{int(s['ID'])}_{idx}",
                        use_container_width=True,
                    ):
                        out_id = int(s["ID"])
                        cand_row = df[df["ID"] == int(sug["ID"])]
                        if not cand_row.empty:
                            new_row = cand_row.iloc[0].copy()
                            new_row["Is_Capitao"] = bool(s.get("Is_Capitao", False))
                            new_df = selected_df[selected_df["ID"] != out_id].copy()
                            new_df = pd.concat([new_df, pd.DataFrame([new_row])], ignore_index=True)
                            st.session_state["custom_starters_df"] = new_df
                            st.session_state["custom_mode_owner"] = app_mode
                            st.toast(f"✅ {s['Nome']} substituído por {sug['Nome']}!", icon="🔄")
                            st.rerun()
