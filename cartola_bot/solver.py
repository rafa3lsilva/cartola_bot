import pandas as pd
import pulp


class TeamOptimizer:
    """Classe responsável por resolver o problema de otimização linear da escalação com PuLP."""

    def __init__(self, config):
        self.config = config
        self.formations = config.get("formations", {})
        self.weights = config.get("scoring", {}).get("weights", {})
        self.upside_lambda_atk = self.weights.get("upside_lambda_atk", 0.25)
        self.upside_lambda_def = self.weights.get("upside_lambda_def", 0.12)
        self.captain_upside_weight = self.weights.get("captain_upside_weight", 0.50)
        self.top_scorer_weight = self.weights.get("top_scorer_weight", 0.35)
        self.max_defenders_per_club = config.get("defaults", {}).get("max_defenders_per_club", 2)
        self.avoid_conflict_default = config.get("defaults", {}).get("avoid_attack_vs_defense_conflict", True)
        self.avoid_attack_vs_defense_conflict = self.avoid_conflict_default

    @staticmethod
    def _extract_opp_by_club(df: pd.DataFrame) -> dict[str, str]:
        opp_by_club: dict[str, str] = {}
        for _, row in df.iterrows():
            c = row.get("Clube")
            if c and c not in opp_by_club:
                opp = row.get("Opp_Abrev")
                if not opp or pd.isna(opp):
                    conf = str(row.get("Confronto", ""))
                    parts = conf.split()
                    if len(parts) >= 3 and parts[1].lower() in ["x", "@"]:
                        opp = parts[2]
                    elif len(parts) >= 2:
                        opp = parts[1]
                if opp and not pd.isna(opp) and opp not in ("ADV", "ADI", "SEM"):
                    opp_by_club[str(c)] = str(opp).strip()
        return opp_by_club

    def optimize(
        self,
        df,
        budget,
        formation_name,
        max_players_per_club=None,
        avoid_attack_vs_defense_conflict=None,
        strategy_mode="mitada",
        **kwargs,
    ):
        """Usa Programação Linear Inteira Mista (MILP) para encontrar o time ideal conforme a estratégia."""
        reqs = self.formations.get(formation_name)
        if not reqs:
            raise ValueError(f"Formação '{formation_name}' não suportada.")

        if avoid_attack_vs_defense_conflict is None:
            avoid_attack_vs_defense_conflict = getattr(
                self, "avoid_attack_vs_defense_conflict", self.avoid_conflict_default
            )

        pool_df = df.copy()
        if "Is_Valid_Match" in pool_df.columns:
            pool_df = pool_df[pool_df["Is_Valid_Match"] == True].copy()  # noqa: E712

        if pool_df.empty:
            return None

        strategy = str(strategy_mode or "mitada").lower().strip()
        if strategy not in ("mitada", "equilibrado", "valorizacao"):
            strategy = "mitada"

        ids = pool_df["ID"].tolist()
        precos = dict(zip(ids, pool_df["Preco"]))
        medias = dict(zip(ids, pool_df["Media_Ajustada"]))
        posicoes = dict(zip(ids, pool_df["Posicao"]))
        clubes = dict(zip(ids, pool_df["Clube"]))
        upsides = dict(zip(ids, pool_df["Upside"])) if "Upside" in pool_df.columns else medias
        goals_pg = dict(zip(ids, pool_df["Goals_Per_Game"])) if "Goals_Per_Game" in pool_df.columns else {}
        val_margins = (
            dict(zip(ids, pool_df["Val_Margin"]))
            if "Val_Margin" in pool_df.columns
            else {i: medias[i] - precos[i] * 0.37 for i in ids}
        )

        opp_by_club = self._extract_opp_by_club(pool_df)

        # Calcular scores efetivos conforme estratégia selecionada
        effective_scores = {}
        cap_scores = {}
        for i in ids:
            pos = posicoes[i]
            m = float(medias[i])
            u = float(upsides.get(i, m))
            diff = max(0.0, u - m)

            if strategy == "equilibrado":
                effective_scores[i] = m
                cap_scores[i] = 0.0 if pos == "Técnico" else 0.50 * m
            elif strategy == "valorizacao":
                val_m = float(val_margins.get(i, m - float(precos[i]) * 0.37))
                val_eff = val_m / max(2.0, float(precos[i]))
                effective_scores[i] = 0.65 * m + 0.35 * (val_m + 3.0 * val_eff)
                cap_scores[i] = 0.0 if pos == "Técnico" else 0.50 * m
            else:  # "mitada"
                if pos in ["Meia", "Atacante"]:
                    effective_scores[i] = m + self.upside_lambda_atk * diff
                    gpg = float(goals_pg.get(i, 0.0) or 0.0)
                    artilheiro_factor = 1.0 + min(0.35, gpg * self.top_scorer_weight)
                    cap_scores[i] = 0.50 * (m + self.captain_upside_weight * diff) * artilheiro_factor
                elif pos in ["Lateral", "Zagueiro"]:
                    effective_scores[i] = m + self.upside_lambda_def * diff
                    cap_scores[i] = 0.50 * (m + 0.15 * diff)
                elif pos == "Goleiro":
                    effective_scores[i] = m + 0.08 * diff
                    cap_scores[i] = 0.50 * m
                else:  # Técnico
                    effective_scores[i] = m
                    cap_scores[i] = 0.0

        # 1. Variáveis de Decisão
        player_vars = {i: pulp.LpVariable(f"Atleta_{i}", cat="Binary") for i in ids}
        captain_vars = {i: pulp.LpVariable(f"Capitao_{i}", cat="Binary") for i in ids}

        prob = pulp.LpProblem(f"Otimizador_Cartola_{formation_name}", pulp.LpMaximize)

        # 2. Função Objetivo
        prob += pulp.lpSum(
            [effective_scores[i] * player_vars[i] + cap_scores[i] * captain_vars[i] for i in ids]
        ), "Objetivo_Estrategico"

        # 3. Restrição de Orçamento
        prob += pulp.lpSum([precos[i] * player_vars[i] for i in ids]) <= budget, "Custo_Total"

        # 4. Restrições de Posição
        for pos, limit in reqs.items():
            prob += pulp.lpSum([player_vars[i] for i in ids if posicoes[i] == pos]) == limit, f"Posicao_{pos}"

        # 5. Restrições do Capitão
        prob += pulp.lpSum([captain_vars[i] for i in ids]) == 1, "Exatamente_Um_Capitao"

        for i in ids:
            prob += captain_vars[i] <= player_vars[i], f"Capitao_Titular_{i}"
            if posicoes[i] == "Técnico":
                prob += captain_vars[i] == 0, f"Tecnico_Nao_Capitao_{i}"

        # 6. Limite de atletas por clube
        if max_players_per_club and max_players_per_club > 0:
            unique_clubs = set(clubes.values())
            for club in unique_clubs:
                prob += (
                    pulp.lpSum([player_vars[i] for i in ids if clubes[i] == club]) <= max_players_per_club,
                    f"Max_Clube_{club}",
                )

        # 6.1 Limite de defensores por clube
        def_positions = {"Goleiro", "Lateral", "Zagueiro"}
        if self.max_defenders_per_club and self.max_defenders_per_club > 0:
            unique_clubs = set(clubes.values())
            for club in unique_clubs:
                prob += (
                    pulp.lpSum(
                        [player_vars[i] for i in ids if clubes[i] == club and posicoes[i] in def_positions]
                    )
                    <= self.max_defenders_per_club,
                    f"Max_Defensores_Clube_{club}",
                )

        # 6.2 Anti-Conflito Ataque vs Defesa
        if avoid_attack_vs_defense_conflict and opp_by_club:
            atk_mid_positions = {"Meia", "Atacante"}
            for c_def, c_atk in opp_by_club.items():
                def_ids = [i for i in ids if clubes[i] == c_def and posicoes[i] in def_positions]
                atk_ids = [i for i in ids if clubes[i] == c_atk and posicoes[i] in atk_mid_positions]

                if def_ids and atk_ids:
                    y_def = pulp.LpVariable(f"HasDef_{c_def}_vs_{c_atk}", cat="Binary")
                    max_def_count = min(
                        len(def_ids), reqs.get("Goleiro", 1) + reqs.get("Lateral", 2) + reqs.get("Zagueiro", 3)
                    )
                    max_atk_count = min(len(atk_ids), reqs.get("Meia", 3) + reqs.get("Atacante", 3))

                    prob += (
                        pulp.lpSum([player_vars[i] for i in def_ids]) <= max_def_count * y_def,
                        f"ConflictDef_{c_def}_vs_{c_atk}",
                    )
                    prob += (
                        pulp.lpSum([player_vars[i] for i in atk_ids]) <= max_atk_count * (1 - y_def),
                        f"ConflictAtk_{c_atk}_vs_{c_def}",
                    )

        # 7. Resolver Modelo
        prob.solve(pulp.PULP_CBC_CMD(msg=0))

        if pulp.LpStatus[prob.status] != "Optimal":
            return None

        selected_ids = [i for i in ids if player_vars[i].varValue is not None and player_vars[i].varValue > 0.5]
        captain_ids = [i for i in ids if captain_vars[i].varValue is not None and captain_vars[i].varValue > 0.5]
        captain_id = captain_ids[0] if captain_ids else None

        result_df = pool_df[pool_df["ID"].isin(selected_ids)].copy()
        result_df["Is_Capitao"] = result_df["ID"] == captain_id

        return result_df

    def optimize_best_formation(
        self,
        df,
        budget,
        max_players_per_club=None,
        avoid_attack_vs_defense_conflict=None,
        strategy_mode="mitada",
        **kwargs,
    ):
        """Avalia todas as formações cadastradas e retorna a melhor escalação global conforme estratégia."""
        best_formation = None
        best_df = None
        best_score = -1.0
        best_metric = -1e9
        all_results = {}

        strategy = str(strategy_mode or "mitada").lower().strip()
        formation_order = ["4-3-3"] + [f for f in self.formations.keys() if f != "4-3-3"]
        for formation_name in formation_order:
            res_df = self.optimize(
                df,
                budget,
                formation_name,
                max_players_per_club=max_players_per_club,
                avoid_attack_vs_defense_conflict=avoid_attack_vs_defense_conflict,
                strategy_mode=strategy,
                **kwargs,
            )
            if res_df is not None:
                cap_bonus = res_df[res_df["Is_Capitao"]]["Media_Ajustada"].sum() * 0.5
                total_score = float(res_df["Media_Ajustada"].sum() + cap_bonus)

                if strategy == "valorizacao" and "Val_Margin" in res_df.columns:
                    selection_metric = total_score + float(res_df["Val_Margin"].sum()) * 0.5
                else:
                    selection_metric = total_score

                all_results[formation_name] = {
                    "df": res_df,
                    "score": round(total_score, 2),
                    "cost": round(float(res_df["Preco"].sum()), 2),
                    "metric": round(selection_metric, 2),
                }

                if best_df is None:
                    best_score = total_score
                    best_metric = selection_metric
                    best_df = res_df
                    best_formation = formation_name
                elif formation_name != "4-3-3" and selection_metric > (best_metric + 0.50):
                    best_score = total_score
                    best_metric = selection_metric
                    best_df = res_df
                    best_formation = formation_name

        return best_formation, best_df, best_score, all_results

    @staticmethod
    def compute_luxury_gain(
        pos: str,
        res_xp: float,
        res_upside: float,
        sg_prob_pct: float | None = None,
        worst_target_xp: float = 0.0,
        n_non_cap_starters: int = 1,
    ) -> float:
        """
        Estima o ganho estratégico do Reserva de Luxo ponderando:
        - Ausência de risco binário de SG (Atacante/Meia > Lateral/Zagueiro);
        - Exclusão de Goleiro (vaga única, alta penalidade por gol sofrido/perda de SG);
        - Quantidade de titulares elegíveis na linha (mais titulares = maior chance de troca útil).
        """
        if pos == "Goleiro" or n_non_cap_starters <= 0:
            return 0.0

        raw_gain = max(0.0, (float(res_upside) - float(worst_target_xp)) * 0.35 + max(0.0, float(res_xp) - float(worst_target_xp)) * 0.25)

        if n_non_cap_starters >= 3:
            n_factor = 1.20
        elif n_non_cap_starters == 2:
            n_factor = 1.00
        else:
            n_factor = 0.65

        sg_factor = max(0.35, float(sg_prob_pct if sg_prob_pct is not None else 30.0) / 55.0)
        pos_weights = {
            "Atacante": 1.00,
            "Meia": 0.95,
            "Lateral": 0.45 * sg_factor,
            "Zagueiro": 0.25 * sg_factor,
        }
        pos_weight = pos_weights.get(pos, 0.50)

        return round(raw_gain * n_factor * pos_weight, 2)

    def get_reservas(self, df, selected_df, captain_id=None):
        """
        Retorna os reservas elegíveis por posição (exceto Técnico) calculando o ganho
        real do Reserva de Luxo sobre o pior titular não-capitão da posição.
        """
        reservas = {}
        selected_ids = selected_df["ID"].tolist()

        cap_id = captain_id
        if cap_id is None and "Is_Capitao" in selected_df.columns and selected_df["Is_Capitao"].any():
            cap_id = selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"]

        for pos in ["Goleiro", "Lateral", "Zagueiro", "Meia", "Atacante"]:
            titulares = selected_df[selected_df["Posicao"] == pos]
            if titulares.empty:
                continue

            cheapest_starter_price = float(titulares["Preco"].min())
            non_cap_titulares = titulares[titulares["ID"] != cap_id] if cap_id is not None else titulares
            n_non_cap = len(non_cap_titulares)
            if not non_cap_titulares.empty:
                worst_target_xp = float(non_cap_titulares["Media_Ajustada"].min())
            else:
                worst_target_xp = float(titulares["Media_Ajustada"].iloc[0]) * 1.5

            mask = (
                (df["Posicao"] == pos)
                & (~df["ID"].isin(selected_ids))
                & (df["Preco"] <= cheapest_starter_price)
            )
            if "Status_ID" in df.columns:
                mask = mask & (df["Status_ID"] == 7)
            if "Is_Valid_Match" in df.columns:
                mask = mask & (df["Is_Valid_Match"] == True)  # noqa: E712

            candidates = df[mask].copy()

            if not candidates.empty:
                if "Upside" in candidates.columns:
                    candidates = candidates.sort_values(by=["Upside", "Media_Ajustada"], ascending=[False, False])
                else:
                    candidates = candidates.sort_values(by="Media_Ajustada", ascending=False)

                best_res = candidates.iloc[0].to_dict()
                res_xp = float(best_res.get("Media_Ajustada", 0.0) or 0.0)
                res_upside = float(best_res.get("Upside", res_xp) or res_xp)
                sg_prob_pct = best_res.get("SG_Prob")

                luxury_gain = self.compute_luxury_gain(
                    pos=pos,
                    res_xp=res_xp,
                    res_upside=res_upside,
                    sg_prob_pct=sg_prob_pct,
                    worst_target_xp=worst_target_xp,
                    n_non_cap_starters=n_non_cap,
                )
                best_res["Expected_Gain"] = luxury_gain
                best_res["Luxury_Gain"] = luxury_gain
                best_res["Worst_Starter_XP"] = round(worst_target_xp, 2)

                reservas[pos] = pd.Series(best_res)

        return reservas

    def select_best_super_sub(self, reservas: dict, selected_df: pd.DataFrame | None = None, captain_id=None) -> str | None:
        """Seleciona matematicamente a posição de Reserva de Luxo evitando Goleiro e priorizando posições ofensivas."""
        if not reservas:
            return None

        cap_id = captain_id
        if cap_id is None and selected_df is not None and "Is_Capitao" in selected_df.columns and selected_df["Is_Capitao"].any():
            cap_id = selected_df[selected_df["Is_Capitao"]].iloc[0]["ID"]

        # Nunca escolher Goleiro automaticamente se houver qualquer jogador de linha no banco
        outfield_keys = [p for p in reservas.keys() if p != "Goleiro"]
        candidate_positions = outfield_keys if outfield_keys else list(reservas.keys())
        pos_priority = {"Atacante": 5, "Meia": 4, "Lateral": 3, "Zagueiro": 2, "Goleiro": 1}

        best_pos = None
        best_tuple = (-1.0, -1, -1.0, -1.0)
        for pos in candidate_positions:
            r = reservas[pos]
            if not hasattr(r, "get"):
                continue

            res_xp = float(r.get("Media_Ajustada", 0.0) or 0.0)
            res_up = float(r.get("Upside", res_xp) or res_xp)
            sg_prob_pct = r.get("SG_Prob")
            gain = float(r.get("Luxury_Gain", r.get("Expected_Gain", 0.0)) or 0.0)

            if selected_df is not None and not selected_df.empty:
                tit = selected_df[selected_df["Posicao"] == pos]
                non_cap = tit[tit["ID"] != cap_id] if cap_id is not None else tit
                if not non_cap.empty:
                    worst_xp = float(non_cap["Media_Ajustada"].min())
                    gain = self.compute_luxury_gain(
                        pos=pos,
                        res_xp=res_xp,
                        res_upside=res_up,
                        sg_prob_pct=sg_prob_pct,
                        worst_target_xp=worst_xp,
                        n_non_cap_starters=len(non_cap),
                    )
                elif not tit.empty:
                    gain = 0.0

            score_tuple = (gain, pos_priority.get(pos, 0), res_up, res_xp)
            if score_tuple > best_tuple:
                best_tuple = score_tuple
                best_pos = pos

        return best_pos

    def analyze_user_lineup(self, df, selected_df, captain_id=None, budget=146.07, max_players_per_club=5):
        """Analisa a escalação escolhida pelo usuário de forma stateful (sem repetir sugestões nem estourar saldo)."""
        if selected_df.empty:
            return None

        selected_ids = selected_df["ID"].tolist()
        total_cost = float(selected_df["Preco"].sum())
        budget_left = round(float(budget) - total_cost, 2)

        # Identificar capitão válido (nunca Técnico)
        non_coach = selected_df[selected_df["Posicao"] != "Técnico"]
        valid_cap_ids = non_coach["ID"].tolist() if not non_coach.empty else selected_ids
        if captain_id is None or captain_id not in valid_cap_ids:
            target_pool = non_coach if not non_coach.empty else selected_df
            cap_idx = target_pool["Media_Ajustada"].idxmax()
            captain_id = target_pool.loc[cap_idx, "ID"]

        cap_row = selected_df[selected_df["ID"] == captain_id].iloc[0]
        cap_extra = float(cap_row["Media_Ajustada"] * 0.5)
        total_xp = round(float(selected_df["Media_Ajustada"].sum() + cap_extra), 2)

        def_positions = {"Goleiro", "Lateral", "Zagueiro"}
        atk_positions = {"Meia", "Atacante"}
        def_clubs_escalados = set(selected_df[selected_df["Posicao"].isin(def_positions)]["Clube"].unique())
        atk_clubs_escalados = set(selected_df[selected_df["Posicao"].isin(atk_positions)]["Clube"].unique())
        opp_by_club = self._extract_opp_by_club(df)

        # Controle stateful de orçamento, sugestões únicas e limite por clube
        remaining_budget = max(0.0, budget_left)
        used_ids = set(selected_ids)
        club_counts: dict[str, int] = selected_df["Clube"].value_counts().to_dict()

        # Ordenar prioridade de análise (piores xP primeiro para priorizar uso do caixa nas maiores carências)
        priority_order = sorted(
            list(selected_df.iterrows()),
            key=lambda item: (
                0 if item[1].get("Status_Consultoria") == "TROCAR" else 1,
                float(item[1]["Media_Ajustada"]),
            ),
        )
        suggestions_by_id: dict = {}

        for _, p in priority_order:
            p_id = p["ID"]
            pos = p["Posicao"]
            preco = float(p["Preco"])
            xp = float(p["Media_Ajustada"])
            clube = str(p["Clube"])
            max_afford_price = preco + remaining_budget

            cand_mask = (
                (df["Posicao"] == pos)
                & (~df["ID"].isin(used_ids))
                & (df["Preco"] <= max_afford_price)
                & (df["Media_Ajustada"] > xp + 0.6)
            )
            if "Is_Valid_Match" in df.columns:
                cand_mask = cand_mask & (df["Is_Valid_Match"] == True)  # noqa: E712

            candidates = df[cand_mask].sort_values(by="Media_Ajustada", ascending=False)

            chosen_cand = None
            for _, cand in candidates.iterrows():
                cand_club = str(cand["Clube"])
                # Respeitar limite por clube após troca
                projected_club_cnt = club_counts.get(cand_club, 0) + (0 if cand_club == clube else 1)
                if max_players_per_club and projected_club_cnt > max_players_per_club:
                    continue
                # Evitar introduzir conflito de SG na recomendação
                cand_opp = opp_by_club.get(cand_club)
                if pos in atk_positions and cand_opp and cand_opp in def_clubs_escalados:
                    continue
                if pos in def_positions and cand_opp and cand_opp in atk_clubs_escalados:
                    continue
                chosen_cand = cand
                break

            if chosen_cand is not None:
                cand_id = chosen_cand["ID"]
                cand_xp = float(chosen_cand["Media_Ajustada"])
                cand_preco = float(chosen_cand["Preco"])
                cand_club = str(chosen_cand["Clube"])
                delta_xp = round(cand_xp - xp, 2)
                delta_preco = round(preco - cand_preco, 2)

                suggestions_by_id[p_id] = {
                    "ID": cand_id,
                    "Nome": chosen_cand["Nome"],
                    "Clube": cand_club,
                    "Posicao": pos,
                    "Preco": cand_preco,
                    "xP": cand_xp,
                    "Delta_xP": delta_xp,
                    "Delta_Preco": delta_preco,
                    "Tag": chosen_cand.get("Tag", "Excelente"),
                    "Justificativa": chosen_cand.get("Justificativa", ""),
                }
                used_ids.add(cand_id)
                remaining_budget = round(max(0.0, remaining_budget + (preco - cand_preco)), 2)
                club_counts[clube] = max(0, club_counts.get(clube, 1) - 1)
                club_counts[cand_club] = club_counts.get(cand_club, 0) + 1

        starters_analysis = []
        manter_count = 0
        atencao_count = 0
        trocar_count = 0
        total_gain_potential = 0.0
        conflict_warnings = []

        for _, p in selected_df.iterrows():
            p_id = p["ID"]
            pos = p["Posicao"]
            preco = float(p["Preco"])
            xp = float(p["Media_Ajustada"])
            clube = p["Clube"]
            is_cap = p_id == captain_id
            xp_final = xp * 1.5 if is_cap else xp

            tag = p.get("Tag", "Boa Opção")
            tag_color = p.get("Tag_Color", "#f59e0b")
            status_cons = p.get("Status_Consultoria", "MANTER")
            just = p.get("Justificativa", "Atleta escalado pelo usuário.")

            has_sg_conflict = False
            opp_club = opp_by_club.get(clube)
            if pos in atk_positions and opp_club and opp_club in def_clubs_escalados:
                has_sg_conflict = True
                def_rivals = selected_df[
                    (selected_df["Clube"] == opp_club) & (selected_df["Posicao"].isin(def_positions))
                ]["Nome"].tolist()
                def_str = ", ".join(def_rivals)
                conflict_msg = f"⚔️ Conflito de SG: Enfrenta a sua defesa ({opp_club}: {def_str})."
                just = f"{conflict_msg} {just}"
                conflict_warnings.append(f"{p['Nome']} ({clube}) vs {def_str} ({opp_club})")
                if status_cons == "MANTER":
                    status_cons = "ATENCAO"
                    tag = "Atenção (Conflito SG)"
                    tag_color = "#f59e0b"

            if status_cons == "MANTER":
                manter_count += 1
            elif status_cons == "ATENCAO":
                atencao_count += 1
            else:
                trocar_count += 1

            sugestao = suggestions_by_id.get(p_id)
            if sugestao:
                total_gain_potential += float(sugestao["Delta_xP"])

            starters_analysis.append(
                {
                    "ID": p_id,
                    "Nome": p["Nome"],
                    "Posicao": pos,
                    "Clube": p["Clube"],
                    "Preco": preco,
                    "Media_Ajustada": xp,
                    "xP_Final": round(xp_final, 2),
                    "Upside": p.get("Upside", xp),
                    "SG_Prob": p.get("SG_Prob", None),
                    "Foto": p.get("Foto", ""),
                    "Escudo": p.get("Escudo", ""),
                    "Confronto": p.get("Confronto", ""),
                    "Tag": tag,
                    "Tag_Color": tag_color,
                    "Status_Consultoria": status_cons,
                    "Justificativa": just,
                    "Is_Capitao": is_cap,
                    "Has_SG_Conflict": has_sg_conflict,
                    "Sugestao_Troca": sugestao,
                }
            )

        if conflict_warnings:
            rating = "⚔️ Escalação com Conflito de SG"
            rating_color = "#f59e0b"
            rating_desc = (
                f"Atenção: Você tem atletas ofensivos enfrentando sua própria defesa ({'; '.join(conflict_warnings)}). "
                "Gols marcados anularão o SG da sua zaga."
            )
        elif trocar_count == 0 and atencao_count <= 2 and total_xp >= 92.0:
            rating = "🔥 Escalação de Elite (Muito Forte)"
            rating_color = "#10b981"
            rating_desc = "Seu time está muito bem balanceado, sem canibalização de SG e explorando os melhores mandantes com alto teto."
        elif trocar_count <= 2:
            rating = "⚖️ Escalação Competitiva"
            rating_color = "#f59e0b"
            rating_desc = "Time competitivo com bom teto de pontos. Existem 1 ou 2 ajustes pontuais que podem elevar ainda mais o potencial."
        else:
            rating = "⚠️ Escalação Arriscada"
            rating_color = "#ef4444"
            rating_desc = (
                "Você possui jogadores com confrontos difíceis, jogos inválidos ou preço elevado pelo retorno esperado. "
                "Recomendamos avaliar as trocas sugeridas."
            )

        return {
            "total_cost": total_cost,
            "budget_left": budget_left,
            "total_xp": total_xp,
            "captain_name": cap_row["Nome"],
            "captain_id": captain_id,
            "starters": starters_analysis,
            "manter_count": manter_count,
            "atencao_count": atencao_count,
            "trocar_count": trocar_count,
            "conflict_warnings": conflict_warnings,
            "rating": rating,
            "rating_color": rating_color,
            "rating_desc": rating_desc,
            "total_gain_potential": round(total_gain_potential, 2),
        }
