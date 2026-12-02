from pathlib import Path

from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def _build_full_synthetic_market():
    clubs = [
        ("262", "FLA", "Flamengo"),
        ("275", "PAL", "Palmeiras"),
        ("263", "BOT", "Botafogo"),
        ("282", "CAM", "Atlético-MG"),
        ("285", "INT", "Internacional"),
        ("276", "SAO", "São Paulo"),
        ("284", "GRE", "Grêmio"),
        ("265", "BAH", "Bahia"),
        ("283", "CRU", "Cruzeiro"),
        ("356", "FOR", "Fortaleza"),
    ]
    posicoes = {
        "1": {"nome": "Goleiro"},
        "2": {"nome": "Lateral"},
        "3": {"nome": "Zagueiro"},
        "4": {"nome": "Meia"},
        "5": {"nome": "Atacante"},
        "6": {"nome": "Técnico"},
    }
    clubes_dict = {
        cid: {"id": int(cid), "abreviacao": abrev, "nome": nome, "escudos": {"60x60": ""}}
        for cid, abrev, nome in clubs
    }
    specs = [
        (1, 3, 7.0, 5.0),
        (2, 5, 8.0, 6.0),
        (3, 5, 8.0, 5.5),
        (4, 7, 9.0, 7.0),
        (5, 7, 10.0, 8.5),
        (6, 3, 6.0, 4.8),
    ]
    atletas = []
    aid = 100
    for pos_id, qty, base_p, base_m in specs:
        for i in range(qty):
            cid = clubs[(aid + i) % len(clubs)][0]
            atletas.append(
                {
                    "atleta_id": aid,
                    "apelido": f"Atleta_{pos_id}_{i}",
                    "clube_id": int(cid),
                    "posicao_id": pos_id,
                    "status_id": 7,
                    "preco_num": base_p + i * 0.5,
                    "media_num": base_m + i * 0.3,
                    "jogos_num": 10,
                    "pontos_num": base_m + 1.0,
                    "variacao_num": 0.4,
                    "scout": {"G": 3 if pos_id == 5 else 0, "DS": 15, "DE": 10 if pos_id == 1 else 0, "SG": 3},
                    "foto": "",
                }
            )
            aid += 1

    partidas = []
    for k in range(0, len(clubs), 2):
        partidas.append(
            {
                "clube_casa_id": int(clubs[k][0]),
                "clube_visitante_id": int(clubs[k + 1][0]),
                "clube_casa_posicao": k + 1,
                "clube_visitante_posicao": 20 - k,
                "aproveitamento_mandante": ["v", "v", "e", "v", "d"],
                "aproveitamento_visitante": ["d", "e", "d", "v", "d"],
                "valida": True,
            }
        )
    return (
        {"posicoes": posicoes, "clubes": clubes_dict, "atletas": atletas},
        {"rodada": 35, "partidas": partidas, "clubes": clubes_dict},
    )


def test_apptest_fail_closed_when_no_app_password_configured(monkeypatch):
    monkeypatch.setattr("cartola_bot.security.get_configured_app_password", lambda: "")
    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()

    assert not at.exception
    assert any("Configure `app_password`" in e.value for e in at.error)


def test_apptest_auth_gate_and_simulator_renders_live_round_35_without_errors(monkeypatch, tmp_path):
    import streamlit as st

    st.cache_data.clear()
    mercado_data, partidas_data = _build_full_synthetic_market()

    monkeypatch.setattr("cartola_bot.security.get_configured_app_password", lambda: "senha-forte-123")
    monkeypatch.setattr("cartola_bot.auth_manager.AuthManager.load_active_session", lambda: None)
    monkeypatch.setattr("cartola_bot.gsheets_manager.is_gsheets_configured", lambda: True)
    monkeypatch.setattr("cartola_bot.gsheets_manager.has_gsheets_write_permission", lambda: False)
    monkeypatch.setattr("cartola_bot.gsheets_manager.get_saved_rounds", lambda: [32, 31])
    monkeypatch.setattr("cartola_bot.backtesting.save_round_snapshot", lambda **kwargs: str(tmp_path))
    monkeypatch.setattr("cartola_bot.api.CartolaAPI.get_mercado", lambda self, use_cache=True: mercado_data)
    monkeypatch.setattr("cartola_bot.api.CartolaAPI.get_partidas", lambda self, use_cache=True: partidas_data)
    monkeypatch.setattr(
        "cartola_bot.api.CartolaAPI.get_mercado_status",
        lambda self: {"status_mercado": 1, "rodada_atual": 35},
    )
    monkeypatch.setattr("cartola_bot.api.CartolaAPI.get_pontuados", lambda self, rodada=None: {"atletas": {}, "rodada": 35})
    monkeypatch.setattr(
        "cartola_bot.api.CartolaAPI.get_public_team",
        lambda self, time_id=142227, rodada=None: {
            "patrimonio": 145.5,
            "time": {"nome": "M1TOS EC", "rodada_time_id": 34},
        },
    )

    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    assert not at.exception

    # Tenta senha errada primeiro
    at.text_input[0].set_value("errada").run()
    at.button[0].click().run()
    assert any("Senha incorreta" in e.value for e in at.error)

    # Digita senha correta
    at.text_input[0].set_value("senha-forte-123").run()
    at.button[0].click().run()
    assert not at.exception

    # Agora está na tela de login do token -> clica em "Continuar sem Token (Modo Simulador / Público)"
    guest_btn = [b for b in at.button if "Continuar sem Token" in b.label][0]
    guest_btn.click().run()
    assert not at.exception

    # Valida que abriu no Simulador da Rodada 35 (não preso na R32!) e mostra aviso honesto do Sheets Leitura
    assert any("Somente Leitura" in w.value for w in at.sidebar.warning)
    assert len(at.tabs) == 5
    assert "Simulador (R35)" in [r for r in at.sidebar.radio[0].format_func("simulador").split("\n")][0]
    assert any(
        b.key == "btn_main_autoscale_banner" and "Salvar & Escalar no Cartola" in b.label
        for b in at.button
    )
    assert any(
        "NÃO ESCALADO NO CARTOLA (R35)" in str(getattr(h, "body", ""))
        for h in at.get("html")
    )

    # Valida que 'Meu Time' e 'Ao Vivo' abrem com Campinho 2D ('pitch') como visualização primária
    view_radio = [r for r in at.radio if r.key == "team_view_mode_v2"][0]
    assert view_radio.value == "pitch"
    live_radio = [r for r in at.radio if r.key == "live_view_mode_v1"][0]
    assert live_radio.value == "pitch"

    # Alterna visualizações em Meu Time e Ao Vivo (Cards e Tabela)
    view_radio.set_value("cards").run()
    assert not at.exception
    view_radio.set_value("table").run()
    assert not at.exception

    live_radio = [r for r in at.radio if r.key == "live_view_mode_v1"][0]
    live_radio.set_value("cards").run()
    assert not at.exception
    live_radio.set_value("table").run()
    assert not at.exception

    # Testa troca de estratégia no Simulador (equilibrado e valorizacao)
    strat_sel = [s for s in at.sidebar.selectbox if s.key == "sidebar_strategy_mode"][0]
    strat_sel.set_value("equilibrado").run()
    assert not at.exception
    strat_sel.set_value("valorizacao").run()
    assert not at.exception

    # No modo 'auto', o comparativo das 7 formações já fica disponível diretamente
    assert any("Escalação Ideal por Formação" in m.value for m in at.markdown)

    # Troca para formação fixa '4-3-3' e valida o cálculo sob demanda das 7 formações
    form_sel = [s for s in at.sidebar.selectbox if s.key == "sidebar_formation_select"][0]
    form_sel.set_value("4-3-3").run()
    assert not at.exception
    comp_btn = [b for b in at.button if b.key == "btn_calc_7_formations"][0]
    comp_btn.click().run()
    assert not at.exception
    assert any("Escalação Ideal por Formação" in m.value for m in at.markdown)

    # Alterna para Modo Oficial na Rodada 35 com Goleiro (101) como reserva de luxo salvo:
    # sistema deve corrigir automaticamente para jogador de linha (Atacante) evitando Goleiro.
    monkeypatch.setattr(
        "cartola_bot.api.CartolaAPI.get_public_team",
        lambda self, time_id=142227, rodada=None: {
            "rodada_atual": 35,
            "patrimonio": 145.5,
            "time": {"nome": "M1TOS EC"},
            "atletas": [100, 103, 104, 108, 109, 113, 114, 115, 120, 121, 122, 127],
            "capitao_id": 122,
            "reservas": {"1": 101, "5": 123},
            "reserva_luxo_id": 101,
        },
    )
    mode_radio = [r for r in at.sidebar.radio if r.key == "app_mode_radio"][0]
    mode_radio.set_value("oficial").run()
    assert not at.exception
    assert any("Rodada 35" in s.value for s in at.success)
    super_sel = [s for s in at.selectbox if s.key == "quick_super_sub_select_v2"][0]
    assert super_sel.value != "Goleiro"
    assert any("Reserva de Luxo ajustado automaticamente" in i.value for i in at.info)

