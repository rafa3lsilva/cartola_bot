"""Componentes visuais (cards, campinho 2D e telas) do Cartola FC Optimizer Pro."""

from datetime import datetime

import pandas as pd
import streamlit as st

from cartola_bot.auth_manager import AuthManager
from cartola_bot.gsheets_manager import save_official_team
from cartola_bot.lineup_service import order_defensive_line, sync_team_from_globo
from cartola_bot.security import esc, get_jwt_remaining_seconds, safe_url

DEFAULT_SILHOUETTE = "https://s3.glbimg.com/v1/AUTH_58d78b787ec34892b5aaa0c7a146155f/clubes_2026/silhuetas/generica.png"


def sync_team_from_globo_ui(api, token, rodada_num, mercado_data, partidas_data, scorer, formations_cfg=None):
    """Wrapper de UI para sincronização com a Globo e atualização do session_state."""
    ok, msg, meta = sync_team_from_globo(
        api,
        token,
        rodada_num,
        mercado_data,
        partidas_data,
        scorer,
        formations_cfg=formations_cfg,
    )
    if ok:
        for key in ("custom_starters_df", "custom_reserves", "custom_super_sub_pos", "select_captain_change"):
            st.session_state.pop(key, None)
        if meta.get("patrimonio") is not None and st.session_state.get("cartola_session"):
            st.session_state["cartola_session"]["patrimonio"] = meta["patrimonio"]
        if meta.get("cloud_error") == "readonly":
            st.toast("Escalação sincronizada localmente (Google Sheets em modo leitura).", icon="💾")
        elif meta.get("saved_cloud"):
            st.toast("Escalação sincronizada com a Globo e Google Sheets!", icon="☁️")
    return ok, msg


def render_market_player_card(p):
    """Renderiza card visual no mercado de atletas com sanitização anti-XSS."""
    nome = esc(p.get("Nome", "Sem Nome"))
    pos_abrev = esc(str(p.get("Posicao", ""))[:3].upper())
    clube = esc(p.get("Clube", ""))
    preco = float(p.get("Preco", 0.0) or 0.0)
    xp = float(p.get("Media_Ajustada", 0.0) or 0.0)
    confronto = esc(p.get("Confronto", ""))
    tag = esc(p.get("Tag", "Boa Opção"))
    tag_color = esc(p.get("Tag_Color", "#f59e0b"))
    raw_just = p.get("Justificativa", "")
    just = "" if pd.isna(raw_just) or str(raw_just).lower() == "nan" else esc(str(raw_just))
    sg_prob = p.get("SG_Prob", None)
    foto = safe_url(p.get("Foto", ""), fallback=DEFAULT_SILHOUETTE)
    escudo = safe_url(p.get("Escudo", ""))

    escudo_html = f'<img src="{escudo}" class="club-crest"/>' if escudo else ""
    sg_html = (
        f'<span class="stat-badge badge-sg">🛡️ {float(sg_prob):.0f}%</span>'
        if (sg_prob is not None and str(p.get("Posicao", "")) in ["Goleiro", "Lateral", "Zagueiro"])
        else ""
    )

    html = (
        f'<div class="market-player-card">'
        f'<div style="width:100%; display:flex; justify-content:space-between; align-items:center;">'
        f'<span class="market-tag" style="background:{tag_color}20; color:{tag_color}; border:1px solid {tag_color}40;">🏷️ {tag}</span>'
        f'<span class="stat-badge badge-pos" style="position:static;">{pos_abrev}</span>'
        f'</div>'
        f'<div class="card-top">'
        f'<img src="{foto}" class="player-photo" onerror="this.src=\'{DEFAULT_SILHOUETTE}\';"/>'
        f'<div class="player-name" title="{nome}">{nome}</div>'
        f'<div class="player-club">{escudo_html}<span>{clube} • {confronto}</span></div>'
        f'</div>'
        f'<div class="badges-wrap" style="margin:4px 0;">'
        f'<span class="stat-badge badge-price">C$ {preco:.2f}</span>'
        f'<span class="stat-badge badge-xp">⚡ {xp:.2f}</span>'
        f'{sg_html}'
        f'</div>'
        f'<div class="market-rationale" title="{just}">{just}</div>'
        f'</div>'
    )
    st.html(html)


def render_consult_player_card(s):
    """Renderiza card de diagnóstico individual do consultor tático com sanitização anti-XSS."""
    nome = esc(s.get("Nome", "Sem Nome"))
    pos = esc(s.get("Posicao", ""))
    clube = esc(s.get("Clube", ""))
    preco = float(s.get("Preco", 0.0) or 0.0)
    xp_final = float(s.get("xP_Final", 0.0) or 0.0)
    confronto = esc(s.get("Confronto", ""))
    is_cap = bool(s.get("Is_Capitao", False))
    status_cons = str(s.get("Status_Consultoria", "MANTER"))
    just = esc(s.get("Justificativa", ""))
    sugestao = s.get("Sugestao_Troca")
    foto = safe_url(s.get("Foto", ""), fallback=DEFAULT_SILHOUETTE)
    escudo = safe_url(s.get("Escudo", ""))

    if status_cons == "MANTER":
        badge_status_html = '<span class="consult-badge consult-badge-manter">✅ MANTER</span>'
        border_color = "#10b981"
    elif status_cons == "ATENCAO":
        badge_status_html = '<span class="consult-badge consult-badge-atencao">⚠️ ATENÇÃO / APOSTA</span>'
        border_color = "#f59e0b"
    else:
        badge_status_html = '<span class="consult-badge consult-badge-trocar">❌ RECOMENDA TROCA</span>'
        border_color = "#ef4444"

    cap_html = (
        '<span style="background:#f59e0b; color:#000; font-size:0.65rem; font-weight:800; '
        'padding:2px 6px; border-radius:4px; margin-right:4px;">👑 CAPITÃO (1.5x)</span>'
        if is_cap
        else ""
    )
    escudo_html = f'<img src="{escudo}" class="club-crest"/>' if escudo else ""

    swap_html = ""
    if sugestao:
        gain_sign = "+" if float(sugestao["Delta_xP"]) >= 0 else ""
        delta_p = float(sugestao["Delta_Preco"])
        if delta_p > 0:
            price_txt = f"(Economiza C$ {delta_p:.2f})"
        elif delta_p < 0:
            price_txt = f"(Custa +C$ {-delta_p:.2f})"
        else:
            price_txt = "(Mesmo preço)"

        sug_nome = esc(sugestao.get("Nome", ""))
        sug_clube = esc(sugestao.get("Clube", ""))
        sug_just = esc(sugestao.get("Justificativa", ""))
        swap_html = (
            f'<div class="consult-swap-box">'
            f'<div style="font-weight:800; font-size:0.75rem; color:#38bdf8; margin-bottom:2px;">🔄 Sugestão do Modelo:</div>'
            f'<div style="font-size:0.78rem; color:#f8fafc;">Substituir por <b>{sug_nome}</b> ({sug_clube} - C$ {float(sugestao["Preco"]):.2f})</div>'
            f'<div style="font-size:0.72rem; color:#34d399; font-weight:700; margin-top:2px;">{gain_sign}{float(sugestao["Delta_xP"]):.2f} pts esperados {esc(price_txt)}</div>'
            f'<div style="font-size:0.68rem; color:#94a3b8; margin-top:3px; font-style:italic;">{sug_just}</div>'
            f'</div>'
        )

    html = (
        f'<div class="consult-card" style="border-left: 4px solid {border_color};">'
        f'<div style="display:flex; justify-content:space-between; align-items:center; width:100%; margin-bottom:6px;">'
        f'<div>{cap_html}<span style="font-size:0.70rem; font-weight:800; color:#94a3b8; text-transform:uppercase;">{pos}</span></div>'
        f'{badge_status_html}'
        f'</div>'
        f'<div style="display:flex; align-items:center; width:100%; gap:10px;">'
        f'<img src="{foto}" style="width:48px; height:48px; border-radius:50%; object-fit:cover; border:2px solid #475569;" onerror="this.src=\'{DEFAULT_SILHOUETTE}\';"/>'
        f'<div style="flex:1; text-align:left;">'
        f'<div style="font-weight:800; font-size:0.95rem; color:#f8fafc;">{nome}</div>'
        f'<div style="font-size:0.75rem; color:#94a3b8;">{escudo_html}{clube} • {confronto} • C$ {preco:.2f}</div>'
        f'</div>'
        f'<div style="text-align:right;">'
        f'<div style="font-size:0.65rem; color:#94a3b8; font-weight:700;">PROJEÇÃO</div>'
        f'<div style="font-size:1.15rem; font-weight:900; color:#38bdf8;">{xp_final:.2f} pts</div>'
        f'</div>'
        f'</div>'
        f'<div class="consult-rationale">{just}</div>'
        f'{swap_html}'
        f'</div>'
    )
    st.html(html)


def render_player_card(p, is_captain=False, is_super_sub=False, sub_gain=None, role_label=None):
    """Renderiza um card visual elegante para um jogador (com sanitização anti-XSS)."""
    nome = esc(p.get("Nome", "Sem Nome"))
    raw_pos = str(p.get("Posicao", ""))
    pos_abrev = esc(raw_pos[:3].upper())
    clube = esc(p.get("Clube", ""))
    preco = float(p.get("Preco", 0.0) or 0.0)
    media = float(p.get("Media", p.get("Media_Ajustada", 0.0)) or 0.0)
    xp_val = float(p.get("Media_Ajustada", 0.0) or 0.0) * (1.5 if is_captain else 1.0)
    sg_prob = p.get("SG_Prob", None)
    foto = safe_url(p.get("Foto", ""), fallback=DEFAULT_SILHOUETTE)
    escudo = safe_url(p.get("Escudo", ""))

    card_class = "player-card"
    if is_captain:
        card_class += " player-card-captain"
    elif is_super_sub:
        card_class += " player-card-super-sub"

    captain_html = '<div class="badge-captain">👑 CAPITÃO</div>' if is_captain else ""
    super_sub_html = (
        '<div class="badge-captain" style="background:#10b981;color:#fff;font-size:0.72rem;'
        'padding:2px 6px;border-radius:6px;box-shadow:0 0 8px rgba(16,185,129,0.5);" '
        'title="Reserva de Luxo">⭐ LUXO</div>'
        if is_super_sub
        else ""
    )
    badge_html = super_sub_html if is_super_sub else captain_html

    escudo_html = f'<img src="{escudo}" class="club-crest"/>' if escudo else ""
    sg_html = (
        f'<span class="stat-badge badge-sg">🛡️ {float(sg_prob):.0f}%</span>'
        if (sg_prob is not None and not pd.isna(sg_prob) and raw_pos in ["Goleiro", "Lateral", "Zagueiro"])
        else ""
    )

    if is_super_sub:
        if sub_gain and float(sub_gain) > 0:
            gain_html = f'<div class="swap-gain-box">⭐ Luxo: +{float(sub_gain):.2f} pts</div>'
        else:
            gain_html = '<div class="swap-gain-box">⭐ Reserva de Luxo</div>'
    elif role_label:
        gain_html = f'<div class="swap-gain-box" style="color:#94a3b8;">{esc(role_label)}</div>'
    else:
        gain_html = '<div class="swap-gain-box"></div>'

    html = (
        f'<div class="{card_class}">'
        f'{badge_html}'
        f'<div class="badge-pos">{pos_abrev}</div>'
        f'<div class="card-top">'
        f'<img src="{foto}" class="player-photo" onerror="this.src=\'{DEFAULT_SILHOUETTE}\';"/>'
        f'<div class="player-name" title="{nome}">{nome}</div>'
        f'<div class="player-club">{escudo_html}<span>{clube} • Méd {media:.1f}</span></div>'
        f'</div>'
        f'<div class="card-bottom">'
        f'<div class="badges-wrap">'
        f'<span class="stat-badge badge-price">C$ {preco:.2f}</span>'
        f'<span class="stat-badge badge-xp">⚡ {xp_val:.2f}</span>'
        f'{sg_html}'
        f'</div>'
        f'{gain_html}'
        f'</div>'
        f'</div>'
    )
    st.html(html)


def render_tactical_pitch(selected_df, reservas, captain_id, super_sub_pos=None):
    """Renderiza visualização em Campinho Tático 2D Dark Pro respeitando a formação atual."""
    if selected_df is None or selected_df.empty:
        return

    def _build_node_html(p_row, is_cap=False, is_super=False):
        nome = esc(p_row.get("Nome", "Sem Nome"))
        clube = esc(p_row.get("Clube", ""))
        pos = esc(str(p_row.get("Posicao", ""))[:3].upper())
        preco = float(p_row.get("Preco", 0.0) or 0.0)
        xp_val = float(p_row.get("Media_Ajustada", 0.0) or 0.0) * (1.5 if is_cap else 1.0)
        foto = safe_url(p_row.get("Foto", ""), fallback=DEFAULT_SILHOUETTE)
        escudo = safe_url(p_row.get("Escudo", ""))
        escudo_img = f'<img src="{escudo}" style="width:14px;height:14px;vertical-align:middle;margin-right:3px;"/>' if escudo else ""

        cls = "pitch-node"
        tag = ""
        if is_cap:
            cls += " pitch-node-captain"
            tag = '<div style="font-size:0.60rem;font-weight:900;color:#fbbf24;">👑 CAPITÃO</div>'
        elif is_super:
            cls += " pitch-node-super"
            tag = '<div style="font-size:0.60rem;font-weight:900;color:#34d399;">⭐ LUXO</div>'

        return (
            f'<div class="{cls}" title="{nome} ({clube})">'
            f'{tag}'
            f'<img src="{foto}" class="pitch-avatar" onerror="this.src=\'{DEFAULT_SILHOUETTE}\';"/>'
            f'<div class="pitch-label">{nome}</div>'
            f'<div class="pitch-meta">{escudo_img}{clube} • {pos} • C$ {preco:.1f}</div>'
            f'<div class="pitch-xp-pill">⚡ {xp_val:.2f}</div>'
            f'</div>'
        )

    ata_df = selected_df[selected_df["Posicao"] == "Atacante"]
    mei_df = selected_df[selected_df["Posicao"] == "Meia"]
    def_raw = selected_df[selected_df["Posicao"].isin(["Lateral", "Zagueiro"])]
    def_df = order_defensive_line(def_raw) if not def_raw.empty else def_raw
    gol_df = selected_df[selected_df["Posicao"] == "Goleiro"]
    tec_df = selected_df[selected_df["Posicao"] == "Técnico"]

    rows_html = []
    for sector_df in (ata_df, mei_df, def_df, gol_df):
        if sector_df is not None and not sector_df.empty:
            nodes = []
            for _, p in sector_df.iterrows():
                is_cap = captain_id is not None and int(p["ID"]) == int(captain_id)
                nodes.append(_build_node_html(p, is_cap=is_cap))
            rows_html.append(f'<div class="pitch-row">{"".join(nodes)}</div>')

    coach_html = ""
    if not tec_df.empty:
        t = tec_df.iloc[0]
        t_nome = esc(t.get("Nome", ""))
        t_clube = esc(t.get("Clube", ""))
        t_xp = float(t.get("Media_Ajustada", 0.0) or 0.0)
        t_preco = float(t.get("Preco", 0.0) or 0.0)
        coach_html = (
            f'<div style="display:flex;justify-content:center;margin-top:8px;position:relative;z-index:2;">'
            f'<span style="background:rgba(15,23,42,0.9);border:1px solid #475569;border-radius:10px;'
            f'padding:6px 14px;font-size:0.78rem;color:#e2e8f0;">'
            f'👔 <b>Técnico:</b> {t_nome} ({t_clube}) • C$ {t_preco:.2f} • ⚡ {t_xp:.2f} xP'
            f'</span></div>'
        )

    bench_html = ""
    if reservas:
        bench_nodes = []
        for pos in ["Goleiro", "Lateral", "Zagueiro", "Meia", "Atacante"]:
            if pos in reservas and hasattr(reservas[pos], "get"):
                bench_nodes.append(_build_node_html(reservas[pos], is_super=(pos == super_sub_pos)))
        if bench_nodes:
            bench_html = (
                '<div class="pitch-bench-strip">'
                '<div style="font-size:0.78rem;font-weight:800;color:#94a3b8;text-transform:uppercase;'
                'margin-bottom:8px;text-align:center;">🔄 Banco de Reservas</div>'
                f'<div class="pitch-row" style="margin:0;">{"".join(bench_nodes)}</div>'
                '</div>'
            )

    st.html(
        f'<div class="pitch-wrapper">'
        f'<div class="pitch-penalty-top"></div>'
        f'<div class="pitch-midline"></div>'
        f'<div class="pitch-center-circle"></div>'
        f'<div class="pitch-penalty-bottom"></div>'
        f'{"".join(rows_html)}'
        f'{coach_html}'
        f'</div>'
        f'{bench_html}'
    )


def render_live_tactical_pitch(
    selected_df,
    reservas,
    pontuados,
    captain_id,
    super_sub_pos=None,
    live_summary=None,
):
    """Renderiza Campinho 2D Ao Vivo Dark Pro com parciais, scouts e trocas automáticas."""
    if selected_df is None or selected_df.empty:
        return

    swapped_out_ids: set[int] = set()
    swapped_in_ids: set[int] = set()
    if live_summary:
        for sw in live_summary.get("absence_swaps", []):
            swapped_out_ids.add(int(sw["out_id"]))
            swapped_in_ids.add(int(sw["in_id"]))
        lux = live_summary.get("luxury_swap")
        if lux:
            swapped_out_ids.add(int(lux["out_id"]))
            swapped_in_ids.add(int(lux["in_id"]))

    def _build_live_node_html(p_row, is_cap=False, is_super=False):
        a_id = int(p_row["ID"])
        nome = esc(p_row.get("Nome", "Sem Nome"))
        clube = esc(p_row.get("Clube", ""))
        pos = esc(str(p_row.get("Posicao", ""))[:3].upper())
        foto = safe_url(p_row.get("Foto", ""), fallback=DEFAULT_SILHOUETTE)
        escudo = safe_url(p_row.get("Escudo", ""))
        escudo_img = (
            f'<img src="{escudo}" style="width:14px;height:14px;vertical-align:middle;margin-right:3px;"/>'
            if escudo
            else ""
        )

        pinfo = pontuados.get(str(a_id)) if pontuados else None
        preco_p = float(p_row.get("Preco", 10.0) or 10.0)
        min_val = float(p_row.get("Min_Val", preco_p * 0.37) or preco_p * 0.37)
        xp_exp = float(p_row.get("Media_Ajustada", 0.0) or 0.0) * (1.5 if is_cap else 1.0)

        cls = "pitch-node"
        if a_id in swapped_out_ids:
            cls += " pitch-node-sub-out"
        elif a_id in swapped_in_ids:
            cls += " pitch-node-sub-in"
        elif is_cap:
            cls += " pitch-node-captain"
        elif is_super:
            cls += " pitch-node-super"

        tags_list = []
        if is_cap:
            tags_list.append('<span style="font-size:0.58rem;font-weight:900;color:#fbbf24;">👑 CAP 1.5x</span>')
        elif is_super:
            tags_list.append('<span style="font-size:0.58rem;font-weight:900;color:#34d399;">⭐ LUXO</span>')
        if a_id in swapped_in_ids:
            tags_list.append('<span style="font-size:0.56rem;font-weight:900;color:#38bdf8;">🔄 ENTROU</span>')
        elif a_id in swapped_out_ids:
            tags_list.append('<span style="font-size:0.56rem;font-weight:900;color:#94a3b8;">⏬ SAIU</span>')
        tag_html = f'<div>{" ".join(tags_list)}</div>' if tags_list else ""

        if pinfo is not None:
            pts_bruto = float(pinfo.get("pontuacao", 0.0) or 0.0)
            pts_calc = pts_bruto * 1.5 if is_cap else pts_bruto
            pts_color = "#34d399" if pts_calc >= 0 else "#f87171"
            val_icon = "📈" if pts_bruto >= min_val else "📉"
            score_pill = (
                f'<div class="pitch-xp-pill" style="color:{pts_color};border-color:{pts_color}55;background:{pts_color}18;">'
                f'{pts_calc:+.2f} pts {val_icon}</div>'
            )

            scouts_raw = pinfo.get("scout") or {}
            mini_chips = []
            for key, icon in (
                ("G", "⚽"),
                ("A", "🎯"),
                ("DS", "🛡️"),
                ("DE", "🧤"),
                ("SG", "🟩"),
                ("CA", "🟨"),
                ("CV", "🟥"),
                ("GS", "🥅"),
            ):
                val = scouts_raw.get(key)
                if val:
                    label = icon if key in ("SG",) else f"{icon}{esc(val)}"
                    mini_chips.append(f'<span class="scout-chip">{label}</span>')
            chips_html = f'<div class="pitch-live-chips">{"".join(mini_chips[:4])}</div>' if mini_chips else ""
        else:
            score_pill = f'<div class="pitch-xp-pill" style="color:#94a3b8;border-color:#475569;">⏳ xP {xp_exp:.1f}</div>'
            chips_html = ""

        return (
            f'<div class="{cls}" title="{nome} ({clube})">'
            f'{tag_html}'
            f'<img src="{foto}" class="pitch-avatar" onerror="this.src=\'{DEFAULT_SILHOUETTE}\';"/>'
            f'<div class="pitch-label">{nome}</div>'
            f'<div class="pitch-meta">{escudo_img}{clube} • {pos}</div>'
            f'{score_pill}'
            f'{chips_html}'
            f'</div>'
        )

    ata_df = selected_df[selected_df["Posicao"] == "Atacante"]
    mei_df = selected_df[selected_df["Posicao"] == "Meia"]
    def_raw = selected_df[selected_df["Posicao"].isin(["Lateral", "Zagueiro"])]
    def_df = order_defensive_line(def_raw) if not def_raw.empty else def_raw
    gol_df = selected_df[selected_df["Posicao"] == "Goleiro"]
    tec_df = selected_df[selected_df["Posicao"] == "Técnico"]

    rows_html = []
    for sector_df in (ata_df, mei_df, def_df, gol_df):
        if sector_df is not None and not sector_df.empty:
            nodes = []
            for _, p in sector_df.iterrows():
                is_cap = captain_id is not None and int(p["ID"]) == int(captain_id)
                nodes.append(_build_live_node_html(p, is_cap=is_cap))
            rows_html.append(f'<div class="pitch-row">{"".join(nodes)}</div>')

    coach_html = ""
    if not tec_df.empty:
        t = tec_df.iloc[0]
        t_id = int(t["ID"])
        t_nome = esc(t.get("Nome", ""))
        t_clube = esc(t.get("Clube", ""))
        t_info = pontuados.get(str(t_id)) if pontuados else None
        t_pts = f"{float(t_info.get('pontuacao', 0.0)):+.2f} pts" if t_info is not None else f"⏳ xP {float(t.get('Media_Ajustada', 0.0)):.2f}"
        coach_html = (
            f'<div style="display:flex;justify-content:center;margin-top:8px;position:relative;z-index:2;">'
            f'<span style="background:rgba(15,23,42,0.9);border:1px solid #475569;border-radius:10px;'
            f'padding:6px 14px;font-size:0.78rem;color:#e2e8f0;">'
            f'👔 <b>Técnico:</b> {t_nome} ({t_clube}) • <b>{t_pts}</b>'
            f'</span></div>'
        )

    bench_html = ""
    if reservas:
        bench_nodes = []
        for pos in ["Goleiro", "Lateral", "Zagueiro", "Meia", "Atacante"]:
            if pos in reservas and hasattr(reservas[pos], "get"):
                bench_nodes.append(_build_live_node_html(reservas[pos], is_super=(pos == super_sub_pos)))
        if bench_nodes:
            bench_html = (
                '<div class="pitch-bench-strip">'
                '<div style="font-size:0.78rem;font-weight:800;color:#94a3b8;text-transform:uppercase;'
                'margin-bottom:8px;text-align:center;">🔄 Banco de Reservas Ao Vivo</div>'
                f'<div class="pitch-row" style="margin:0;">{"".join(bench_nodes)}</div>'
                '</div>'
            )

    st.html(
        f'<div class="pitch-wrapper">'
        f'<div class="pitch-penalty-top"></div>'
        f'<div class="pitch-midline"></div>'
        f'<div class="pitch-center-circle"></div>'
        f'<div class="pitch-penalty-bottom"></div>'
        f'{"".join(rows_html)}'
        f'{coach_html}'
        f'</div>'
        f'{bench_html}'
    )


def render_live_player_card(p, pinfo=None, is_captain=False, is_super_sub=False):
    """Renderiza um card visual de acompanhamento ao vivo com sanitização anti-XSS."""
    nome = esc(p.get("Nome", "Sem Nome"))
    pos_abrev = esc(str(p.get("Posicao", ""))[:3].upper())
    clube = esc(p.get("Clube", ""))
    foto = safe_url(p.get("Foto", ""), fallback=DEFAULT_SILHOUETTE)
    escudo = safe_url(p.get("Escudo", ""))

    has_played = pinfo is not None
    card_class = "live-card"
    if has_played:
        card_class += " live-card-playing"
    if is_captain:
        card_class += " live-card-captain"
    elif is_super_sub:
        card_class += " live-card-super-sub"

    captain_html = '<div class="badge-captain">👑 CAPITÃO (1.5x)</div>' if is_captain else ""
    super_sub_html = (
        '<div class="badge-captain" style="background:#10b981;color:#fff;font-size:0.72rem;'
        'padding:2px 6px;border-radius:6px;box-shadow:0 0 8px rgba(16,185,129,0.5);" '
        'title="Reserva de Luxo">⭐ LUXO</div>'
        if is_super_sub
        else ""
    )
    badge_html = super_sub_html if is_super_sub else captain_html
    escudo_html = f'<img src="{escudo}" class="club-crest"/>' if escudo else ""

    xp_expected = float(p.get("Media_Ajustada", 0.0) or 0.0) * (1.5 if is_captain else 1.0)
    preco_atleta = float(p.get("Preco", 10.0) or 10.0)
    min_val = float(p.get("Min_Val", preco_atleta * 0.37) or preco_atleta * 0.37)

    if has_played:
        pts_bruto = float(pinfo.get("pontuacao", 0.0) or 0.0)
        pts_calc = pts_bruto * 1.5 if is_captain else pts_bruto
        pts_color = "#34d399" if pts_calc >= 0 else "#f87171"
        sub_txt = f'<div style="font-size:0.65rem;color:#f59e0b;">(Base: {pts_bruto:.2f} pts)</div>' if is_captain else ""

        diff = pts_calc - xp_expected
        if diff > 0.5:
            perf_html = f'<div style="font-size:0.65rem;font-weight:800;color:#34d399;margin-top:2px;">🔥 +{diff:.2f} vs xP ({xp_expected:.1f})</div>'
        elif diff < -0.5:
            perf_html = f'<div style="font-size:0.65rem;font-weight:800;color:#f87171;margin-top:2px;">❄️ {diff:.2f} vs xP ({xp_expected:.1f})</div>'
        else:
            perf_html = f'<div style="font-size:0.65rem;font-weight:800;color:#fbbf24;margin-top:2px;">🎯 Na meta xP ({xp_expected:.1f})</div>'

        diff_val = pts_bruto - min_val
        if diff_val >= 0:
            val_html = f'<div style="font-size:0.65rem;font-weight:800;color:#34d399;margin-top:2px;background:rgba(52,211,153,0.12);padding:2px 4px;border-radius:4px;border:1px solid rgba(52,211,153,0.3);">📈 +{diff_val:.2f} (Mín {min_val:.1f})</div>'
        else:
            val_html = f'<div style="font-size:0.65rem;font-weight:800;color:#f87171;margin-top:2px;background:rgba(248,113,113,0.12);padding:2px 4px;border-radius:4px;border:1px solid rgba(248,113,113,0.3);">📉 -{abs(diff_val):.2f} (Mín {min_val:.1f})</div>'

        score_box_html = (
            f'<div class="live-score-box">'
            f'<div class="live-score-val" style="color:{pts_color};">{pts_calc:+.2f} <span style="font-size:0.8rem;">pts</span></div>'
            f'{sub_txt}'
            f'{perf_html}'
            f'{val_html}'
            f'</div>'
        )

        scouts_raw = pinfo.get("scout") or {}
        scout_chips = []
        if isinstance(scouts_raw, dict):
            scout_specs = [
                ("G", "scout-chip-g", "⚽", "G", True),
                ("A", "scout-chip-a", "🎯", "A", True),
                ("DS", "scout-chip-ds", "🛡️", "DS", True),
                ("DE", "scout-chip-de", "🧤", "DE", True),
                ("SG", "scout-chip-sg", "🛡️", "SG", False),
                ("FD", "scout-chip-a", "⚡", "FD", True),
                ("FF", "scout-chip-a", "👟", "FF", True),
                ("FT", "scout-chip-g", "🥅", "FT", True),
                ("FS", "scout-chip-ds", "🩹", "FS", True),
                ("CA", "scout-chip-ca", "🟨", "CA", True),
                ("CV", "scout-chip-cv", "🟥", "CV", True),
                ("FC", "scout-chip-cv", "⚠️", "FC", True),
                ("GS", "scout-chip-cv", "🥅", "GS", True),
                ("I", "scout-chip-ca", "🚩", "Imp", True),
                ("DP", "scout-chip-g", "🧤", "DP", True),
                ("PP", "scout-chip-cv", "❌", "PP", True),
                ("GC", "scout-chip-cv", "🚫", "GC", True),
                ("V", "scout-chip-g", "🏆", "Vit", False),
            ]
            for key, css_cls, icon, label, show_count in scout_specs:
                val = scouts_raw.get(key)
                if val:
                    text = f"{icon} {esc(val)}{label}" if show_count else f"{icon} {label}"
                    scout_chips.append(f'<span class="scout-chip {css_cls}">{text}</span>')

        chips_html = "".join(scout_chips) if scout_chips else '<span style="font-size:0.70rem;color:#94a3b8;">Em campo</span>'

    else:
        val_meta_html = f'<div style="font-size:0.65rem;font-weight:700;color:#38bdf8;margin-top:2px;">💵 Mínimo: {min_val:.2f} pts</div>'
        score_box_html = (
            f'<div class="live-score-box">'
            f'<div class="live-score-waiting">⏳ AGUARDANDO</div>'
            f'<div style="font-size:0.65rem;font-weight:700;color:#94a3b8;margin-top:2px;">⚡ xP: {xp_expected:.2f} pts</div>'
            f'{val_meta_html}'
            f'</div>'
        )
        chips_html = '<span style="font-size:0.70rem;color:#64748b;">Jogo a iniciar</span>'

    html = (
        f'<div class="{card_class}">'
        f'{badge_html}'
        f'<div class="badge-pos">{pos_abrev}</div>'
        f'<div class="card-top">'
        f'<img src="{foto}" class="player-photo" onerror="this.src=\'{DEFAULT_SILHOUETTE}\';"/>'
        f'<div class="player-name" title="{nome}">{nome}</div>'
        f'<div class="player-club">{escudo_html}<span>{clube}</span></div>'
        f'</div>'
        f'{score_box_html}'
        f'<div class="live-scouts-container">{chips_html}</div>'
        f'</div>'
    )
    st.html(html)


def handle_globo_escalacao_result(
    success,
    resp_globo,
    rodada_num,
    selected_df,
    capitao_row,
    reservas,
    super_sub_pos="Atacante",
    formation="4-3-3",
):
    """Trata resposta do envio de escalação para a Globo sem bloqueio com time.sleep."""
    if success:
        st.balloons()
        st.toast("🎉 Time escalado diretamente na sua conta do Cartola FC!", icon="⚽")
        saved_meta = save_official_team(
            rodada=rodada_num,
            starters_df=selected_df,
            captain_id=int(capitao_row["ID"]),
            reserves_dict=reservas,
            super_sub_pos=super_sub_pos,
            formation=formation,
        )
        for key in (
            "custom_starters_df",
            "custom_reserves",
            "custom_super_sub_pos",
            "select_captain_change",
            "quick_captain_id_select",
            "quick_super_sub_pos_select",
            "quick_super_sub_select_v2",
        ):
            st.session_state.pop(key, None)

        st.cache_data.clear()
        try:
            r_int = int(rodada_num)
            if 1 <= r_int <= 38:
                st.session_state["selected_official_round"] = r_int
                st.session_state["app_mode_radio"] = "oficial"
        except (TypeError, ValueError):
            pass

        verified_glb = isinstance(resp_globo, dict) and bool(resp_globo.get("_verified_on_globo"))
        msg_globo = str(resp_globo.get("mensagem", "")).strip() if isinstance(resp_globo, dict) else ""
        confirm_tag = "confirmado na Globo" if verified_glb else "enviado à Globo"
        extra_api_msg = f" ({msg_globo})" if msg_globo else ""
        cloud_suffix = (
            "e salvo no App & Google Sheets!"
            if saved_meta.get("_saved_cloud")
            else "e salvo localmente no App (Google Sheets em modo leitura)."
        )
        st.session_state["last_action_notice"] = (
            "success",
            f"🎉 Time {confirm_tag}{extra_api_msg} {cloud_suffix}",
        )
        st.rerun()
    else:
        if "Expired" in str(resp_globo) or "não autorizado" in str(resp_globo) or "401" in str(resp_globo):
            st.error("❌ **Token da Globo Expirado:** O JWT do GloboID dura 60 min a partir da emissão no navegador.")
            st.info(
                "💡 **Por que às vezes parece durar menos?** Se você copiou o `Authorization: Bearer ...` de uma aba do Cartola "
                "que já estava aberta há 45 minutos, o token já tinha apenas ~15 min restantes de validade.\n\n"
                "**Como renovar (ou habilitar Auto-Refresh):**\n"
                "1. No site do Cartola (`ge.globo.com/cartola`), aperte **F12 → Rede/Network** e dê **F5**.\n"
                "2. Para renovar rápido (até 60 min): copie o header **`Authorization`** (`Bearer eyJ...`) da requisição **`time`**.\n"
                "3. Para **Auto-Refresh contínuo**: se aparecer a requisição **`token`** (`openid-connect/token`), copie a aba **Resposta (JSON)** completa e cole no menu lateral em **'🔑 Renovar Token da Globo'**!"
            )
        elif "cofre" in str(resp_globo).lower():
            team_cost = selected_df["Preco"].sum() if ("Preco" in selected_df.columns) else 0.0
            st.error("💰 **Saldo Insuficiente no Cartola (Cofre):**")
            st.warning(
                f"O Cartola FC recusou a escalação porque o custo total do time (**C$ {team_cost:.2f}**) ultrapassa o saldo de cartoletas disponível no seu cofre na conta oficial da Globo.\n\n"
                "👉 **Como resolver em 2 passos rápidos:**\n"
                "1. No menu lateral, acerte o campo **💰 Orçamento / Cofre (C$)** com o valor exato do seu saldo na Globo.\n"
                "2. Clique em **🚀 OTIMIZAR NOVO TIME** e tente escalar novamente."
            )
        else:
            st.error(f"❌ Erro ao enviar para o Cartola: {resp_globo}")


def render_login_screen():
    """Tela de conexão do Token Bearer do Cartola FC."""
    st.html(
        """
        <div style="max-width: 600px; margin: 20px auto 10px auto; padding: 28px 24px; background: linear-gradient(145deg, rgba(15,23,42,0.95), rgba(30,41,59,0.95)); border: 1px solid rgba(56,189,248,0.3); border-radius: 20px; box-shadow: 0 20px 40px rgba(0,0,0,0.6); text-align: center;">
            <div style="font-size: 3.2rem; margin-bottom: 8px;">🛡️⚽</div>
            <h1 style="font-size: 1.75rem; font-weight: 800; color: #f8fafc; margin: 0; background: linear-gradient(90deg, #38bdf8, #818cf8); -webkit-background-clip: text; -webkit-text-fill-color: transparent;">M1TOS EC • Conexão Globo</h1>
            <p style="color: #94a3b8; font-size: 0.92rem; margin-top: 6px; margin-bottom: 14px;">Conecte seu Bearer Token oficial para escalação em 1 clique e sincronização em tempo real.</p>
        </div>
        """
    )

    _, col_center, _ = st.columns([1, 2.4, 1])
    with col_center:
        with st.container():
            st.markdown("### 🔑 Conexão via Token do Cartola FC")

            token_input = st.text_area(
                "Cole seu Bearer Token (ou JSON completo da rota `token` para Auto-Refresh):",
                placeholder='Bearer eyJhbGci...  ou  {"access_token": "...", "refresh_token": "..."}',
                height=110,
                key="gateway_token_input",
                help="Cole o token Bearer/JWT oficial ou o JSON de resposta da requisição `token` do DevTools.",
            )
            remember_session = st.checkbox(
                "💾 Salvar sessão criptografada (Google Sheets)",
                value=True,
                help="Armazena o token criptografado com Fernet quando o Google Sheets tiver escrita habilitada.",
            )

            if st.button("🚀 CONECTAR MEU TIME", type="primary", use_container_width=True, key="gateway_btn_do_token"):
                auth_header, glbid_val, refresh_tok = AuthManager.parse_token_input(token_input)
                rem_sec = get_jwt_remaining_seconds(auth_header)
                if not auth_header:
                    st.warning("⚠️ Cole o seu Bearer Token (ou JSON do OIDC) no campo acima para continuar.")
                elif rem_sec is not None and rem_sec <= 0 and not refresh_tok:
                    st.error(
                        f"❌ Este token já está expirado há {max(1, abs(rem_sec) // 60)} min. "
                        "Dê **F5** na página do Cartola e copie o `Authorization` novo."
                    )
                else:
                    with st.spinner("Validando token com a API do Cartola FC..."):
                        sess_candidate = {
                            "email": "usuario@cartola.pro",
                            "token": auth_header,
                            "glbid": glbid_val,
                            "refresh_token": refresh_tok,
                            "authenticated_at": datetime.now().isoformat(),
                        }
                        fresh = AuthManager.ensure_fresh_session(sess_candidate)
                        if fresh:
                            auth_header = fresh["token"]
                            glbid_val = fresh.get("glbid", glbid_val)
                            refresh_tok = fresh.get("refresh_token", refresh_tok)

                        valid, team_info = AuthManager.validate_token(auth_header, glbid=glbid_val)
                        if valid:
                            team_name = team_info.get("nome", "M1TOS EC") if team_info else "M1TOS EC"
                            patrimonio = float(team_info.get("patrimonio", 136.94)) if team_info else 136.94
                            sess = {
                                "email": "usuario@cartola.pro",
                                "token": auth_header,
                                "glbid": glbid_val,
                                "refresh_token": refresh_tok,
                                "authenticated_at": datetime.now().isoformat(),
                                "team_name": team_name,
                                "nome_cartola": team_info.get("nome_cartola", "") if team_info else "",
                                "patrimonio": patrimonio,
                                "foto_perfil": team_info.get("foto_perfil", "") if team_info else "",
                                "url_escudo_svg": team_info.get("url_escudo_svg", "") if team_info else "",
                            }
                            _, saved_cloud, cloud_err = AuthManager.save_session(sess, save_to_cloud=remember_session)
                            st.session_state["cartola_session"] = sess
                            st.session_state["cartola_token"] = auth_header
                            st.session_state["guest_mode"] = False
                            st.session_state["logged_out"] = False
                            rem_final = get_jwt_remaining_seconds(auth_header)
                            ttl_info = f" ({rem_final // 60} min restantes)" if rem_final and rem_final > 0 else ""
                            st.toast(f"🎉 Conectado ao time {team_name}{ttl_info}!", icon="✅")
                            if remember_session and not saved_cloud and cloud_err == "readonly":
                                st.toast("Token mantido na sessão atual (Google Sheets em modo leitura).", icon="ℹ️")
                            st.rerun()
                        else:
                            st.error(
                                "❌ Token inválido ou expirado. Dê **F5** no site do Cartola para gerar um novo token."
                            )

            with st.expander("📖 Tutorial Rápido: Como pegar Token novo (ou Auto-Refresh)", expanded=False):
                st.markdown(
                    """
                1. Abra **[ge.globo.com/cartola](https://ge.globo.com/cartola/)** logado e pressione **`F12`** → aba **Rede / Network**.
                2. Pressione **`F5`** para renovar a sessão na Globo *(se a aba estava aberta há muito tempo, sem F5 o token antigo já vem quase expirado!)*.
                3. **Opção rápida (dura até 60 min):** filtre por **`time`**, clique em **`info`** → **Request Headers** e copie **`Authorization: Bearer ey...`**.
                4. **Opção com Auto-Refresh:** filtre por **`token`** (`openid-connect/token`), abra a aba **Resposta / Response** e cole o JSON inteiro acima!
                """
                )

            st.markdown("---")
            if st.button("👀 Continuar sem Token (Modo Simulador / Público)", use_container_width=True, key="gateway_btn_guest"):
                st.session_state["guest_mode"] = True
                st.session_state["logged_out"] = False
                st.rerun()
