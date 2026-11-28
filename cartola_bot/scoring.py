import numpy as np
import pandas as pd


class Scorer:
    """Classe responsável pelo processamento estatístico e cálculo de pontuação esperada (xP) e teto de pontos."""

    def __init__(self, config):
        self.config = config["scoring"]
        self.defaults = config["defaults"]

        # Calibração Bayesiana Adaptativa: priors por posição (média histórica típica do Brasileirão)
        self.position_priors = {
            "Goleiro": 3.2,
            "Lateral": 3.8,
            "Zagueiro": 3.5,
            "Meia": 4.5,
            "Atacante": 5.0,
            "Técnico": 4.0,
        }
        self.shrinkage_k = 5
        self.bias_correction = 0.92

        # Matriz de Clássicos Regionais (Dérbis) do Futebol Brasileiro
        self.derby_pairs = [
            ({"PAL", "COR"}, "Derby Paulista"),
            ({"PAL", "SAO"}, "Choque-Rei"),
            ({"COR", "SAO"}, "Majestoso"),
            ({"SAN", "COR"}, "Clássico Alvinegro"),
            ({"SAN", "PAL"}, "Clássico da Saudade"),
            ({"SAN", "SAO"}, "San-São"),
            ({"FLA", "FLU"}, "Fla-Flu"),
            ({"FLA", "VAS"}, "Clássico dos Milhões"),
            ({"BOT", "FLA"}, "Clássico da Rivalidade"),
            ({"BOT", "FLU"}, "Clássico Vovô"),
            ({"BOT", "VAS"}, "Clássico da Amizade"),
            ({"FLU", "VAS"}, "Clássico dos Gigantes"),
            ({"CAM", "CRU"}, "Clássico Mineiro"),
            ({"CAM", "AME"}, "Clássico das Multidões"),
            ({"CRU", "AME"}, "Coelho vs Raposa"),
            ({"GRE", "INT"}, "Gre-Nal"),
            ({"JUV", "GRE"}, "Juve-Gre"),
            ({"JUV", "INT"}, "Juve-Nal"),
            ({"BAH", "VIT"}, "Ba-Vi"),
            ({"CAP", "CFC"}, "Athletiba"),
            ({"CAP", "PAR"}, "Paratico"),
            ({"CFC", "PAR"}, "Paratiba"),
            ({"CEA", "FOR"}, "Clássico-Rei"),
            ({"GOI", "ACG"}, "Clássico do Centro-Oeste"),
            ({"GOI", "VIL"}, "Derby Goiano"),
            ({"CHA", "AVA"}, "Clássico Catarinense"),
            ({"CHA", "CRI"}, "Clássico Catarinense"),
            ({"AVA", "FIG"}, "Clássico de Florianópolis"),
        ]

    @staticmethod
    def estimate_min_valorizar(preco: float, ult_pts: float, var_ant: float, jogos: int, api_min_val=None) -> float:
        """
        Retorna o mínimo para valorizar da API quando disponível ou uma estimativa
        dinâmica baseada em preço, pontuação da última rodada e variação recente.
        """
        if api_min_val is not None and not pd.isna(api_min_val):
            try:
                return round(float(api_min_val), 2)
            except (TypeError, ValueError):
                pass
        if jogos > 0:
            est = 0.42 * float(ult_pts) + 0.24 * float(preco) - 0.12 * float(var_ant)
            lo = max(0.5, float(preco) * 0.15)
            hi = float(preco) * 0.85 + 3.0
            return round(float(np.clip(est, lo, max(lo, hi))), 2)
        return round(float(preco) * 0.37, 2)

    def process_data(self, mercado_data, partidas_data, target_athlete_ids=None):
        """Processa os dados brutos e calcula o xP com Fator Momento, partidas válidas e Matriz de Cedência."""
        atletas = mercado_data.get("atletas", [])
        clubes = mercado_data.get("clubes", {})
        posicoes = mercado_data.get("posicoes", {})

        partidas_list = partidas_data.get("partidas", []) if isinstance(partidas_data, dict) else []
        has_fixtures_list = len(partidas_list) > 0

        # 1. Mapeamento das partidas com Fator Momento e flag valida
        partidas_info = self._process_partidas(partidas_data or {})
        weights = self.config.get("weights", {})

        home_atk_mult = weights.get("home_attack_multiplier", 1.15)
        away_atk_mult = weights.get("away_attack_multiplier", 0.85)
        home_def_mult = weights.get("home_defense_multiplier", 1.05)
        away_def_mult = weights.get("away_defense_multiplier", 0.95)
        opp_weight = weights.get("opp_strength_weight", 0.015)
        nonlinear_boost = weights.get("nonlinear_opp_boost", True)
        z4_attack_boost = weights.get("z4_attack_boost", 0.22)

        # 2. Matriz de Cedência de Scouts Coletiva por Clube (normalizada por jogos)
        club_concessions = self._calculate_club_concessions(atletas)

        processed = []
        club_line_players = {}
        target_ids_set = {int(x) for x in target_athlete_ids} if target_athlete_ids else set()

        for a in atletas:
            a_id = a.get("atleta_id")
            is_target = a_id in target_ids_set
            if a.get("status_id") != 7 and not is_target:  # Apenas prováveis ou alvos fixados
                continue

            pos_id = str(a.get("posicao_id", ""))
            clube_id = str(a.get("clube_id", ""))
            posicao = posicoes.get(pos_id, {}).get("nome", "Desconhecida")

            media_bruta = float(a.get("media_num", 0) or 0)
            preco = float(a.get("preco_num", 0) or 0)
            jogos = int(a.get("jogos_num", 0) or 0)
            ult_pts = float(a.get("pontos_num", 0) or 0)
            var_ant = float(a.get("variacao_num", 0) or 0)
            scout = a.get("scout") or {}

            matchup = partidas_info.get(clube_id)
            if has_fixtures_list:
                has_valid_match = bool(matchup and matchup.get("is_valid", True))
            else:
                has_valid_match = True

            clube_obj = clubes.get(clube_id, {})
            clube_nome = clube_obj.get("nome", "Desconhecido")
            clube_abrev = clube_obj.get("abreviacao", clube_nome)
            escudo_url = clube_obj.get("escudos", {}).get("60x60", "")
            foto_url = (a.get("foto") or "").replace("FORMATO", "220x220")

            status_id = a.get("status_id")
            status_map = {7: "Provável", 2: "Dúvida", 3: "Suspenso", 5: "Contundido", 6: "Nulo"}
            status_nome = status_map.get(status_id, "Desconhecido")

            min_valorizar = self.estimate_min_valorizar(
                preco=preco,
                ult_pts=ult_pts,
                var_ant=var_ant,
                jogos=jogos,
                api_min_val=a.get("minimo_para_valorizar"),
            )

            # Partida adiada/inválida ou clube sem jogo na rodada: exclui do pool normal; zera xP para auditoria
            if not has_valid_match:
                if not is_target:
                    continue

                opp_id = matchup.get("opp_id", "") if matchup else ""
                is_home = bool(matchup.get("is_home", True)) if matchup else False
                opp_abrev = clubes.get(opp_id, {}).get("abreviacao", "ADI") if opp_id else "SEM JOGO"
                confronto_str = (
                    f"{clube_abrev if is_home else opp_abrev} x {opp_abrev if is_home else clube_abrev} (Inválido)"
                    if opp_id
                    else "Sem partida válida na rodada"
                )
                processed.append(
                    {
                        "ID": a_id,
                        "Nome": a.get("apelido", "Sem Nome"),
                        "Posicao": posicao,
                        "Clube": clube_abrev,
                        "Clube_Nome": clube_nome,
                        "Clube_ID": clube_id,
                        "Preco": preco,
                        "Media": media_bruta,
                        "Min_Val": min_valorizar,
                        "Val_Margin": round(0.0 - min_valorizar, 2),
                        "Pontos_Ultima": round(ult_pts, 2),
                        "Variacao_Ultima": round(var_ant, 2),
                        "Media_Ajustada": 0.0,
                        "Upside": 0.0,
                        "SG_Prob": 0.0,
                        "Jogos": jogos,
                        "Goals_Per_Game": round(scout.get("G", 0) / max(1, jogos), 2),
                        "Is_Derby": bool(matchup.get("is_derby", False)) if matchup else False,
                        "Derby_Name": matchup.get("derby_name", "") if matchup else "",
                        "Is_Valid_Match": False,
                        "Foto": foto_url,
                        "Escudo": escudo_url,
                        "Confronto": confronto_str,
                        "Is_Home": is_home,
                        "Opp_Abrev": opp_abrev,
                        "Status_ID": status_id,
                        "Status_Nome": status_nome,
                        "Tag": "Jogo Inválido",
                        "Tag_Color": "#ef4444",
                        "Status_Consultoria": "TROCAR",
                        "Justificativa": "⚠️ Partida adiada ou inválida para esta rodada do Cartola FC (0 pts).",
                    }
                )
                continue

            is_home = matchup["is_home"] if matchup else True
            opp_id = matchup.get("opp_id", "") if matchup else ""
            opp_pos = matchup["opp_pos"] if matchup else 10
            sg_prob = matchup["sg_prob"] if matchup else 0.30
            momentum = matchup["momentum"] if matchup else 1.0

            opp_concession = club_concessions.get(
                opp_id,
                {"defensive_leak": 1.0, "fouls_rate": 1.0, "shots_rate": 1.0},
            )

            mando_factor = (home_atk_mult if is_home else away_atk_mult) * momentum
            def_mando = (home_def_mult if is_home else away_def_mult) * momentum
            opp_pos_factor = 1.0 + (opp_pos - 10.5) * opp_weight

            # Decomposição granular completa de scouts individuais por jogo
            num_j = max(1, jogos)
            ds_pts = (scout.get("DS", 0) * 1.2) / num_j
            fin_pts = (scout.get("FD", 0) * 1.2 + scout.get("FF", 0) * 0.8 + scout.get("FT", 0) * 3.0) / num_j
            fs_pts = (scout.get("FS", 0) * 0.5) / num_j
            g_pts = (scout.get("G", 0) * 8.0) / num_j
            a_pts = (scout.get("A", 0) * 5.0) / num_j
            de_pts = (scout.get("DE", 0) * 1.0) / num_j
            dp_pts = (scout.get("DP", 0) * 7.0) / num_j
            gs_pts_hist = (scout.get("GS", 0) * -1.0) / num_j
            penal_pts = (
                scout.get("CA", 0) * -1.0
                + scout.get("CV", 0) * -3.0
                + scout.get("FC", 0) * -0.3
                + scout.get("PC", 0) * -1.0
                + scout.get("GC", 0) * -3.0
                + scout.get("PP", 0) * -4.0
                + scout.get("I", 0) * -0.1
            ) / num_j

            # 1. Defensores (Goleiro, Lateral, Zagueiro)
            if posicao in ["Goleiro", "Lateral", "Zagueiro"]:
                total_sg = scout.get("SG", 0)
                avg_sg_points = (total_sg * 5.0 / num_j) if jogos > 0 else 1.5

                if posicao == "Goleiro":
                    # Remove SG passado e devolve GS passados já descontados na media_bruta
                    media_limpa_gk = max(0.0, media_bruta - avg_sg_points - gs_pts_hist)
                    adjusted_de = de_pts * opp_concession["shots_rate"]
                    base_est = (
                        (media_limpa_gk + (adjusted_de - de_pts) + dp_pts * 0.15)
                        if jogos >= 3
                        else media_limpa_gk
                    )
                    expected_gs_if_concede = 1.35 * opp_concession["defensive_leak"]
                    sg_net_gk = (sg_prob * 5.0) - ((1.0 - sg_prob) * expected_gs_if_concede * 1.0)
                    xp = (base_est * def_mando) + sg_net_gk
                else:
                    # Laterais/Zagueiros não perdem pontos por GS na regra oficial
                    media_basica = max(0.0, media_bruta - avg_sg_points)
                    adjusted_ds = ds_pts * opp_concession["fouls_rate"]
                    scout_expectancy = adjusted_ds + fs_pts + fin_pts + penal_pts + g_pts * 0.35 + a_pts * 0.35
                    base_est = (0.5 * media_basica + 0.5 * scout_expectancy) if jogos >= 3 else media_basica
                    sg_expected = sg_prob * 5.0
                    xp = (base_est * def_mando) + sg_expected

            # 2. Meias e Atacantes
            elif posicao in ["Meia", "Atacante"]:
                leak_factor = opp_concession["defensive_leak"]
                if jogos >= 3:
                    offensive_scouts = (
                        g_pts * leak_factor
                        + a_pts * leak_factor
                        + fin_pts * opp_concession["shots_rate"]
                        + fs_pts * opp_concession["fouls_rate"]
                        + ds_pts
                        + penal_pts
                    )
                    base_est = 0.4 * media_bruta + 0.6 * offensive_scouts
                else:
                    base_est = media_bruta

                atk_opp_factor = opp_pos_factor
                if nonlinear_boost:
                    if opp_pos >= 15:
                        vuln_ratio = max(0.0, (opp_pos - 14) / 6.0)
                        nonlin_bonus = (vuln_ratio**1.35) * z4_attack_boost * (1.25 if is_home else 0.85)
                        leak_bonus = max(0.0, (leak_factor - 1.0) * 0.35)
                        atk_opp_factor += nonlin_bonus + leak_bonus
                    elif opp_pos <= 3 and not is_home:
                        atk_opp_factor -= 0.06

                xp = base_est * mando_factor * atk_opp_factor

            # 3. Técnico (refinado abaixo após processar atletas do clube)
            else:
                xp = media_bruta * def_mando

            xp = max(0.0, xp)

            # Shrinkage bayesiano adaptativo + calibração de viés
            if posicao != "Técnico" and jogos > 0:
                prior = self.position_priors.get(posicao, 4.0)
                if jogos < 6:
                    k_shrink = 5.0
                    bias_mult = 0.92
                elif jogos < 15:
                    k_shrink = 3.0
                    bias_mult = 0.95
                else:
                    k_shrink = 1.0
                    bias_mult = 0.98

                xp = (jogos * xp + k_shrink * prior) / (jogos + k_shrink)
                xp = xp * bias_mult

            xp = round(max(0.0, xp), 2)
            val_margin = round(xp - min_valorizar, 2)

            # Teto / Upside Estratégico
            goals_per_game = scout.get("G", 0) / num_j
            if posicao in ["Meia", "Atacante"]:
                matchup_mult = 1.35 if (is_home and opp_pos >= 15) else (1.15 if is_home else 0.95)
                artilheiro_mult = min(1.30, 1.0 + (goals_per_game * 0.40)) if jogos >= 4 else 1.0
                upside_val = xp + (
                    g_pts * 1.5 + a_pts * 1.2 + fin_pts * 0.8 + ds_pts * 0.4
                ) * matchup_mult * artilheiro_mult
            elif posicao in ["Lateral", "Zagueiro"]:
                sg_ceiling = 5.0 if sg_prob >= 0.40 else 2.5
                upside_val = (
                    base_est
                    + sg_ceiling
                    + (ds_pts * 0.8 + fin_pts * 0.4 + g_pts * 0.4 + a_pts * 0.4) * (1.2 if is_home else 1.0)
                )
            elif posicao == "Goleiro":
                sg_ceiling = 5.0 if sg_prob >= 0.40 else 2.5
                upside_val = base_est + sg_ceiling + (de_pts * 1.4) * opp_concession["shots_rate"]
            else:
                upside_val = xp
            upside = round(max(xp, upside_val), 2)

            opp_obj = clubes.get(opp_id, {})
            opp_abrev = opp_obj.get("abreviacao", "ADV")
            home_team = clube_abrev if is_home else opp_abrev
            away_team = opp_abrev if is_home else clube_abrev
            loc_flag = "(C)" if is_home else "(F)"
            confronto_str = f"{home_team} x {away_team} {loc_flag}"

            is_derby = matchup.get("is_derby", False) if matchup else False
            derby_name = matchup.get("derby_name", "") if matchup else ""

            tag, tag_color, status_cons, justificativa = self._generate_tag_and_justification(
                posicao=posicao,
                preco=preco,
                media_bruta=media_bruta,
                xp=xp,
                upside=upside,
                sg_prob_pct=round(sg_prob * 100, 1),
                is_home=is_home,
                opp_abrev=opp_abrev,
                opp_pos=opp_pos,
                scout=scout,
                jogos=jogos,
                is_derby=is_derby,
                derby_name=derby_name,
                goals_per_game=goals_per_game,
            )

            player_data = {
                "ID": a_id,
                "Nome": a.get("apelido", "Sem Nome"),
                "Posicao": posicao,
                "Clube": clube_abrev,
                "Clube_Nome": clube_nome,
                "Clube_ID": clube_id,
                "Preco": preco,
                "Media": media_bruta,
                "Min_Val": min_valorizar,
                "Val_Margin": val_margin,
                "Pontos_Ultima": round(ult_pts, 2),
                "Variacao_Ultima": round(var_ant, 2),
                "Media_Ajustada": xp,
                "Upside": upside,
                "SG_Prob": round(sg_prob * 100, 1),
                "Jogos": jogos,
                "Goals_Per_Game": round(goals_per_game, 2),
                "Is_Derby": is_derby,
                "Derby_Name": derby_name,
                "Is_Valid_Match": True,
                "Foto": foto_url,
                "Escudo": escudo_url,
                "Confronto": confronto_str,
                "Is_Home": is_home,
                "Opp_Abrev": opp_abrev,
                "Status_ID": status_id,
                "Status_Nome": status_nome,
                "Tag": tag,
                "Tag_Color": tag_color,
                "Status_Consultoria": status_cons,
                "Justificativa": justificativa,
            }

            processed.append(player_data)

            if posicao != "Técnico":
                club_line_players.setdefault(clube_id, []).append(xp)

        # Atualizar xP dos Técnicos (com bônus de vitória oficial +1.0 pt)
        for p in processed:
            if p["Posicao"] == "Técnico" and p.get("Is_Valid_Match", True):
                c_id = p["Clube_ID"]
                matchup = partidas_info.get(c_id)
                win_bonus = float(matchup.get("win_prob", 0.35)) * 1.0 if matchup else 0.35
                if c_id in club_line_players and len(club_line_players[c_id]) > 0:
                    top_players = sorted(club_line_players[c_id], reverse=True)[:11]
                    p["Media_Ajustada"] = round(float(np.mean(top_players)) + win_bonus, 2)
                    p["Upside"] = round(p["Media_Ajustada"] + 0.8 * (1.0 - (matchup.get("win_prob", 0.35) if matchup else 0.35)), 2)
                    p["Val_Margin"] = round(p["Media_Ajustada"] - p["Min_Val"], 2)
                    t_xp = p["Media_Ajustada"]
                    if t_xp >= 6.5:
                        p["Tag"] = "Excelente"
                        p["Tag_Color"] = "#10b981"
                        p["Status_Consultoria"] = "MANTER"
                        p["Justificativa"] = (
                            f"Equipe mandante favorita com alta média projetada de titulares ({t_xp:.2f} xP)."
                            if p["Is_Home"]
                            else f"Equipe consistente com ótimo potencial na rodada ({t_xp:.2f} xP)."
                        )
                    elif t_xp >= 5.0:
                        p["Tag"] = "Boa Opção"
                        p["Tag_Color"] = "#f59e0b"
                        p["Status_Consultoria"] = "MANTER"
                        p["Justificativa"] = (
                            f"Confronto equilibrado ({p['Confronto']}), pontuação esperada moderada ({t_xp:.2f} xP)."
                        )
                    else:
                        p["Tag"] = "Evitar"
                        p["Tag_Color"] = "#ef4444"
                        p["Status_Consultoria"] = "TROCAR"
                        p["Justificativa"] = (
                            f"Confronto desfavorável; elenco titular com baixa projeção ({t_xp:.2f} xP)."
                        )

        df = pd.DataFrame(processed)

        if not df.empty and df["Jogos"].max() > self.defaults["min_games_threshold"]:
            if target_athlete_ids:
                df = df[(df["Jogos"] >= self.defaults["min_games"]) | (df["ID"].isin(target_ids_set))].copy()
            else:
                df = df[df["Jogos"] >= self.defaults["min_games"]].copy()

        return df

    def _calculate_club_concessions(self, atletas):
        """Calcula o índice relativo de cedência de scouts por partida de cada clube."""
        club_stats = {}

        for a in atletas:
            c_id = str(a.get("clube_id", ""))
            scout = a.get("scout") or {}
            pos_id = a.get("posicao_id")
            jogos = int(a.get("jogos_num", 0) or 0)

            if c_id not in club_stats:
                club_stats[c_id] = {"FC": 0.0, "GS": 0.0, "DE": 0.0, "athletes_count": 0, "max_jogos": 1}

            club_stats[c_id]["FC"] += float(scout.get("FC", 0) or 0)
            if pos_id == 1:  # Goleiro
                club_stats[c_id]["GS"] += float(scout.get("GS", 0) or 0)
                club_stats[c_id]["DE"] += float(scout.get("DE", 0) or 0)
            club_stats[c_id]["athletes_count"] += 1
            if jogos > club_stats[c_id]["max_jogos"]:
                club_stats[c_id]["max_jogos"] = jogos

        if not club_stats:
            return {}

        rates = {}
        for c_id, stats in club_stats.items():
            denom = max(1, stats["max_jogos"])
            rates[c_id] = {
                "fc_rate": stats["FC"] / denom,
                "gs_rate": stats["GS"] / denom,
                "de_rate": stats["DE"] / denom,
            }

        avg_fc = float(np.mean([r["fc_rate"] for r in rates.values()])) or 1.0
        avg_gs = float(np.mean([r["gs_rate"] for r in rates.values()])) or 1.0
        avg_de = float(np.mean([r["de_rate"] for r in rates.values()])) or 1.0

        concessions = {}
        for c_id, r in rates.items():
            fouls_rate = (r["fc_rate"] / avg_fc) if avg_fc > 0 else 1.0
            defensive_leak = (r["gs_rate"] / avg_gs) if avg_gs > 0 else 1.0
            shots_rate = (r["de_rate"] / avg_de) if avg_de > 0 else 1.0

            concessions[c_id] = {
                "fouls_rate": float(np.clip(fouls_rate, 0.85, 1.20)),
                "defensive_leak": float(np.clip(defensive_leak, 0.80, 1.25)),
                "shots_rate": float(np.clip(shots_rate, 0.85, 1.20)),
            }

        return concessions

    def _process_partidas(self, partidas_data):
        """Mapeia as partidas, valida se ocorrem na rodada e calcula SG e Fator Momento."""
        partidas_info = {}
        weights = self.config.get("weights", {})

        sg_base = weights.get("sg_base_prob", 0.30)
        sg_home = weights.get("sg_home_bonus", 0.15)
        sg_away = weights.get("sg_away_penalty", 0.10)
        opp_weight = weights.get("opp_strength_weight", 0.015)

        clubes_dict = partidas_data.get("clubes", {})
        derby_penalty = weights.get("derby_sg_penalty", 0.12)

        for p in partidas_data.get("partidas", []):
            casa_id = str(p.get("clube_casa_id"))
            visi_id = str(p.get("clube_visitante_id"))
            casa_pos = p.get("clube_casa_posicao", 10)
            visi_pos = p.get("clube_visitante_posicao", 10)
            is_valid = bool(p.get("valida", True))

            casa_abrev = clubes_dict.get(casa_id, {}).get("abreviacao", "")
            visi_abrev = clubes_dict.get(visi_id, {}).get("abreviacao", "")

            derby_name = None
            pair = {casa_abrev, visi_abrev}
            for d_set, d_name in self.derby_pairs:
                if d_set == pair:
                    derby_name = d_name
                    break
            is_derby = derby_name is not None

            if not is_valid:
                partidas_info[casa_id] = {
                    "is_home": True,
                    "opp_id": visi_id,
                    "opp_pos": visi_pos,
                    "sg_prob": 0.0,
                    "momentum": 1.0,
                    "win_prob": 0.0,
                    "is_derby": is_derby,
                    "derby_name": derby_name,
                    "is_valid": False,
                }
                partidas_info[visi_id] = {
                    "is_home": False,
                    "opp_id": casa_id,
                    "opp_pos": casa_pos,
                    "sg_prob": 0.0,
                    "momentum": 1.0,
                    "win_prob": 0.0,
                    "is_derby": is_derby,
                    "derby_name": derby_name,
                    "is_valid": False,
                }
                continue

            form_casa = self._calculate_form_score(p.get("aproveitamento_mandante", []))
            form_visi = self._calculate_form_score(p.get("aproveitamento_visitante", []))

            momentum_casa = 1.0 + (form_casa - 0.45) * 0.20
            momentum_visi = 1.0 + (form_visi - 0.45) * 0.20

            form_diff = (form_casa - form_visi) * 0.15

            sg_prob_casa = sg_base + sg_home + (visi_pos - casa_pos) * opp_weight + form_diff
            if visi_pos >= 16 and casa_pos <= 10:
                sg_prob_casa += 0.08
            if is_derby:
                sg_prob_casa -= derby_penalty
            sg_prob_casa = max(0.05, min(0.85, sg_prob_casa))

            sg_prob_visi = sg_base - sg_away + (casa_pos - visi_pos) * opp_weight - form_diff
            if is_derby:
                sg_prob_visi -= derby_penalty
            sg_prob_visi = max(0.05, min(0.80, sg_prob_visi))

            win_prob_casa = float(np.clip(0.45 + (visi_pos - casa_pos) * 0.018 + (form_casa - form_visi) * 0.20, 0.10, 0.85))
            win_prob_visi = float(np.clip(0.28 + (casa_pos - visi_pos) * 0.018 - (form_casa - form_visi) * 0.20, 0.08, 0.75))

            partidas_info[casa_id] = {
                "is_home": True,
                "opp_id": visi_id,
                "opp_pos": visi_pos,
                "sg_prob": sg_prob_casa,
                "momentum": round(float(np.clip(momentum_casa, 0.85, 1.15)), 3),
                "win_prob": round(win_prob_casa, 3),
                "is_derby": is_derby,
                "derby_name": derby_name,
                "is_valid": True,
            }
            partidas_info[visi_id] = {
                "is_home": False,
                "opp_id": casa_id,
                "opp_pos": casa_pos,
                "sg_prob": sg_prob_visi,
                "momentum": round(float(np.clip(momentum_visi, 0.85, 1.15)), 3),
                "win_prob": round(win_prob_visi, 3),
                "is_derby": is_derby,
                "derby_name": derby_name,
                "is_valid": True,
            }

        return partidas_info

    def _calculate_form_score(self, history):
        """Calcula a pontuação de forma recente com pesos maiores nos jogos mais recentes."""
        if not history:
            return 0.45

        point_map = {"v": 3.0, "e": 1.0, "d": 0.0}
        weights = [0.8, 0.9, 1.0, 1.1, 1.2]

        hist_len = len(history)
        w_slice = weights[-hist_len:]

        total_pts = sum(point_map.get(str(h).lower(), 0.0) * w for h, w in zip(history, w_slice))
        max_pts = sum(3.0 * w for w in w_slice)

        return total_pts / max_pts if max_pts > 0 else 0.45

    def _generate_tag_and_justification(
        self,
        posicao,
        preco,
        media_bruta,
        xp,
        upside,
        sg_prob_pct,
        is_home,
        opp_abrev,
        opp_pos,
        scout,
        jogos,
        is_derby=False,
        derby_name="",
        goals_per_game=0.0,
    ):
        """Gera tag inteligente e justificativa objetiva em texto claro para cada atleta."""
        loc_str = "Mandante" if is_home else "Visitante"
        num_j = max(1, jogos)

        if posicao in ["Goleiro", "Lateral", "Zagueiro"]:
            if (sg_prob_pct >= 55.0 and xp >= 6.0) or (xp >= 7.5):
                tag = "Excelente"
                tag_color = "#10b981"
                status_cons = "MANTER"
                just = f"{loc_str} com alta chance de SG ({sg_prob_pct:.0f}%) contra o {opp_abrev}."
                if scout.get("DS", 0) / num_j >= 2.0:
                    just += " Excelente volume de desarmes."
            elif xp >= 5.0 or (sg_prob_pct >= 45.0 and preco <= 8.5):
                tag = "Boa Opção"
                tag_color = "#f59e0b"
                status_cons = "MANTER"
                just = f"{loc_str} contra {opp_abrev} ({opp_pos}º); chance moderada de SG ({sg_prob_pct:.0f}%)."
            elif upside >= 8.5 and preco <= 7.0:
                tag = "Aposta"
                tag_color = "#8b5cf6"
                status_cons = "ATENCAO"
                just = (
                    f"Preço atrativo (C$ {preco:.2f}) e bom teto de pontos ({upside:.2f} pts), "
                    f"com risco de SG ({sg_prob_pct:.0f}%)."
                )
            else:
                tag = "Evitar"
                tag_color = "#ef4444"
                status_cons = "TROCAR"
                just = (
                    f"{loc_str} com baixa probabilidade de SG ({sg_prob_pct:.0f}%); "
                    "custo-benefício desfavorável para a rodada."
                )

            if is_derby:
                just += f" ⚠️ Clássico ({derby_name or 'Dérbi'}) com risco elevado de perda de SG."

        elif posicao in ["Meia", "Atacante"]:
            if xp >= 7.5 or (xp >= 6.5 and is_home and opp_pos >= 12):
                tag = "Excelente"
                tag_color = "#10b981"
                status_cons = "MANTER"
                if is_home:
                    just = f"Mandante contra a defesa vulnerável do {opp_abrev} ({opp_pos}º) com alto potencial ofensivo ({xp:.2f} xP)."
                else:
                    just = f"Grande fase individual com média projetada alta ({xp:.2f} xP) e teto de {upside:.2f} pts."
            elif xp >= 5.5 or (upside >= 9.5 and is_home):
                tag = "Boa Opção"
                tag_color = "#f59e0b"
                status_cons = "MANTER"
                just = f"Confronto favorável ({'em casa' if is_home else 'fora'}) contra {opp_abrev}; boa regularidade ofensiva."
            elif upside >= 9.0 and preco <= 8.5:
                tag = "Aposta"
                tag_color = "#8b5cf6"
                status_cons = "ATENCAO"
                just = f"Jogador agudo com teto elevado ({upside:.2f} pts) e bom preço, mas oscila na pontuação básica."
            else:
                tag = "Evitar"
                tag_color = "#ef4444"
                status_cons = "TROCAR"
                if not is_home:
                    just = f"Visitante contra o {opp_abrev}; projeção baixa ({xp:.2f} xP) para o custo de C$ {preco:.2f}."
                else:
                    just = "Baixo volume de scouts decisivos recentes; retorno projetado insuficiente para o preço."

            if goals_per_game >= 0.40 and jogos >= 4:
                just += f" ⭐ Artilheiro prolífico ({goals_per_game:.2f} gols/jogo)."

        else:
            tag = "Boa Opção"
            tag_color = "#f59e0b"
            status_cons = "MANTER"
            just = f"Comanda equipe {loc_str.lower()} em duelo contra {opp_abrev}."
            if is_derby:
                just += f" (Clássico: {derby_name or 'Dérbi'})."

        return tag, tag_color, status_cons, just
