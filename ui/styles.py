"""Estilização CSS customizada para o Cartola FC Optimizer Pro (Dark Pro + Campinho 2D)."""

import streamlit as st


def inject_custom_css() -> None:
    """Injeta os estilos CSS do dashboard, cards táticos, campinho 2D e gate de autenticação."""
    st.html("""
    <style>
        .main-header {
            font-size: 2.05rem;
            font-weight: 800;
            color: #38bdf8;
            text-align: center;
            margin-bottom: 2px;
            text-shadow: 0 2px 10px rgba(56, 189, 248, 0.2);
        }
        .sub-header {
            font-size: 0.92rem;
            color: #94a3b8;
            text-align: center;
            margin-bottom: 16px;
        }
        .auth-gate-box {
            max-width: 560px;
            margin: 30px auto 14px auto;
            padding: 28px 24px;
            background: linear-gradient(145deg, rgba(15,23,42,0.96), rgba(30,41,59,0.96));
            border: 1px solid rgba(56,189,248,0.35);
            border-radius: 18px;
            box-shadow: 0 18px 36px rgba(0,0,0,0.55);
            text-align: center;
        }
        .metric-card {
            background: linear-gradient(135deg, #1e293b, #0f172a);
            border-radius: 12px;
            padding: 14px;
            border: 1px solid #334155;
            text-align: center;
            box-shadow: 0 4px 10px rgba(0, 0, 0, 0.2);
            margin-bottom: 14px;
        }
        .metric-title {
            font-size: 0.78rem;
            color: #94a3b8;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }
        .metric-value {
            font-size: 1.45rem;
            font-weight: 700;
            color: #38bdf8;
        }
        .command-bar {
            background: linear-gradient(135deg, rgba(15,23,42,0.95), rgba(30,41,59,0.9));
            border: 1px solid #334155;
            border-radius: 14px;
            padding: 12px 16px;
            margin-bottom: 12px;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
        }
        .mode-pill {
            display: inline-block;
            font-size: 0.72rem;
            font-weight: 800;
            padding: 3px 10px;
            border-radius: 999px;
            letter-spacing: 0.4px;
            text-transform: uppercase;
            margin-right: 6px;
        }
        .mode-pill-official {
            background: rgba(16, 185, 129, 0.16);
            color: #34d399;
            border: 1px solid rgba(16, 185, 129, 0.4);
        }
        .mode-pill-draft {
            background: rgba(245, 158, 11, 0.16);
            color: #fbbf24;
            border: 1px solid rgba(245, 158, 11, 0.4);
        }
        .mode-pill-sim {
            background: rgba(56, 189, 248, 0.16);
            color: #38bdf8;
            border: 1px solid rgba(56, 189, 248, 0.4);
        }
        .sector-header {
            font-size: 1.10rem;
            font-weight: 700;
            color: #f1f5f9;
            margin-top: 14px;
            margin-bottom: 10px;
            border-left: 4px solid #38bdf8;
            padding-left: 10px;
        }
        /* Card do Jogador sem height fixo (evita overflow em linhas de 5 jogadores) */
        .player-card {
            background: #1e293b;
            border: 1px solid #334155;
            border-radius: 14px;
            padding: 12px 8px;
            text-align: center;
            position: relative;
            transition: transform 0.2s, box-shadow 0.2s;
            margin-bottom: 12px;
            box-shadow: 0 4px 8px rgba(0,0,0,0.2);
            min-height: 255px;
            height: auto;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            align-items: center;
            box-sizing: border-box;
        }
        .player-card:hover {
            transform: translateY(-3px);
            box-shadow: 0 8px 18px rgba(0,0,0,0.35);
            border-color: #475569;
        }
        .player-card-captain {
            background: linear-gradient(145deg, #2a2415, #1e1b10);
            border: 2px solid #f59e0b;
            box-shadow: 0 0 15px rgba(245, 158, 11, 0.25);
        }
        .player-card-super-sub {
            background: linear-gradient(145deg, #132e23, #0d1e17);
            border: 2px solid #10b981;
            box-shadow: 0 0 15px rgba(16, 185, 129, 0.25);
        }
        .badge-captain {
            position: absolute;
            top: 8px;
            left: 8px;
            background: #f59e0b;
            color: #000;
            font-size: 0.65rem;
            font-weight: 800;
            padding: 2px 6px;
            border-radius: 6px;
            text-transform: uppercase;
            z-index: 2;
        }
        .badge-pos {
            position: absolute;
            top: 8px;
            right: 8px;
            background: #334155;
            color: #94a3b8;
            font-size: 0.65rem;
            font-weight: 700;
            padding: 2px 6px;
            border-radius: 6px;
            z-index: 2;
        }
        .card-top {
            width: 100%;
            display: flex;
            flex-direction: column;
            align-items: center;
            padding-top: 10px;
        }
        .player-photo {
            width: 60px;
            height: 60px;
            border-radius: 50%;
            object-fit: cover;
            margin: 4px auto 6px auto;
            display: block;
            background: #0f172a;
            border: 2px solid #475569;
        }
        .club-crest {
            width: 18px;
            height: 18px;
            vertical-align: middle;
            margin-right: 4px;
            object-fit: contain;
        }
        .player-name {
            font-size: 0.88rem;
            font-weight: 700;
            color: #f8fafc;
            margin-bottom: 2px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            max-width: 95%;
            height: 20px;
            line-height: 20px;
        }
        .player-club {
            font-size: 0.74rem;
            color: #94a3b8;
            min-height: 20px;
            line-height: 18px;
            display: flex;
            align-items: center;
            justify-content: center;
            flex-wrap: wrap;
        }
        .card-bottom {
            width: 100%;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: flex-end;
            min-height: 52px;
            margin-top: 6px;
        }
        .badges-wrap {
            display: flex;
            flex-wrap: wrap;
            justify-content: center;
            gap: 3px;
            width: 100%;
        }
        .stat-badge {
            display: inline-block;
            padding: 2px 6px;
            border-radius: 6px;
            font-size: 0.70rem;
            font-weight: 700;
            margin: 1px;
        }
        .badge-price {
            background: #0f172a;
            color: #fbbf24;
            border: 1px solid #334155;
        }
        .badge-xp {
            background: rgba(56, 189, 248, 0.15);
            color: #38bdf8;
            border: 1px solid rgba(56, 189, 248, 0.3);
        }
        .badge-sg {
            background: rgba(34, 197, 94, 0.15);
            color: #4ade80;
            border: 1px solid rgba(34, 197, 94, 0.3);
        }
        .swap-gain-box {
            font-size: 0.70rem;
            color: #4ade80;
            font-weight: 700;
            min-height: 16px;
            line-height: 16px;
            margin-top: 4px;
        }

        /* Campinho Tático 2D Dark Pro */
        .pitch-wrapper {
            background: linear-gradient(180deg, #064e3b 0%, #053e30 50%, #022c22 100%);
            border: 2px solid rgba(255, 255, 255, 0.22);
            border-radius: 18px;
            padding: 18px 10px;
            position: relative;
            overflow: hidden;
            box-shadow: inset 0 0 40px rgba(0, 0, 0, 0.45), 0 10px 25px rgba(0, 0, 0, 0.35);
            margin-bottom: 14px;
        }
        .pitch-midline {
            position: absolute;
            top: 50%;
            left: 0;
            right: 0;
            height: 2px;
            background: rgba(255, 255, 255, 0.14);
            pointer-events: none;
            z-index: 0;
        }
        .pitch-center-circle {
            position: absolute;
            top: 50%;
            left: 50%;
            width: 110px;
            height: 110px;
            transform: translate(-50%, -50%);
            border: 2px solid rgba(255, 255, 255, 0.14);
            border-radius: 50%;
            pointer-events: none;
            z-index: 0;
        }
        .pitch-penalty-top {
            position: absolute;
            top: 0;
            left: 50%;
            width: 240px;
            height: 68px;
            transform: translateX(-50%);
            border: 2px solid rgba(255, 255, 255, 0.14);
            border-top: none;
            border-radius: 0 0 10px 10px;
            pointer-events: none;
            z-index: 0;
        }
        .pitch-penalty-bottom {
            position: absolute;
            bottom: 0;
            left: 50%;
            width: 240px;
            height: 68px;
            transform: translateX(-50%);
            border: 2px solid rgba(255, 255, 255, 0.14);
            border-bottom: none;
            border-radius: 10px 10px 0 0;
            pointer-events: none;
            z-index: 0;
        }
        .pitch-row {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-evenly;
            align-items: center;
            gap: 10px;
            margin: 12px 0;
            position: relative;
            z-index: 2;
        }
        .pitch-node {
            width: 126px;
            background: rgba(15, 23, 42, 0.88);
            backdrop-filter: blur(6px);
            border: 1px solid rgba(148, 163, 184, 0.35);
            border-radius: 12px;
            padding: 8px 6px;
            text-align: center;
            box-shadow: 0 6px 14px rgba(0, 0, 0, 0.35);
            position: relative;
        }
        .pitch-node-captain {
            border: 2px solid #f59e0b;
            box-shadow: 0 0 14px rgba(245, 158, 11, 0.35);
        }
        .pitch-node-super {
            border: 2px solid #10b981;
            box-shadow: 0 0 14px rgba(16, 185, 129, 0.35);
        }
        .pitch-node-sub-in {
            border: 2px solid #38bdf8;
            box-shadow: 0 0 14px rgba(56, 189, 248, 0.35);
        }
        .pitch-node-sub-out {
            opacity: 0.62;
            border: 1px dashed #64748b;
        }
        .pitch-live-chips {
            display: flex;
            flex-wrap: wrap;
            justify-content: center;
            gap: 2px;
            margin-top: 4px;
        }
        .pitch-avatar {
            width: 44px;
            height: 44px;
            border-radius: 50%;
            object-fit: cover;
            border: 2px solid #475569;
            background: #0f172a;
            display: block;
            margin: 2px auto 4px auto;
        }
        .pitch-label {
            font-size: 0.78rem;
            font-weight: 800;
            color: #f8fafc;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .pitch-meta {
            font-size: 0.67rem;
            color: #94a3b8;
            margin-top: 1px;
        }
        .pitch-xp-pill {
            display: inline-block;
            margin-top: 4px;
            padding: 2px 7px;
            border-radius: 999px;
            font-size: 0.68rem;
            font-weight: 800;
            background: rgba(56, 189, 248, 0.18);
            color: #38bdf8;
            border: 1px solid rgba(56, 189, 248, 0.35);
        }
        .pitch-bench-strip {
            background: rgba(15, 23, 42, 0.85);
            border: 1px solid #334155;
            border-radius: 14px;
            padding: 12px;
            margin-top: 10px;
        }

        /* Estilo do Card do Perfil do Time na Sidebar */
        .team-profile-card {
            background: linear-gradient(135deg, #0f172a 0%, #1e293b 50%, #172554 100%);
            border: 1px solid #3b82f6;
            border-radius: 16px;
            padding: 14px 12px;
            text-align: center;
            margin-bottom: 14px;
            box-shadow: 0 8px 20px rgba(59, 130, 246, 0.15);
        }
        .team-shield {
            font-size: 2.1rem;
            margin-bottom: 4px;
            filter: drop-shadow(0 0 10px rgba(56, 189, 248, 0.45));
        }
        .team-shield-img {
            width: 52px;
            height: 52px;
            object-fit: contain;
            margin: 0 auto 6px auto;
            display: block;
            filter: drop-shadow(0 0 10px rgba(56, 189, 248, 0.45));
        }
        .team-title {
            font-size: 1.25rem;
            font-weight: 900;
            color: #f8fafc;
            letter-spacing: 0.8px;
            margin-bottom: 2px;
            text-shadow: 0 2px 8px rgba(0, 0, 0, 0.5);
        }
        .team-subtitle {
            font-size: 0.72rem;
            font-weight: 600;
            color: #38bdf8;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 8px;
        }
        .market-status-pill {
            display: inline-flex;
            align-items: center;
            background: rgba(16, 185, 129, 0.15);
            color: #34d399;
            border: 1px solid rgba(16, 185, 129, 0.3);
            padding: 3px 10px;
            border-radius: 20px;
            font-size: 0.70rem;
            font-weight: 700;
            margin: 2px 0;
        }
        .sidebar-section {
            font-size: 0.78rem;
            font-weight: 800;
            color: #94a3b8;
            text-transform: uppercase;
            letter-spacing: 0.8px;
            margin-top: 14px;
            margin-bottom: 6px;
            border-bottom: 1px solid #334155;
            padding-bottom: 4px;
        }
        .sidebar-footer {
            text-align: center;
            color: #64748b;
            font-size: 0.70rem;
            margin-top: 22px;
            padding-top: 10px;
            border-top: 1px solid #1e293b;
        }
        /* Estilos dos Cards de Parciais Ao Vivo */
        .live-card {
            background: #1e293b;
            border: 1px solid #334155;
            border-radius: 14px;
            padding: 10px 8px;
            text-align: center;
            position: relative;
            min-height: 315px;
            height: auto;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            align-items: center;
            box-sizing: border-box;
            box-shadow: 0 4px 10px rgba(0,0,0,0.2);
            margin-bottom: 12px;
        }
        .live-card-playing {
            border-color: #38bdf8;
            box-shadow: 0 0 14px rgba(56, 189, 248, 0.25);
        }
        .live-card-captain {
            background: linear-gradient(145deg, #2a2415, #1e1b10);
            border: 2px solid #f59e0b;
            box-shadow: 0 0 15px rgba(245, 158, 11, 0.3);
        }
        .live-card-super-sub {
            background: linear-gradient(145deg, #132e23, #0d1e17);
            border: 2px solid #10b981;
            box-shadow: 0 0 15px rgba(16, 185, 129, 0.3);
        }
        .live-score-box {
            background: rgba(15, 23, 42, 0.95);
            border: 1px solid #334155;
            border-radius: 8px;
            padding: 6px 8px;
            margin: 4px 0;
            width: 100%;
            box-sizing: border-box;
            text-align: center;
        }
        .live-score-val {
            font-size: 1.30rem;
            font-weight: 900;
            line-height: 1.2;
        }
        .live-score-waiting {
            font-size: 0.82rem;
            font-weight: 700;
            color: #94a3b8;
        }
        .live-scouts-container {
            display: flex;
            flex-wrap: wrap;
            justify-content: center;
            gap: 2px;
            width: 100%;
            min-height: 22px;
            margin-top: 3px;
        }
        .scout-chip {
            font-size: 0.62rem;
            font-weight: 800;
            padding: 1px 4px;
            border-radius: 4px;
            background: #334155;
            color: #f1f5f9;
            display: inline-block;
            white-space: nowrap;
        }
        .scout-chip-g { background: #059669; color: #fff; }
        .scout-chip-a { background: #0284c7; color: #fff; }
        .scout-chip-ds { background: #4f46e5; color: #fff; }
        .scout-chip-de { background: #d97706; color: #fff; }
        .scout-chip-sg { background: #16a34a; color: #fff; }
        .scout-chip-ca { background: #eab308; color: #000; }
        .scout-chip-cv { background: #dc2626; color: #fff; }

        /* Mercado & Consultor */
        .market-player-card {
            background: #1e293b;
            border: 1px solid #334155;
            border-radius: 14px;
            padding: 10px 8px;
            text-align: center;
            position: relative;
            min-height: 295px;
            height: auto;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            align-items: center;
            box-sizing: border-box;
            box-shadow: 0 4px 8px rgba(0,0,0,0.2);
            margin-bottom: 12px;
        }
        .market-tag {
            display: inline-block;
            padding: 2px 8px;
            border-radius: 6px;
            font-size: 0.68rem;
            font-weight: 800;
            text-transform: uppercase;
            margin-top: 2px;
        }
        .market-rationale {
            font-size: 0.70rem;
            color: #94a3b8;
            background: rgba(15, 23, 42, 0.7);
            border-radius: 6px;
            padding: 5px 6px;
            line-height: 1.28;
            width: 100%;
            box-sizing: border-box;
            min-height: 44px;
            display: -webkit-box;
            -webkit-line-clamp: 3;
            -webkit-box-orient: vertical;
            overflow: hidden;
            text-align: center;
        }
        .consult-card {
            background: #1e293b;
            border: 1px solid #334155;
            border-radius: 12px;
            padding: 12px 14px;
            margin-bottom: 12px;
            box-shadow: 0 4px 8px rgba(0,0,0,0.2);
        }
        .consult-badge {
            font-size: 0.70rem;
            font-weight: 800;
            padding: 3px 8px;
            border-radius: 6px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }
        .consult-badge-manter {
            background: rgba(16, 185, 129, 0.15);
            color: #34d399;
            border: 1px solid rgba(16, 185, 129, 0.3);
        }
        .consult-badge-atencao {
            background: rgba(245, 158, 11, 0.15);
            color: #fbbf24;
            border: 1px solid rgba(245, 158, 11, 0.3);
        }
        .consult-badge-trocar {
            background: rgba(239, 68, 68, 0.15);
            color: #f87171;
            border: 1px solid rgba(239, 68, 68, 0.3);
        }
        .consult-rationale {
            font-size: 0.80rem;
            color: #e2e8f0;
            background: rgba(15, 23, 42, 0.75);
            border-radius: 8px;
            padding: 8px 10px;
            margin-top: 8px;
            line-height: 1.35;
        }
        .consult-swap-box {
            background: linear-gradient(135deg, rgba(30, 58, 138, 0.25), rgba(15, 23, 42, 0.85));
            border: 1px dashed #38bdf8;
            border-radius: 8px;
            padding: 8px 10px;
            margin-top: 8px;
        }

        @media (max-width: 768px) {
            .main-header { font-size: 1.5rem; }
            .metric-value { font-size: 1.2rem; }
            .player-card { min-height: 235px; padding: 8px 4px; }
            .live-card { min-height: 280px; padding: 6px 4px; }
            .market-player-card { min-height: 270px; padding: 6px 4px; }
            .player-photo { width: 46px; height: 46px; }
            .player-name { font-size: 0.78rem; }
            .live-score-val { font-size: 1.12rem; }
            .pitch-node { width: 96px; padding: 6px 4px; }
            .pitch-avatar { width: 36px; height: 36px; }
        }
    </style>
    """)
