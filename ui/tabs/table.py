import pandas as pd
import streamlit as st


def render_table_tab(selected_df, captain_id=None, capitao_nome=None):
    """Renderiza tabela detalhada de titulares com identificação segura por ID."""
    if selected_df is None or selected_df.empty:
        return

    eff_cap_id = captain_id
    if eff_cap_id is None and "Is_Capitao" in selected_df.columns and selected_df["Is_Capitao"].any():
        eff_cap_id = selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"]

    pos_order = ["Goleiro", "Lateral", "Zagueiro", "Meia", "Atacante", "Técnico"]
    table_rows = []
    for pos in pos_order:
        players = selected_df[selected_df["Posicao"] == pos]
        for _, p in players.iterrows():
            if eff_cap_id is not None and "ID" in p:
                is_cap = int(p["ID"]) == int(eff_cap_id)
            else:
                is_cap = bool(capitao_nome and p["Nome"] == capitao_nome)

            nome_display = f"👑 {p['Nome']} [CAPITÃO]" if is_cap else p["Nome"]
            xp_val = float(p["Media_Ajustada"]) * 1.5 if is_cap else float(p["Media_Ajustada"])
            media_val = (
                f"{float(p['Media']):.2f}"
                if ("Media" in p and pd.notna(p["Media"]))
                else f"{float(p.get('Media_Ajustada', 0.0)):.2f}"
            )
            min_num = (
                float(p["Min_Val"])
                if ("Min_Val" in p and pd.notna(p["Min_Val"]))
                else float(p.get("Preco", 0.0)) * 0.37
            )
            val_margin = (
                float(p["Val_Margin"])
                if ("Val_Margin" in p and pd.notna(p["Val_Margin"]))
                else round(float(p["Media_Ajustada"]) - min_num, 2)
            )
            sg_val = (
                f"{float(p['SG_Prob']):.0f}%"
                if ("SG_Prob" in p and pd.notna(p["SG_Prob"]) and p["Posicao"] in ["Goleiro", "Lateral", "Zagueiro"])
                else "-"
            )
            table_rows.append(
                {
                    "Posição": p["Posicao"],
                    "Jogador": nome_display,
                    "Clube": p["Clube"],
                    "Confronto": p.get("Confronto", "-"),
                    "Preço (C$)": f"C$ {float(p['Preco']):.2f}",
                    "Média Hist.": media_val,
                    "Chance SG": sg_val,
                    "Mín. Val.": f"{min_num:.2f} pts",
                    "Margem Val.": f"{val_margin:+.2f}",
                    "xP Esperado": f"{xp_val:.2f} pts",
                }
            )
    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)
