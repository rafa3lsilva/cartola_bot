import pandas as pd

from cartola_bot.solver import TeamOptimizer
from cartola_bot.utils.config_loader import load_config


def _build_synthetic_pool() -> pd.DataFrame:
    """Cria um pool de atletas sintético com folga para 4-3-3 respeitando limites de clube."""
    clubs = ["FLA", "PAL", "BOT", "CAM", "INT", "SAO", "GRE", "BAH"]
    specs = [
        ("Goleiro", 3, 8.0, 5.0),
        ("Lateral", 4, 9.0, 6.0),
        ("Zagueiro", 4, 9.0, 5.5),
        ("Meia", 6, 10.0, 7.0),
        ("Atacante", 6, 11.0, 8.5),
        ("Técnico", 3, 7.0, 4.5),
    ]
    rows = []
    idx = 1
    for pos, count, base_price, base_xp in specs:
        for j in range(count):
            club = clubs[(idx + j) % len(clubs)]
            xp_val = base_xp + j * 0.4
            preco = base_price + j * 0.5
            min_val = preco * 0.37
            rows.append(
                {
                    "ID": idx,
                    "Nome": f"{pos[:3]}_{idx}",
                    "Posicao": pos,
                    "Clube": club,
                    "Preco": preco,
                    "Media": base_xp,
                    "Min_Val": round(min_val, 2),
                    "Val_Margin": round(xp_val - min_val, 2),
                    "Media_Ajustada": xp_val,
                    "Upside": xp_val + j * 0.6 + 2.0,
                    "Goals_Per_Game": 0.4 if pos == "Atacante" else 0.1,
                    "Confronto": f"{club} x ADV{j}",
                    "Opp_Abrev": f"ADV{j}",
                    "Status_ID": 7,
                    "Is_Valid_Match": True,
                }
            )
            idx += 1
    return pd.DataFrame(rows)


def test_optimizer_solves_433_within_budget_and_captain():
    config = load_config("cartola_bot/config.yaml")
    optimizer = TeamOptimizer(config)
    df = _build_synthetic_pool()

    budget = 130.0
    selected_df = optimizer.optimize(df, budget=budget, formation_name="4-3-3", max_players_per_club=5)

    assert selected_df is not None
    assert len(selected_df) == 12
    assert float(selected_df["Preco"].sum()) <= budget + 1e-6
    assert float(selected_df["Media_Ajustada"].sum()) > 0
    assert selected_df["Is_Capitao"].sum() == 1
    cap_row = selected_df[selected_df["Is_Capitao"]].iloc[0]
    assert cap_row["Posicao"] != "Técnico"
    pos_counts = selected_df["Posicao"].value_counts().to_dict()
    assert pos_counts == {
        "Goleiro": 1,
        "Lateral": 2,
        "Zagueiro": 2,
        "Meia": 3,
        "Atacante": 3,
        "Técnico": 1,
    }


def test_optimizer_best_formation_returns_summary():
    config = load_config("cartola_bot/config.yaml")
    optimizer = TeamOptimizer(config)
    df = _build_synthetic_pool()

    best_form, best_df, best_score, summary = optimizer.optimize_best_formation(
        df, budget=130.0, max_players_per_club=5
    )

    assert best_form in config["formations"]
    assert len(best_df) == 12
    assert float(best_df["Preco"].sum()) <= 130.0 + 1e-6
    assert best_score > 0
    assert len(summary) >= 1


def test_optimizer_strategies_equilibrado_and_valorizacao():
    config = load_config("cartola_bot/config.yaml")
    optimizer = TeamOptimizer(config)
    df = _build_synthetic_pool()

    # Injeta um atacante mais barato e muito desvalorizado para testar perfil valorizacao
    df.loc[df["ID"] == 18, "Val_Margin"] = 9.5
    df.loc[df["ID"] == 18, "Min_Val"] = 0.5

    for strat in ("mitada", "equilibrado", "valorizacao"):
        res = optimizer.optimize(df, budget=130.0, formation_name="4-3-3", max_players_per_club=5, strategy_mode=strat)
        assert res is not None
        assert len(res) == 12
        assert float(res["Preco"].sum()) <= 130.0 + 1e-6

    res_val = optimizer.optimize(
        df, budget=130.0, formation_name="4-3-3", max_players_per_club=5, strategy_mode="valorizacao"
    )
    assert 18 in res_val["ID"].tolist()


def test_analyze_user_lineup_uses_15x_captain_and_stateful_unique_suggestions():
    config = load_config("cartola_bot/config.yaml")
    optimizer = TeamOptimizer(config)
    df = _build_synthetic_pool()

    # Cria cenário onde há dois atacantes fracos no time e apenas 1 substituto de alto xP disponível
    selected_df = optimizer.optimize(df, budget=130.0, formation_name="4-3-3", max_players_per_club=5)
    # Adiciona 2 reservas/candidatos extras com xP maior que titulares atuais
    extra = pd.DataFrame(
        [
            {
                "ID": 901,
                "Nome": "SuperMitador",
                "Posicao": "Atacante",
                "Clube": "CRU",
                "Preco": 14.0,
                "Media": 9.0,
                "Min_Val": 4.0,
                "Val_Margin": 7.0,
                "Media_Ajustada": 13.5,
                "Upside": 22.0,
                "Goals_Per_Game": 0.7,
                "Confronto": "CRU x VIT",
                "Opp_Abrev": "VIT",
                "Status_ID": 7,
                "Is_Valid_Match": True,
                "Status_Consultoria": "MANTER",
            }
        ]
    )
    full_df = pd.concat([df, extra], ignore_index=True)
    # Rebaixa dois atacantes do time selecionado para ambos buscarem troca
    sel = selected_df.copy()
    atk_idx = sel[sel["Posicao"] == "Atacante"].index[:2]
    sel.loc[atk_idx, "Media_Ajustada"] = 2.0
    sel.loc[atk_idx, "Status_Consultoria"] = "TROCAR"
    full_df.loc[full_df["ID"].isin(sel.loc[atk_idx, "ID"]), "Media_Ajustada"] = 2.0

    cap_id = int(sel[sel["Is_Capitao"]].iloc[0]["ID"])
    cap_xp = float(sel[sel["ID"] == cap_id]["Media_Ajustada"].iloc[0])

    analysis = optimizer.analyze_user_lineup(full_df, sel, captain_id=cap_id, budget=float(sel["Preco"].sum()) + 5.0)
    cap_entry = [s for s in analysis["starters"] if s["Is_Capitao"]][0]
    assert cap_entry["xP_Final"] == round(cap_xp * 1.5, 2)

    sug_ids = [s["Sugestao_Troca"]["ID"] for s in analysis["starters"] if s.get("Sugestao_Troca")]
    # Nunca deve sugerir o mesmo atleta para duas vagas
    assert len(sug_ids) == len(set(sug_ids))


def test_select_best_super_sub_picks_highest_luxury_gain():
    config = load_config("cartola_bot/config.yaml")
    optimizer = TeamOptimizer(config)
    df = _build_synthetic_pool()

    selected_df = optimizer.optimize(df, budget=130.0, formation_name="4-3-3", max_players_per_club=5)
    cap_id = int(selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"])
    reservas = optimizer.get_reservas(df, selected_df, captain_id=cap_id)
    assert reservas

    # Força o reserva de Meia ter ganho superior
    reservas["Meia"]["Luxury_Gain"] = 4.2
    reservas["Meia"]["Upside"] = 18.0
    reservas["Meia"]["Media_Ajustada"] = 10.5
    chosen = optimizer.select_best_super_sub(reservas, selected_df, captain_id=cap_id)
    assert chosen == "Meia"


def test_select_best_super_sub_avoids_goalkeeper_and_prefers_attack_midfield():
    config = load_config("cartola_bot/config.yaml")
    optimizer = TeamOptimizer(config)
    df = _build_synthetic_pool()

    selected_df = optimizer.optimize(df, budget=130.0, formation_name="4-3-3", max_players_per_club=5)
    cap_id = int(selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"])
    reservas = optimizer.get_reservas(df, selected_df, captain_id=cap_id)

    # Mesmo com Goleiro presente no banco e tendo teto inflado, jamais deve ser selecionado automaticamente
    reservas["Goleiro"] = pd.Series(
        {
            "ID": 999,
            "Nome": "GolReserva",
            "Posicao": "Goleiro",
            "Clube": "CRU",
            "Preco": 4.0,
            "Media_Ajustada": 12.0,
            "Upside": 25.0,
            "Luxury_Gain": 10.0,
        }
    )

    # Em caso de ganho 0 em todas as posições de linha, desempata priorizando Atacante > Meia > Defesa
    for pos, r in reservas.items():
        if pos != "Goleiro":
            r["Media_Ajustada"] = 1.0
            r["Upside"] = 1.0
            r["Luxury_Gain"] = 0.0

    chosen = optimizer.select_best_super_sub(reservas, selected_df, captain_id=cap_id)
    assert chosen == "Atacante"
    assert chosen != "Goleiro"
    assert optimizer.compute_luxury_gain("Goleiro", 12.0, 25.0, 60.0, 5.0, 1) == 0.0
