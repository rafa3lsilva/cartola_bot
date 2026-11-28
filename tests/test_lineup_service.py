import pandas as pd

from cartola_bot.lineup_service import (
    compute_live_effective_points,
    fetch_team_for_round,
    infer_formation,
    order_defensive_line,
    parse_globo_team_payload,
    validate_lineup_rules,
)
from cartola_bot.scoring import Scorer
from cartola_bot.utils.config_loader import load_config


def _make_starter_df():
    rows = [
        {"ID": 1, "Nome": "Gol", "Posicao": "Goleiro", "Clube": "FLA", "Preco": 10.0, "Media_Ajustada": 5.0, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 2, "Nome": "Lat1", "Posicao": "Lateral", "Clube": "FLA", "Preco": 8.0, "Media_Ajustada": 5.5, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 3, "Nome": "Lat2", "Posicao": "Lateral", "Clube": "PAL", "Preco": 12.0, "Media_Ajustada": 6.0, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 4, "Nome": "Zag1", "Posicao": "Zagueiro", "Clube": "BOT", "Preco": 9.0, "Media_Ajustada": 5.0, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 5, "Nome": "Zag2", "Posicao": "Zagueiro", "Clube": "CAM", "Preco": 11.0, "Media_Ajustada": 5.8, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 6, "Nome": "Mei1", "Posicao": "Meia", "Clube": "SAO", "Preco": 10.0, "Media_Ajustada": 6.2, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 7, "Nome": "Mei2", "Posicao": "Meia", "Clube": "GRE", "Preco": 14.0, "Media_Ajustada": 7.0, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 8, "Nome": "Mei3", "Posicao": "Meia", "Clube": "INT", "Preco": 15.0, "Media_Ajustada": 7.5, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 9, "Nome": "Ata1", "Posicao": "Atacante", "Clube": "BAH", "Preco": 11.0, "Media_Ajustada": 6.5, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 10, "Nome": "Ata2", "Posicao": "Atacante", "Clube": "CRU", "Preco": 16.0, "Media_Ajustada": 8.0, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 11, "Nome": "Ata3", "Posicao": "Atacante", "Clube": "FOR", "Preco": 18.0, "Media_Ajustada": 9.0, "Status_ID": 7, "Is_Valid_Match": True},
        {"ID": 12, "Nome": "Tec", "Posicao": "Técnico", "Clube": "FLA", "Preco": 9.0, "Media_Ajustada": 5.2, "Status_ID": 7, "Is_Valid_Match": True},
    ]
    return pd.DataFrame(rows)


def test_order_defensive_line_four_defenders():
    df = pd.DataFrame(
        [
            {"ID": 4, "Posicao": "Zagueiro"},
            {"ID": 2, "Posicao": "Lateral"},
            {"ID": 5, "Posicao": "Zagueiro"},
            {"ID": 3, "Posicao": "Lateral"},
        ]
    )
    ordered = order_defensive_line(df)
    assert ordered["Posicao"].tolist() == ["Lateral", "Zagueiro", "Zagueiro", "Lateral"]
    assert ordered["ID"].tolist() == [2, 4, 5, 3]


def test_order_defensive_line_three_zagueiros():
    df = pd.DataFrame(
        [
            {"ID": 4, "Posicao": "Zagueiro"},
            {"ID": 5, "Posicao": "Zagueiro"},
            {"ID": 6, "Posicao": "Zagueiro"},
        ]
    )
    ordered = order_defensive_line(df)
    assert ordered["ID"].tolist() == [4, 5, 6]


def test_infer_formation_detects_schemes():
    cfg = load_config("cartola_bot/config.yaml")
    starters = _make_starter_df()
    assert infer_formation(starters, cfg["formations"]) == "4-3-3"

    # Converte os 2 laterais em 1 zagueiro e 1 meia -> 3-4-3
    df_343 = starters.copy()
    df_343.loc[df_343["ID"] == 2, "Posicao"] = "Zagueiro"
    df_343.loc[df_343["ID"] == 3, "Posicao"] = "Meia"
    assert infer_formation(df_343, cfg["formations"]) == "3-4-3"


def test_validate_lineup_rules_valid():
    cfg = load_config("cartola_bot/config.yaml")
    starters = _make_starter_df()
    reservas = {
        "Goleiro": {"ID": 101, "Nome": "ResGol", "Preco": 10.0, "Status_ID": 7},
        "Atacante": {"ID": 105, "Nome": "ResAta", "Preco": 9.5, "Status_ID": 7},
    }
    ok, errors = validate_lineup_rules(
        starters,
        reservas,
        formation_name="4-3-3",
        formations_cfg=cfg["formations"],
        captain_id=11,
        super_sub_id=105,
        max_per_club=5,
    )
    assert ok is True
    assert errors == []


def test_validate_lineup_rules_rejects_coach_captain_duplicate_and_invalid_match():
    cfg = load_config("cartola_bot/config.yaml")
    starters = _make_starter_df()
    starters.loc[starters["ID"] == 10, "Is_Valid_Match"] = False
    starters.loc[starters["ID"] == 9, "ID"] = 10  # Duplicado

    ok, errors = validate_lineup_rules(
        starters,
        {},
        formation_name="4-3-3",
        formations_cfg=cfg["formations"],
        captain_id=12,  # Técnico
    )
    assert ok is False
    assert any("duplicados" in e for e in errors)
    assert any("adiada/inválida" in e for e in errors)
    assert any("Técnico" in e for e in errors)


def test_validate_lineup_rules_rejects_expensive_and_non_provavel_reserve():
    starters = _make_starter_df()
    reservas = {
        "Lateral": {"Nome": "ResLatCaro", "Preco": 9.0, "Status_ID": 7},
        "Meia": {"Nome": "ResMeiDuvida", "Preco": 5.0, "Status_ID": 2, "Status_Nome": "Dúvida"},
    }
    ok, errors = validate_lineup_rules(starters, reservas)
    assert ok is False
    assert len(errors) == 2


def test_validate_lineup_rules_rejects_incomplete_team():
    starters = _make_starter_df().iloc[:10]
    ok, errors = validate_lineup_rules(starters, {})
    assert ok is False
    assert any("10 de 12" in e for e in errors)


def test_parse_globo_team_payload_dict_and_list():
    payload_dict = {
        "atletas": [{"atleta_id": 101}, 102],
        "capitao_id": 101,
        "reserva_luxo_id": 205,
        "reservas": {"1": 201, "atacante": {"atleta_id": 205}},
    }
    parsed = parse_globo_team_payload(payload_dict)
    assert parsed["starters_ids"] == [101, 102]
    assert parsed["cap_id"] == 101
    assert parsed["super_sub_id"] == 205
    assert parsed["reserves_ids"] == {"Goleiro": 201, "Atacante": 205}

    payload_list = {
        "atletas": [1, 2],
        "capitao": 2,
        "reservas": [{"posicao_id": 3, "atleta_id": 301}],
    }
    parsed_list = parse_globo_team_payload(payload_list)
    assert parsed_list["reserves_ids"] == {"Zagueiro": 301}


def test_compute_live_effective_points_applies_absence_and_luxury_sub():
    starters = _make_starter_df()
    reservas = {
        "Goleiro": {"ID": 101, "Nome": "ResGol", "Posicao": "Goleiro", "Preco": 5.0},
        "Atacante": {"ID": 105, "Nome": "ResLuxoAta", "Posicao": "Atacante", "Preco": 8.0},
    }
    # Goleiro (1) não jogou; ResGol (101) fez 6.0 -> entra por ausência (+6.0)
    # Todos atacantes jogaram: Ata1=2.0, Ata2=4.0, Ata3(C)=10.0*1.5=15.0 -> ResLuxoAta fez 12.0 -> substitui Ata1 (+10.0)
    pontuados = {
        "2": {"pontuacao": 5.0},
        "3": {"pontuacao": 5.0},
        "4": {"pontuacao": 4.0},
        "5": {"pontuacao": 4.0},
        "6": {"pontuacao": 3.0},
        "7": {"pontuacao": 6.0},
        "8": {"pontuacao": 7.0},
        "9": {"pontuacao": 2.0},
        "10": {"pontuacao": 4.0},
        "11": {"pontuacao": 10.0},
        "12": {"pontuacao": 5.0},
        "101": {"pontuacao": 6.0},
        "105": {"pontuacao": 12.0},
    }

    res = compute_live_effective_points(
        selected_df=starters,
        reservas=reservas,
        pontuados=pontuados,
        captain_id=11,
        super_sub_pos="Atacante",
    )
    # Raw = 5+5+4+4+3+6+7+2+4+15+5 = 60.0
    assert res["raw_points"] == 60.0
    assert len(res["absence_swaps"]) == 1
    assert res["absence_swaps"][0]["in_name"] == "ResGol"
    assert res["luxury_swap"] is not None
    assert res["luxury_swap"]["out_name"] == "Ata1"
    assert res["luxury_swap"]["pts_added"] == 10.0
    assert res["effective_points"] == 76.0


def test_fetch_team_for_round_resolves_from_globo_api_when_local_missing(monkeypatch):
    cfg = load_config("cartola_bot/config.yaml")
    scorer = Scorer(cfg)

    monkeypatch.setattr("cartola_bot.lineup_service.load_official_team", lambda rodada=None: {"rodada": 32})

    class FakeAPI:
        def get_user_team(self, token):
            return {
                "rodada": 35,
                "atletas": [10],
                "capitao_id": 10,
                "reservas": {},
            }

        def get_public_team(self, team_id, rodada=None):
            return None

    mercado_data = {
        "posicoes": {"5": {"nome": "Atacante"}},
        "clubes": {
            "262": {"id": 262, "abreviacao": "FLA", "nome": "Flamengo"},
            "263": {"id": 263, "abreviacao": "BOT", "nome": "Botafogo"},
        },
        "atletas": [
            {
                "atleta_id": 10,
                "apelido": "Pedro",
                "clube_id": 262,
                "posicao_id": 5,
                "status_id": 7,
                "preco_num": 15.0,
                "media_num": 8.0,
                "jogos_num": 10,
                "pontos_num": 10.0,
                "variacao_num": 1.0,
                "scout": {"G": 6},
            }
        ],
    }
    partidas_data = {
        "rodada": 35,
        "partidas": [{"clube_casa_id": 262, "clube_visitante_id": 263, "valida": True}],
    }

    resolved = fetch_team_for_round(
        api=FakeAPI(),
        token="Bearer fake",
        public_team_id=142227,
        target_round=35,
        live_round=35,
        status_mercado=1,
        mercado_data=mercado_data,
        partidas_data=partidas_data,
        scorer=scorer,
        formations_cfg=cfg["formations"],
    )
    assert resolved["rodada"] == 35
    assert resolved["_source"] == "globo_api"
    assert resolved["starters_ids"] == [10]
