from cartola_bot.scoring import Scorer
from cartola_bot.utils.config_loader import load_config


def test_scorer_process_data_computes_xp_and_sg():
    config = load_config("cartola_bot/config.yaml")
    scorer = Scorer(config)

    mercado_data = {
        "posicoes": {
            "1": {"nome": "Goleiro"},
            "5": {"nome": "Atacante"},
        },
        "clubes": {
            "262": {"id": 262, "abreviacao": "FLA", "nome": "Flamengo", "posicao": 1},
            "263": {"id": 263, "abreviacao": "BOT", "nome": "Botafogo", "posicao": 18},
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
                "pontos_num": 12.0,
                "variacao_num": 1.2,
                "minimo_para_valorizar": 6.5,
                "scout": {"G": 8, "A": 2, "FD": 12},
                "foto": "",
            },
            {
                "atleta_id": 20,
                "apelido": "Rossi",
                "clube_id": 262,
                "posicao_id": 1,
                "status_id": 7,
                "preco_num": 9.0,
                "media_num": 4.5,
                "jogos_num": 10,
                "pontos_num": 5.0,
                "variacao_num": 0.3,
                "minimo_para_valorizar": 3.0,
                "scout": {"SG": 5, "DE": 20},
                "foto": "",
            },
        ],
    }
    partidas_data = {
        "rodada": 33,
        "partidas": [
            {
                "clube_casa_id": 262,
                "clube_visitante_id": 263,
                "clube_casa_posicao": 1,
                "clube_visitante_posicao": 18,
                "aproveitamento_mandante": ["v", "v", "v", "e", "v"],
                "aproveitamento_visitante": ["d", "d", "e", "d", "d"],
                "valida": True,
            }
        ],
    }

    df = scorer.process_data(mercado_data, partidas_data)
    assert not df.empty
    assert set(df["ID"].tolist()) == {10, 20}
    assert "Media_Ajustada" in df.columns
    assert "Upside" in df.columns
    assert "Val_Margin" in df.columns
    assert (df["Media_Ajustada"] > 0).all()
    pedro = df[df["ID"] == 10].iloc[0]
    assert pedro["Posicao"] == "Atacante"
    assert pedro["Clube"] == "FLA"
    assert pedro["Min_Val"] == 6.5


def test_scorer_excludes_invalid_matches_and_zeros_targeted_invalid_athlete():
    config = load_config("cartola_bot/config.yaml")
    scorer = Scorer(config)

    mercado_data = {
        "posicoes": {"5": {"nome": "Atacante"}},
        "clubes": {
            "262": {"id": 262, "abreviacao": "FLA", "nome": "Flamengo"},
            "263": {"id": 263, "abreviacao": "BOT", "nome": "Botafogo"},
            "275": {"id": 275, "abreviacao": "PAL", "nome": "Palmeiras"},
            "276": {"id": 276, "abreviacao": "SAO", "nome": "São Paulo"},
        },
        "atletas": [
            {
                "atleta_id": 10,
                "apelido": "AtacanteValido",
                "clube_id": 262,
                "posicao_id": 5,
                "status_id": 7,
                "preco_num": 12.0,
                "media_num": 7.0,
                "jogos_num": 10,
                "pontos_num": 8.0,
                "variacao_num": 0.5,
                "scout": {"G": 5},
            },
            {
                "atleta_id": 99,
                "apelido": "AtacanteAdiado",
                "clube_id": 275,
                "posicao_id": 5,
                "status_id": 7,
                "preco_num": 14.0,
                "media_num": 9.0,
                "jogos_num": 10,
                "pontos_num": 10.0,
                "variacao_num": 1.0,
                "scout": {"G": 8},
            },
        ],
    }
    partidas_data = {
        "rodada": 35,
        "partidas": [
            {"clube_casa_id": 262, "clube_visitante_id": 263, "valida": True},
            {"clube_casa_id": 275, "clube_visitante_id": 276, "valida": False},
        ],
    }

    # Pool normal exclui atleta de jogo adiado
    df_pool = scorer.process_data(mercado_data, partidas_data)
    assert df_pool["ID"].tolist() == [10]

    # Com target_athlete_ids (auditoria de time salvo), mantém o atleta com 0 xP e Tag Jogo Inválido
    df_audit = scorer.process_data(mercado_data, partidas_data, target_athlete_ids=[99])
    adiado = df_audit[df_audit["ID"] == 99].iloc[0]
    assert adiado["Media_Ajustada"] == 0.0
    assert adiado["Is_Valid_Match"] == False  # noqa: E712
    assert adiado["Status_Consultoria"] == "TROCAR"
    assert adiado["Tag"] == "Jogo Inválido"


def test_dynamic_min_valorizar_responds_to_previous_round_points():
    config = load_config("cartola_bot/config.yaml")
    scorer = Scorer(config)

    min_after_mitada = scorer.estimate_min_valorizar(preco=12.0, ult_pts=18.0, var_ant=2.5, jogos=10)
    min_after_negativada = scorer.estimate_min_valorizar(preco=12.0, ult_pts=-1.5, var_ant=-2.0, jogos=10)

    assert min_after_mitada > min_after_negativada + 5.0
