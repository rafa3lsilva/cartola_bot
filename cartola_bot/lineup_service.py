"""Serviços de regras de escalação, ordenação tática, parciais e sincronização com a Globo."""

from __future__ import annotations

import time
from datetime import datetime

import pandas as pd

from cartola_bot.gsheets_manager import load_official_team, save_official_team
from cartola_bot.solver import TeamOptimizer

POS_ID_TO_NAME = {
    1: "Goleiro",
    2: "Lateral",
    3: "Zagueiro",
    4: "Meia",
    5: "Atacante",
}

POS_NAME_MAP = {
    "goleiro": "Goleiro",
    "lateral": "Lateral",
    "zagueiro": "Zagueiro",
    "meia": "Meia",
    "atacante": "Atacante",
    "gol": "Goleiro",
    "lat": "Lateral",
    "zag": "Zagueiro",
    "mei": "Meia",
    "ata": "Atacante",
}


def order_defensive_line(df_defesa: pd.DataFrame | None) -> pd.DataFrame | None:
    """Ordena a linha defensiva colocando os Laterais nas extremidades e os Zagueiros no centro."""
    if df_defesa is None or df_defesa.empty:
        return df_defesa

    lats = df_defesa[df_defesa["Posicao"] == "Lateral"]
    zags = df_defesa[df_defesa["Posicao"] == "Zagueiro"]

    if len(lats) >= 2:
        lat_left = lats.iloc[[0]]
        lat_right = lats.iloc[[1]]
        extra_lats = lats.iloc[2:] if len(lats) > 2 else pd.DataFrame()
        return pd.concat([lat_left, zags, extra_lats, lat_right])
    if len(lats) == 1:
        lat_left = lats.iloc[[0]]
        return pd.concat([lat_left, zags])
    return zags


def infer_formation(selected_df: pd.DataFrame | None, formations_cfg: dict | None = None) -> str:
    """Infere o esquema tático oficial (ex: 4-3-3, 3-4-3) pela contagem de posições dos titulares."""
    if selected_df is None or selected_df.empty or "Posicao" not in selected_df.columns:
        return "4-3-3"

    counts = selected_df["Posicao"].value_counts().to_dict()
    if formations_cfg:
        for f_name, reqs in formations_cfg.items():
            if all(int(counts.get(pos, 0)) == int(qty) for pos, qty in reqs.items()):
                return str(f_name)

    def_count = int(counts.get("Lateral", 0)) + int(counts.get("Zagueiro", 0))
    mei_count = int(counts.get("Meia", 0))
    ata_count = int(counts.get("Atacante", 0))
    candidate = f"{def_count}-{mei_count}-{ata_count}"
    if def_count > 0 and mei_count > 0 and ata_count > 0:
        return candidate
    return "4-3-3"


def validate_lineup_rules(
    selected_df: pd.DataFrame | None,
    reservas: dict | None,
    formation_name: str | None = None,
    formations_cfg: dict | None = None,
    captain_id: int | None = None,
    super_sub_id: int | None = None,
    max_per_club: int | None = None,
) -> tuple[bool, list[str]]:
    """Valida as regras oficiais do Cartola FC para titulares, capitão e banco de reservas."""
    errors: list[str] = []
    if selected_df is None or selected_df.empty:
        return False, ["Nenhum atleta titular selecionado."]

    if len(selected_df) < 12:
        errors.append(f"O time titular possui apenas {len(selected_df)} de 12 atletas necessários.")
    elif len(selected_df) > 12:
        errors.append(f"O time titular possui {len(selected_df)} atletas (máximo permitido: 12).")

    if "ID" in selected_df.columns and selected_df["ID"].nunique() != len(selected_df):
        errors.append("Existem atletas duplicados entre os titulares.")

    if "Is_Valid_Match" in selected_df.columns:
        invalid_matches = selected_df[selected_df["Is_Valid_Match"] == False]  # noqa: E712
        if not invalid_matches.empty:
            nomes = ", ".join(invalid_matches["Nome"].astype(str).tolist())
            errors.append(f"Atletas com partida adiada/inválida na rodada: **{nomes}**.")

    if "Status_ID" in selected_df.columns:
        non_prov = selected_df[selected_df["Status_ID"].notna() & (selected_df["Status_ID"].astype(int) != 7)]
        if not non_prov.empty:
            nomes = ", ".join(non_prov["Nome"].astype(str).tolist())
            errors.append(f"Titulares fora do status 'Provável': **{nomes}**.")

    if formation_name and formations_cfg and formation_name in formations_cfg:
        reqs = formations_cfg[formation_name]
        counts = selected_df["Posicao"].value_counts().to_dict()
        for pos, qty in reqs.items():
            actual = int(counts.get(pos, 0))
            if actual != int(qty):
                errors.append(f"Formação **{formation_name}** exige {qty}x {pos}, mas possui {actual}.")

    # Validação do Capitão
    eff_cap_id = captain_id
    if eff_cap_id is None and "Is_Capitao" in selected_df.columns and selected_df["Is_Capitao"].any():
        eff_cap_id = int(selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"])

    if eff_cap_id is not None and "ID" in selected_df.columns:
        cap_rows = selected_df[selected_df["ID"] == int(eff_cap_id)]
        if cap_rows.empty:
            errors.append("O capitão selecionado não está entre os titulares.")
        elif cap_rows.iloc[0].get("Posicao") == "Técnico":
            errors.append("Pela regra oficial do Cartola FC, o **Técnico** não pode ser Capitão.")

    if max_per_club and max_per_club > 0 and "Clube" in selected_df.columns:
        club_counts = selected_df["Clube"].value_counts()
        exceeded = club_counts[club_counts > int(max_per_club)]
        for club, cnt in exceeded.items():
            errors.append(f"Clube **{club}** possui {cnt} titulares (limite configurado: {max_per_club}).")

    # Validação de Reservas
    reserves_ids_set: set[int] = set()
    if reservas:
        for r_pos, r_obj in reservas.items():
            if not hasattr(r_obj, "get"):
                continue
            r_id = r_obj.get("ID")
            if r_id is not None:
                reserves_ids_set.add(int(r_id))
                if "ID" in selected_df.columns and int(r_id) in set(selected_df["ID"].astype(int).tolist()):
                    errors.append(f"O reserva **{r_obj.get('Nome')}** ({r_pos}) também está listado nos titulares.")

            s_sub = selected_df[selected_df["Posicao"] == r_pos]
            if s_sub.empty:
                errors.append(
                    f"A posição **{r_pos}** não é utilizada nesta formação tática, portanto não pode conter reserva."
                )
                continue
            min_p = float(s_sub["Preco"].min())
            r_p = float(r_obj.get("Preco", 999.0))
            if r_p > min_p:
                errors.append(
                    f"O reserva **{r_obj.get('Nome')}** ({r_pos} - C$ {r_p:.2f}) custa mais que o titular mais barato "
                    f"da posição (C$ {min_p:.2f}). Regra oficial da Globo: o reserva deve custar no máximo o valor do titular mais barato."
                )
            status_id = r_obj.get("Status_ID")
            if status_id is not None and int(status_id) != 7:
                st_nome = r_obj.get("Status_Nome", "Não Provável")
                errors.append(
                    f"O reserva **{r_obj.get('Nome')}** ({r_pos}) possui status **'{st_nome}'**. "
                    "Apenas atletas com status **'Provável'** são permitidos."
                )

    if super_sub_id is not None and reserves_ids_set and int(super_sub_id) not in reserves_ids_set:
        errors.append("O Reserva de Luxo selecionado não pertence ao banco de reservas atual.")

    return len(errors) == 0, errors


def compute_live_effective_points(
    selected_df: pd.DataFrame,
    reservas: dict | None,
    pontuados: dict,
    captain_id: int | None = None,
    super_sub_pos: str | None = None,
    partidas_data: dict | None = None,
    now_ts: float | None = None,
) -> dict:
    """
    Calcula a pontuação parcial bruta e efetiva do time ao vivo aplicando:
    1) Substituição automática por ausência de titular (quando o jogo do titular já iniciou/encerrou);
    2) Acionamento do Reserva de Luxo (quando o reserva pontua mais que o pior titular da posição).
    """
    if selected_df is None or selected_df.empty:
        return {
            "raw_points": 0.0,
            "effective_points": 0.0,
            "absence_swaps": [],
            "luxury_swap": None,
            "playing_count": 0,
            "valorizando_count": 0,
            "desvalorizando_count": 0,
        }

    cap_id = captain_id
    if cap_id is None and "Is_Capitao" in selected_df.columns and selected_df["Is_Capitao"].any():
        cap_id = int(selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"])

    started_clubs: set[str] | None = None
    if partidas_data and partidas_data.get("partidas"):
        current_ts = now_ts if now_ts is not None else time.time()
        clubes_map = partidas_data.get("clubes", {})
        started_clubs = set()
        for match in partidas_data.get("partidas", []):
            status_tr = str(match.get("status_transmissao_tr", "") or "").upper()
            match_ts = match.get("timestamp")
            has_started = status_tr in ("EM_ANDAMENTO", "ENCERRADA", "FINALIZADA") or (
                match_ts is not None and float(match_ts) <= current_ts
            )
            if has_started:
                for key in ("clube_casa_id", "clube_visitante_id"):
                    c_id = str(match.get(key, ""))
                    abrev = clubes_map.get(c_id, {}).get("abreviacao")
                    if abrev:
                        started_clubs.add(str(abrev))
                    if c_id:
                        started_clubs.add(c_id)

    raw_points = 0.0
    playing_count = 0
    valorizando_count = 0
    desvalorizando_count = 0
    starters_status: list[dict] = []

    for _, p in selected_df.iterrows():
        a_id = int(p["ID"])
        a_id_str = str(a_id)
        is_cap = cap_id is not None and a_id == int(cap_id)
        preco_p = float(p.get("Preco", 10.0) or 10.0)
        min_val_p = float(p.get("Min_Val", preco_p * 0.37) or preco_p * 0.37)

        pinfo = pontuados.get(a_id_str)
        acted = pinfo is not None and pinfo.get("entrou_em_campo", True) is not False
        pts_base = float(pinfo.get("pontuacao", 0.0) or 0.0) if pinfo is not None else None
        pts_with_cap = (pts_base * 1.5 if is_cap else pts_base) if pts_base is not None else 0.0

        if pinfo is not None:
            raw_points += pts_with_cap
            if acted:
                playing_count += 1
            if (pts_base or 0.0) >= min_val_p:
                valorizando_count += 1
            else:
                desvalorizando_count += 1

        club_key = str(p.get("Clube_ID") or p.get("Clube") or "")
        club_abrev = str(p.get("Clube") or "")
        if started_clubs is not None:
            match_started = (club_key in started_clubs) or (club_abrev in started_clubs)
        else:
            match_started = len(pontuados) > 0

        starters_status.append(
            {
                "id": a_id,
                "nome": str(p.get("Nome", "")),
                "pos": str(p.get("Posicao", "")),
                "clube": club_abrev,
                "is_cap": is_cap,
                "acted": acted,
                "pts_base": pts_base if acted else 0.0,
                "pts_effective": pts_with_cap if acted else 0.0,
                "match_started": match_started,
            }
        )

    effective_points = raw_points
    absence_swaps: list[dict] = []
    used_reserve_positions: set[str] = set()

    # 1. Substituições por ausência (1 reserva por posição pode substituir 1 titular ausente)
    if reservas:
        for pos, r in reservas.items():
            if not hasattr(r, "get"):
                continue
            r_id = r.get("ID")
            if r_id is None:
                continue
            r_info = pontuados.get(str(int(r_id)))
            r_acted = r_info is not None and r_info.get("entrou_em_campo", True) is not False
            if not r_acted:
                continue
            r_pts = float(r_info.get("pontuacao", 0.0) or 0.0)

            absent_starters = [
                s for s in starters_status if s["pos"] == pos and (not s["acted"]) and s["match_started"]
            ]
            if absent_starters:
                target_out = absent_starters[0]
                effective_points += r_pts
                used_reserve_positions.add(pos)
                absence_swaps.append(
                    {
                        "pos": pos,
                        "out_id": target_out["id"],
                        "out_name": target_out["nome"],
                        "in_id": int(r_id),
                        "in_name": str(r.get("Nome", "")),
                        "pts_added": round(r_pts, 2),
                    }
                )

    # 2. Acionamento do Reserva de Luxo (apenas se não entrou por ausência e todos titulares da posição atuaram)
    luxury_swap: dict | None = None
    if reservas and super_sub_pos and super_sub_pos in reservas and super_sub_pos not in used_reserve_positions:
        r = reservas[super_sub_pos]
        if hasattr(r, "get") and r.get("ID") is not None:
            r_id = int(r["ID"])
            r_info = pontuados.get(str(r_id))
            r_acted = r_info is not None and r_info.get("entrou_em_campo", True) is not False
            if r_acted:
                r_pts = float(r_info.get("pontuacao", 0.0) or 0.0)
                pos_titulares = [s for s in starters_status if s["pos"] == super_sub_pos]
                if pos_titulares and all(s["acted"] for s in pos_titulares):
                    non_cap = [s for s in pos_titulares if not s["is_cap"]]
                    candidates_out = non_cap if non_cap else pos_titulares
                    worst = min(candidates_out, key=lambda x: x["pts_effective"])
                    if r_pts > worst["pts_effective"]:
                        delta = round(r_pts - worst["pts_effective"], 2)
                        effective_points += delta
                        luxury_swap = {
                            "pos": super_sub_pos,
                            "out_id": worst["id"],
                            "out_name": worst["nome"],
                            "out_pts": round(worst["pts_effective"], 2),
                            "in_id": r_id,
                            "in_name": str(r.get("Nome", "")),
                            "in_pts": round(r_pts, 2),
                            "pts_added": delta,
                        }

    return {
        "raw_points": round(raw_points, 2),
        "effective_points": round(effective_points, 2),
        "absence_swaps": absence_swaps,
        "luxury_swap": luxury_swap,
        "playing_count": playing_count,
        "valorizando_count": valorizando_count,
        "desvalorizando_count": desvalorizando_count,
    }


def parse_globo_team_payload(user_glb_team: dict) -> dict:
    """Extrai IDs de titulares, capitão, reserva de luxo e reservas do payload da API da Globo."""
    raw_atletas = user_glb_team.get("atletas", [])
    starters_ids: list[int] = []
    for a in raw_atletas:
        a_id = a.get("atleta_id", a.get("id")) if isinstance(a, dict) else a
        if a_id is not None:
            try:
                starters_ids.append(int(a_id))
            except (ValueError, TypeError):
                pass

    cap_id_raw = user_glb_team.get("capitao_id") or user_glb_team.get("capitao")
    cap_id = int(cap_id_raw) if cap_id_raw else None

    super_sub_id_raw = user_glb_team.get("reserva_luxo_id") or user_glb_team.get("reserva_luxo")
    super_sub_id = int(super_sub_id_raw) if super_sub_id_raw else None

    raw_reservas = user_glb_team.get("reservas", {})
    reserves_ids: dict[str, int] = {}

    if isinstance(raw_reservas, dict):
        for k, val in raw_reservas.items():
            try:
                pos_name = POS_ID_TO_NAME.get(int(k))
            except (ValueError, TypeError):
                pos_name = POS_NAME_MAP.get(str(k).lower().strip())

            if not pos_name and isinstance(val, dict) and "posicao_id" in val:
                pos_name = POS_ID_TO_NAME.get(int(val["posicao_id"]))

            r_id = None
            if isinstance(val, dict):
                r_id = val.get("atleta_id", val.get("id"))
            elif val is not None:
                try:
                    r_id = int(val)
                except (ValueError, TypeError):
                    pass

            if pos_name and r_id:
                reserves_ids[pos_name] = int(r_id)

    elif isinstance(raw_reservas, list):
        for item in raw_reservas:
            if isinstance(item, dict):
                p_id = item.get("posicao_id")
                pos_name = POS_ID_TO_NAME.get(int(p_id)) if p_id else None
                a_id = item.get("atleta_id", item.get("id"))
                if pos_name and a_id:
                    reserves_ids[pos_name] = int(a_id)

    return {
        "starters_ids": starters_ids,
        "cap_id": cap_id,
        "super_sub_id": super_sub_id,
        "reserves_ids": reserves_ids,
    }


def _build_team_snapshot_from_payload(
    glb_payload: dict,
    rodada_int: int,
    mercado_data: dict,
    partidas_data: dict,
    scorer,
    formations_cfg: dict | None = None,
) -> dict | None:
    """Converte um payload da API da Globo em snapshot estruturado para exibição/edição."""
    parsed = parse_globo_team_payload(glb_payload)
    starters_ids = parsed["starters_ids"]
    if not starters_ids:
        return None

    cap_id = parsed["cap_id"]
    super_sub_id = parsed["super_sub_id"]
    reserves_ids = parsed["reserves_ids"]

    all_needed_ids = list(set(starters_ids + list(reserves_ids.values())))
    full_df = scorer.process_data(mercado_data, partidas_data, target_athlete_ids=all_needed_ids)
    starters_df = full_df[full_df["ID"].isin(starters_ids)].copy()

    if starters_df.empty:
        return None

    non_coach = starters_df[starters_df["Posicao"] != "Técnico"]
    valid_caps = non_coach["ID"].tolist() if not non_coach.empty else starters_df["ID"].tolist()
    if cap_id not in valid_caps:
        pool = non_coach if not non_coach.empty else starters_df
        cap_id = int(pool.sort_values(by="Media_Ajustada", ascending=False).iloc[0]["ID"])

    starters_df["Is_Capitao"] = starters_df["ID"] == cap_id

    reserves_dict: dict = {}
    super_sub_pos = None
    for pos, r_id in reserves_ids.items():
        sub_df = full_df[full_df["ID"] == r_id]
        if not sub_df.empty:
            r_series = sub_df.iloc[0].copy()
            starter_pos_players = starters_df[starters_df["Posicao"] == pos]
            non_cap_pos = starter_pos_players[starter_pos_players["ID"] != cap_id]
            worst_starter_xp = (
                float(non_cap_pos["Media_Ajustada"].min())
                if not non_cap_pos.empty
                else (float(starter_pos_players["Media_Ajustada"].min()) * 1.5 if not starter_pos_players.empty else 0.0)
            )
            r_series["Worst_Starter_XP"] = worst_starter_xp
            r_xp = float(r_series.get("Media_Ajustada", 0.0) or 0.0)
            r_up = float(r_series.get("Upside", r_xp) or r_xp)
            gain = TeamOptimizer.compute_luxury_gain(
                pos=pos,
                res_xp=r_xp,
                res_upside=r_up,
                sg_prob_pct=r_series.get("SG_Prob"),
                worst_target_xp=worst_starter_xp,
                n_non_cap_starters=len(non_cap_pos),
            )
            r_series["Expected_Gain"] = gain
            r_series["Luxury_Gain"] = gain
            reserves_dict[pos] = r_series
            if super_sub_id and int(r_id) == int(super_sub_id):
                super_sub_pos = pos

    if not super_sub_pos or super_sub_pos not in reserves_dict:
        if "Atacante" in reserves_dict:
            super_sub_pos = "Atacante"
        elif "Meia" in reserves_dict:
            super_sub_pos = "Meia"
        elif reserves_dict:
            super_sub_pos = list(reserves_dict.keys())[0]
        else:
            super_sub_pos = "Atacante"

    formation = infer_formation(starters_df, formations_cfg)
    starters_records = starters_df.to_dict(orient="records")
    for rec in starters_records:
        rec["Is_Capitao"] = int(rec["ID"]) == int(cap_id)

    reserves_records = {
        pos: {**(r.to_dict() if hasattr(r, "to_dict") else dict(r)), "Is_Super_Sub": (pos == super_sub_pos)}
        for pos, r in reserves_dict.items()
    }

    total_cost = float(starters_df["Preco"].sum())
    cap_match = starters_df[starters_df["ID"] == int(cap_id)]
    cap_bonus = float(cap_match["Media_Ajustada"].iloc[0] * 0.5) if not cap_match.empty else 0.0

    return {
        "rodada": int(rodada_int),
        "formation": formation,
        "saved_at": datetime.now().isoformat(),
        "total_cost": total_cost,
        "total_xp_projected": round(float(starters_df["Media_Ajustada"].sum() + cap_bonus), 2),
        "captain_id": int(cap_id),
        "super_sub_pos": super_sub_pos,
        "starters_ids": [int(i) for i in starters_df["ID"].tolist()],
        "reserves_ids": {pos: int(r["ID"]) for pos, r in reserves_dict.items()},
        "starters": starters_records,
        "reserves": reserves_records,
        "_source": "globo_api",
    }


def fetch_team_for_round(
    api,
    token: str | None,
    public_team_id: int | None,
    target_round: int,
    live_round: int | None,
    status_mercado: int,
    mercado_data: dict,
    partidas_data: dict,
    scorer,
    formations_cfg: dict | None = None,
) -> dict | None:
    """
    Resolve a escalação oficial de uma rodada tentando:
    1) Snapshot salvo localmente ou no Google Sheets da rodada exata;
    2) API autenticada (auth/time) quando target_round == live_round;
    3) API pública da Globo (time/id/{id}/{rodada}) para rodadas fechadas/passadas.
    """
    saved = load_official_team(rodada=target_round)
    if saved and str(saved.get("rodada")) == str(target_round):
        return saved

    if live_round is not None and int(target_round) == int(live_round) and token:
        glb_team = api.get_user_team(token)
        if glb_team:
            glb_round = glb_team.get("rodada") or glb_team.get("time", {}).get("rodada_atual")
            if glb_round is None or str(glb_round) == str(target_round):
                built = _build_team_snapshot_from_payload(
                    glb_team,
                    int(target_round),
                    mercado_data,
                    partidas_data,
                    scorer,
                    formations_cfg=formations_cfg,
                )
                if built:
                    return built

    if public_team_id:
        use_round_param = target_round if (live_round is None or int(target_round) < int(live_round) or status_mercado != 1) else None
        pub_team = api.get_public_team(public_team_id, rodada=use_round_param)
        if pub_team:
            pub_round = pub_team.get("rodada_atual") or pub_team.get("rodada") or target_round
            if str(pub_round) == str(target_round):
                built = _build_team_snapshot_from_payload(
                    pub_team,
                    int(target_round),
                    mercado_data,
                    partidas_data,
                    scorer,
                    formations_cfg=formations_cfg,
                )
                if built:
                    return built

    return None


def sync_team_from_globo(
    api,
    token: str,
    rodada_num: int | str,
    mercado_data: dict,
    partidas_data: dict,
    scorer,
    formations_cfg: dict | None = None,
) -> tuple[bool, str, dict]:
    """
    Busca a escalação mais recente da conta oficial do Cartola FC,
    processa titulares e reservas com os metadados do modelo
    e persiste como time oficial ativo (JSON local + Google Sheets).
    """
    if not token:
        return (
            False,
            "Token de autenticação não encontrado. Conecte sua conta Globo no menu lateral para sincronizar.",
            {},
        )

    try:
        user_glb_team = api.get_user_team(token)
    except Exception as e:
        return False, f"Falha ao conectar à API da Globo: {e}", {}

    if not user_glb_team:
        return (
            False,
            "Não foi possível obter a escalação da Globo. Verifique se seu token expirou ou renove a sessão.",
            {},
        )

    parsed = parse_globo_team_payload(user_glb_team)
    starters_ids = parsed["starters_ids"]
    cap_id = parsed["cap_id"]
    super_sub_id = parsed["super_sub_id"]
    reserves_ids = parsed["reserves_ids"]

    if not starters_ids:
        return False, "Nenhum atleta titular encontrado no time retornado pelo Cartola FC.", {}

    all_needed_ids = list(set(starters_ids + list(reserves_ids.values())))
    full_df = scorer.process_data(mercado_data, partidas_data, target_athlete_ids=all_needed_ids)

    starters_df = full_df[full_df["ID"].isin(starters_ids)].copy()

    non_coach = starters_df[starters_df["Posicao"] != "Técnico"]
    valid_cap_ids = non_coach["ID"].tolist() if not non_coach.empty else starters_df["ID"].tolist()
    if cap_id not in valid_cap_ids:
        if not non_coach.empty:
            cap_id = int(non_coach.sort_values(by="Media_Ajustada", ascending=False).iloc[0]["ID"])
        elif not starters_df.empty:
            cap_id = int(starters_df.sort_values(by="Media_Ajustada", ascending=False).iloc[0]["ID"])
        else:
            cap_id = starters_ids[0]

    starters_df["Is_Capitao"] = starters_df["ID"] == cap_id

    reserves_dict: dict = {}
    super_sub_pos = None
    for pos, r_id in reserves_ids.items():
        sub_df = full_df[full_df["ID"] == r_id]
        if not sub_df.empty:
            r_series = sub_df.iloc[0].copy()
            starter_pos_players = starters_df[starters_df["Posicao"] == pos]
            non_cap_pos = starter_pos_players[starter_pos_players["ID"] != cap_id]
            worst_starter_xp = (
                float(non_cap_pos["Media_Ajustada"].min())
                if not non_cap_pos.empty
                else (float(starter_pos_players["Media_Ajustada"].min()) * 1.5 if not starter_pos_players.empty else 0.0)
            )
            r_series["Worst_Starter_XP"] = worst_starter_xp
            r_xp = float(r_series.get("Media_Ajustada", 0.0) or 0.0)
            r_up = float(r_series.get("Upside", r_xp) or r_xp)
            gain = TeamOptimizer.compute_luxury_gain(
                pos=pos,
                res_xp=r_xp,
                res_upside=r_up,
                sg_prob_pct=r_series.get("SG_Prob"),
                worst_target_xp=worst_starter_xp,
                n_non_cap_starters=len(non_cap_pos),
            )
            r_series["Expected_Gain"] = gain
            r_series["Luxury_Gain"] = gain
            reserves_dict[pos] = r_series
            if super_sub_id and int(r_id) == int(super_sub_id):
                super_sub_pos = pos

    if not super_sub_pos or super_sub_pos not in reserves_dict:
        if "Atacante" in reserves_dict:
            super_sub_pos = "Atacante"
        elif "Meia" in reserves_dict:
            super_sub_pos = "Meia"
        elif reserves_dict:
            super_sub_pos = list(reserves_dict.keys())[0]
        else:
            super_sub_pos = "Atacante"

    actual_round = rodada_num
    if user_glb_team.get("rodada"):
        try:
            actual_round = int(user_glb_team["rodada"])
        except (ValueError, TypeError):
            pass
    elif actual_round == "?" or actual_round is None:
        actual_round = 1

    formation = infer_formation(starters_df, formations_cfg)
    saved_meta = save_official_team(
        rodada=actual_round,
        starters_df=starters_df,
        captain_id=cap_id,
        reserves_dict=reserves_dict,
        super_sub_pos=super_sub_pos,
        formation=formation,
    )

    patrimonio_val = None
    glb_pat = (
        user_glb_team.get("patrimonio")
        or user_glb_team.get("time", {}).get("patrimonio")
        or user_glb_team.get("patrimonio_num")
    )
    if glb_pat is not None:
        try:
            patrimonio_val = float(glb_pat)
        except (ValueError, TypeError):
            pass

    return (
        True,
        f"Time da Rodada {actual_round} ({formation}) sincronizado com sucesso da Globo ({len(starters_df)} titulares e {len(reserves_dict)} reservas)!",
        {
            "patrimonio": patrimonio_val,
            "rodada": actual_round,
            "formation": formation,
            "saved_cloud": saved_meta.get("_saved_cloud", False),
            "cloud_error": saved_meta.get("_cloud_error"),
        },
    )
