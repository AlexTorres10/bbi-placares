import streamlit as st
from PIL import Image, ImageDraw, ImageFont
import io
import os

# Limit PIL image pixels to prevent decompression bomb DoS (~100 MP)
Image.MAX_IMAGE_PIXELS = 100_000_000
import re
import json
import sys
import base64
from typing import Dict, List, Optional
from utils.cup_generator import CupGenerator
from streamlit_clickable_images import clickable_images

# Adicionar utils ao path
sys.path.append(os.path.dirname(__file__))

from datetime import date, datetime, timedelta
import csv
import plotly.graph_objects as go

from utils.results_parser import ResultsParser
from utils.table_processor import TableProcessor
from utils.bbi_functions import _season_start, _season_label
from utils.image_generator import ImageGenerator
from utils.github_handler import GitHubHandler
from utils.news_generator import NewsGenerator
from utils.table_validator import TableValidator
from utils.stats_engine import compute_league_stats
from utils.insights_cache import (
    load_cached_stats,
    get_cache_meta,
    is_stale,
    save_stats,
    rebuild_for_liga,
)
from utils.position_history import (
    detect_matchdays,
    append_matchday_positions,
    compute_position_delta,
    POSICOES_CSV,
)

st.set_page_config(
    page_title="Gerador de Conteúdo BBI",
    page_icon="bbi.png",  # ← Seu favicon
    layout="wide",
    initial_sidebar_state="collapsed"
)

# ============================================================================
# CONFIGURAÇÕES GLOBAIS
# ============================================================================

TEMPLATE_DIR = "templates"

TEMPLATE_LABELS = {
    "premierleague.png": "Premier League",
    "ucl.png": "Champions League",
    "uel.png": "Europa League",
    "uecl.png": "Conference League",
    "facup.png": "FA Cup",
    "eflcup.png": "EFL Cup",
    "inglaterra.png": "Seleção Inglesa",
    "championship.png": "Championship",
    "leagueone.png": "League One",
    "leaguetwo.png": "League Two",
}

TEMPLATE_ORDER = [
    "premierleague.png",
    "ucl.png",
    "uel.png",
    "uecl.png",
    "facup.png",
    "eflcup.png",
    "inglaterra.png",
    "championship.png",
    "leagueone.png",
    "leaguetwo.png"
]

INGLES_UCL = ["Arsenal", "Manchester City", "Manchester United", "Aston Villa", "Liverpool"]
INGLES_UEL = ["Bournemouth", "Sunderland", "Crystal Palace"]
INGLES_UECL = ["Brighton"]

LIGA_DISPLAY_NAMES = {
    "premierleague": "Premier League",
    "championship":  "Championship",
    "leagueone":     "League One",
    "leaguetwo":     "League Two",
    "nationalleague":"National League",
}

@st.cache_data(ttl=300)  # Cache por 5 minutos
def carregar_tabela_github(liga: str):
    """
    Carrega tabela do GitHub com cache e fallback local
    
    Returns:
        (content: str, sha: str, source: str)
    """
    # Tentar carregar do GitHub primeiro
    try:
        if 'GITHUB_TOKEN' in st.secrets and 'GITHUB_REPO' in st.secrets:
            github = GitHubHandler(
                token=st.secrets['GITHUB_TOKEN'],
                repo=st.secrets['GITHUB_REPO']
            )
            content, sha = github.get_file(f"data/tabelas/{liga}.txt")
            if content:
                return content, sha, 'github'
    except Exception as e:
        print(f"Erro ao carregar do GitHub: {e}")
    
    # Fallback: arquivo local
    try:
        with open(f"data/tabelas/{liga}.txt", 'r', encoding='utf-8') as f:
            return f.read(), None, 'local'
    except Exception as e:
        return None, None, 'error'

def require_github_password(key_suffix: str) -> bool:
    """
    Bloqueia ações que gravam no GitHub (tabelas/histórico/posições) atrás de uma
    senha, já que o app fica publicamente acessível online. A senha fica em
    GITHUB_UPDATE_PASSWORD no secrets.toml. Uma vez confirmada, libera as
    publicações para o restante da sessão do navegador.

    Retorna True se a ação pode prosseguir.
    """
    senha_configurada = st.secrets.get('GITHUB_UPDATE_PASSWORD') if hasattr(st, 'secrets') else None
    if not senha_configurada:
        st.warning(
            "⚠️ Nenhuma senha configurada para publicar no GitHub "
            "(defina GITHUB_UPDATE_PASSWORD em .streamlit/secrets.toml)."
        )
        return True

    if st.session_state.get('github_unlocked'):
        return True

    senha_digitada = st.text_input(
        "🔒 Senha para publicar no GitHub",
        type="password",
        key=f"senha_github_{key_suffix}",
    )
    if senha_digitada:
        if senha_digitada == senha_configurada:
            st.session_state['github_unlocked'] = True
            st.rerun()
        else:
            st.error("❌ Senha incorreta.")
    return False

def carregar_escudos(template_path):
    template_name = os.path.basename(template_path).lower()
    
    if "inglaterra" in template_name:
        if os.path.exists("selecoes"):
            return sorted([f[:-4] for f in os.listdir("selecoes") if f.endswith(".png")])
        return []
    
    if "ucl" in template_name:
        ingleses_ucl = []
        if os.path.exists("escudos-pl"):
            todos_pl = [f[:-4] for f in os.listdir("escudos-pl") if f.endswith(".png")]
            ingleses_ucl = [nome for nome in INGLES_UCL if nome in todos_pl]
        
        europeus_ucl = []
        if os.path.exists("escudos-ucl"):
            europeus_ucl = sorted([f[:-4] for f in os.listdir("escudos-ucl") if f.endswith(".png")])
        
        return ingleses_ucl + europeus_ucl
    
    if "uel" in template_name:
        ingleses_uel = []
        if os.path.exists("escudos-pl"):
            todos_pl = [f[:-4] for f in os.listdir("escudos-pl") if f.endswith(".png")]
            ingleses_uel = [nome for nome in INGLES_UEL if nome in todos_pl]
        
        europeus_uel = []
        if os.path.exists("escudos-uel"):
            europeus_uel = sorted([f[:-4] for f in os.listdir("escudos-uel") if f.endswith(".png")])
        
        return ingleses_uel + europeus_uel
    
    if "uecl" in template_name:
        ingleses_uecl = []
        if os.path.exists("escudos-pl"):
            todos_pl = [f[:-4] for f in os.listdir("escudos-pl") if f.endswith(".png")]
            ingleses_uecl = [nome for nome in INGLES_UECL if nome in todos_pl]
        
        europeus_uecl = []
        if os.path.exists("escudos-uecl"):
            europeus_uecl = sorted([f[:-4] for f in os.listdir("escudos-uecl") if f.endswith(".png")])
        
        return ingleses_uecl + europeus_uecl
    
    if "premier" in template_name:
        if os.path.exists("escudos-pl"):
            return sorted([f[:-4] for f in os.listdir("escudos-pl") if f.endswith(".png")])
        return []
    
    if "championship" in template_name:
        if os.path.exists("escudos-ch"):
            return sorted([f[:-4] for f in os.listdir("escudos-ch") if f.endswith(".png")])
        return []
    
    if "leagueone" in template_name:
        if os.path.exists("escudos-l1"):
            return sorted([f[:-4] for f in os.listdir("escudos-l1") if f.endswith(".png")])
        return []
    
    if "leaguetwo" in template_name:
        if os.path.exists("escudos-l2"):
            return sorted([f[:-4] for f in os.listdir("escudos-l2") if f.endswith(".png")])
        return []
    
    if "eflcup" in template_name:
        leagues = ['escudos-pl', 'escudos-ch', 'escudos-l1', 'escudos-l2']
        times_total = []
        for div in leagues:
            if os.path.exists(div):
                times = sorted([f[:-4] for f in os.listdir(div) if f.endswith(".png")])
                times_total.extend(times)
        return times_total

    if "facup" in template_name:
        leagues = ['escudos-pl', 'escudos-ch', 'escudos-l1', 'escudos-l2', 'escudos-nl', 'escudos-nonleague']
        times_total = []
        for div in leagues:
            if os.path.exists(div):
                times = sorted([f[:-4] for f in os.listdir(div) if f.endswith(".png")])
                times_total.extend(times)
        return times_total
    
    return []


def obter_fontes_por_template(template_path):
    nome = os.path.splitext(os.path.basename(template_path))[0].lower()

    if "premier" in nome:
        return ("fontes/premierleague.ttf", "fontes/premierleague-bold.ttf")
    elif "championship" in nome or "efl" in nome or "league" in nome:
        return ("fontes/efl.otf", "fontes/efl-bold.otf")
    elif "facup" in nome:
        return ("fontes/facup.ttf", "fontes/facup-bold.ttf")
    elif "ucl" in nome:
        return ("fontes/ucl.ttf", "fontes/ucl-bold.ttf")
    elif "uel" in nome:
        return ("fontes/uel.ttf", "fontes/uel-bold.ttf")
    elif "inglaterra" in nome:
        return ("fontes/ing.ttf", "fontes/ing.ttf")
    else:
        return ("fontes/FontePlacar.ttf", "fontes/FontePlacar.ttf")


def redimensionar_escudo(filepath, target_size=(100, 100)):
    escudo = Image.open(filepath).convert("RGBA")
    escudo.thumbnail(target_size, Image.LANCZOS)

    canvas = Image.new("RGBA", target_size, (0, 0, 0, 0))
    pos_x = (target_size[0] - escudo.width) // 2
    pos_y = (target_size[1] - escudo.height) // 2
    canvas.paste(escudo, (pos_x, pos_y), escudo)

    return canvas



def obter_config_template(template_path):
    nome = os.path.splitext(os.path.basename(template_path))[0].lower()
    
    if "premier" in nome:
        h = 905
        return {
            "fonte_normal": "fontes/premierleague.otf",
            "fonte_bold": "fontes/premierleague-bold.otf",
            "tamanho_escudo": (67, 67),
            "pos_escudo_casa": (116, h),
            "pos_escudo_fora": (-183, h), # valor negativo será tratado como relativo ao width,
            "cor_texto": "#3b0643",
            "cor_texto_placar": "white",
            "cor_texto_times": "white",
            "alinhamento_nomes": "lados",  # mandante à esquerda, visitante à direita (como os marcadores)
            "pos_nome_casa": (190, h+18),  # x = margem esquerda
            "pos_nome_fora": (-190, h+18), # x negativo = margem da borda direita
            "pos_placar": h-2,
            "pos_marcadores_casa": (195, h+68),  # mesmo x do nome do time
            "pos_marcadores_fora": (-195, h+68), # x negativo = margem da borda direita
            "tamanho_nome": 28,
            "tamanho_placar": 56,
            "tamanho_marcadores": 25,
            "espaco_linha": 32,
        }
    # elif nome == "championship":
    #     # Escudos ficam fora do card (card sem "orelhas"); placar dividido dentro do card
    #     # Escudo maior (240x240) mantendo o mesmo centro de ancoragem (borda do card / linha do placar)
    #     return {
    #         "fonte_normal": "fontes/premierleague-bold.otf",
    #         "fonte_bold": "fontes/efl-placar.otf",
    #         "tamanho_escudo": (220, 220),
    #         "pos_escudo_casa": (160, 880),
    #         "pos_escudo_fora": (-380, 880),
    #         "cor_texto": "#ad994a",
    #         "cor_texto_placar": "#ad994a",
    #         "tamanho_placar": 220,
    #         "tamanho_marcadores": 16,
    #         "pos_placar": 1000,
    #         "placar_dividido": True,
    #         "pos_placar_split_x": (490, 590),
    #         "pos_marcadores_casa": (500, 1105),
    #         "pos_marcadores_fora": (-500, 1105),
    #         "espaco_linha": 20,
    #     }
    elif nome in ("championship", "leaguetwo", "eflcup"):
        # Escudos ficam dentro das "orelhas" do card; placar dividido pela linha central
        config = {
            "fonte_normal": "fontes/premierleague-bold.otf",
            "fonte_bold": "fontes/efl-placar.otf",
            "tamanho_escudo": (164, 164),
            "pos_escudo_casa": (350, 900),
            "pos_escudo_fora": (-515, 900),
            "cor_texto": "white",
            "cor_texto_placar": "white",
            "tamanho_placar": 164,
            "tamanho_marcadores": 16,
            "pos_placar": 990,
            "placar_dividido": True,
            "pos_placar_split_x": (248, 828),
            "pos_marcadores_casa": (525, 1100),
            "pos_marcadores_fora": (-525, 1100),
            "espaco_linha": 20,
        }
        return config
    elif nome == "leagueone":
            # Escudos ficam dentro das "orelhas" do card; placar dividido pela linha central
            config = {
                "fonte_normal": "fontes/premierleague-bold.otf",
                "fonte_bold": "fontes/efl-placar.otf",
                "tamanho_escudo": (164, 164),
                "pos_escudo_casa": (170, 900),
                "pos_escudo_fora": (-332, 900),
                "cor_texto": "white",
                "cor_texto_placar": "white",
                "tamanho_placar": 180,
                "tamanho_marcadores": 16,
                "pos_placar": 990,
                "placar_dividido": True,
                "pos_placar_split_x": (428, 658),
                "pos_marcadores_casa": (525, 1100),
                "pos_marcadores_fora": (-525, 1100),
                "espaco_linha": 20,
            }
            return config
    elif "championship" in nome or "efl" in nome or "league" in nome:
        h = 920
        return {
            "fonte_normal": "fontes/efl.otf",
            "fonte_bold": "fontes/efl-bold.otf",
            "tamanho_escudo": (50, 50),
            "pos_escudo_casa": (130, h),
            "pos_escudo_fora": (-180, h),
            "cor_texto": "#3241a1",
            "cor_texto_placar": "white",
            # Sem nomes de times na nova arte da EFL (pos_nome_* omitidos)
            "pos_placar": 923,
        }
    elif "facup" in nome:
        h = 914
        return {
            "fonte_normal": "fontes/facup.otf",
            "fonte_bold": "fontes/facup-bold.otf",
            "tamanho_escudo": (60, 60),
            "pos_escudo_casa": (121, h),
            "pos_escudo_fora": (-181, h),
            "cor_texto_times": "#383b38",
            "cor_texto": "white",
            "cor_texto_placar": "white",
            "pos_nome_casa": (336, h+18),  # Posição absoluta
            "pos_nome_fora": (742, h+18),
            "pos_placar": 920,
        }
    elif "ucl" in nome:
        h = 880
        return {
            "fonte_normal": "fontes/ucl.ttf",
            "fonte_bold": "fontes/ucl-bold.ttf",
            "tamanho_escudo": (120, 120),
            "pos_escudo_casa": (70, h),
            "pos_escudo_fora": (-180, h),
            "cor_texto": "white",
            "cor_texto_placar": "white",
            "pos_nome_casa": (317, h+45),  # Posição absoluta
            "pos_nome_fora": (758, h+45),
            "pos_placar": 915,
        }
    elif "uel" in nome or "uecl" in nome:
        h = 912
        return {
            "fonte_normal": "fontes/uel.ttf",
            "fonte_bold": "fontes/uel-bold.ttf",
            "tamanho_escudo": (60, 60),
            "pos_escudo_casa": (120, h),
            "pos_escudo_fora": (-180, h),
            "cor_texto": "white",
            "cor_texto_placar": "black",
            "pos_nome_casa": (335, h+15),  # Posição absoluta
            "pos_nome_fora": (743, h+15),  # Posição absoluta
            "pos_placar": 915,
        }
    elif "inglaterra" in nome:
        h = 915
        return {
            "fonte_normal": "fontes/ing.ttf",
            "fonte_bold": "fontes/ing.ttf",
            "tamanho_escudo": (60, 60),
            "pos_escudo_casa": (120, h),
            "pos_escudo_fora": (-180, h),
            "cor_texto": "#0c113c",
            "cor_texto_placar": "white",
            "pos_nome_casa": (330, h+17),  # Posição absoluta
            "pos_nome_fora": (760, h+17),
            "pos_placar": 920,
        }
    else:
        return {
            "fonte_normal": "fontes/facup.ttf",
            "fonte_bold": "fontes/facup-bold.ttf",
            "tamanho_escudo": (100, 100),
            "pos_escudo_casa": (50, h),
            "pos_escudo_fora": (-150, h),
            "cor_texto": "white",
            "cor_texto_placar": "white",
            "pos_nome_casa": (360, 870),  # Posição absoluta
            "pos_nome_fora": (-360, 870),
            "pos_placar": 915,
        }



def obter_escudo_path(team_name, template_path=None):
    """Busca o escudo em múltiplas pastas"""
    pastas = ["escudos-pl", "escudos-ch", "escudos-l1", "escudos-l2", 
              "escudos-ucl", "escudos-uel", "escudos-uecl", "selecoes", "escudos-nl", "escudos-nonleague"]
    
    for pasta in pastas:
        caminho = os.path.join(pasta, f"{team_name}.png")
        if os.path.exists(caminho):
            return caminho
    
    return None

_GRADIENT_CONFIG = {
    "premier":       {"color": (55, 0, 60),   "start": 0.4,  "intensity": 0.9},   # #37003c
    "championship":  {"color": (52, 42, 0),   "start": 0.55, "intensity": 0.95},  # #342a00
    "leagueone":     {"color": (23, 23, 23),  "start": 0.55, "intensity": 0.95},  # #171717
    "leaguetwo":     {"color": (75, 0, 16),   "start": 0.55, "intensity": 0.95},  # #4b0010
    "eflcup":        {"color": (28, 65, 35),  "start": 0.55, "intensity": 0.95},  # #1c4123
    "nationalleague": {"color": (0, 0, 0),    "start": 0.4,  "intensity": 0.9},   # a definir
    "efl":           {"color": (0, 0, 0),     "start": 0.4,  "intensity": 0.9},   # a definir
}

def apply_bottom_gradient(image: Image.Image, intensity: float = 0.9, color: tuple = (0, 0, 0), start: float = 0.4) -> Image.Image:
        """Cria o efeito de sombra na parte inferior para destacar o texto"""
        width, height = image.size
        gradient = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(gradient)
        start_y = int(height * start)
        for y in range(start_y, height):
            alpha = int(255 * intensity * ((y - start_y) / (height - start_y)))
            draw.line([(0, y), (width, y)], fill=(*color, alpha))
        return Image.alpha_composite(image, gradient)

def tratar_marcadores_fotmob(texto, time_proprio=None, time_adversario=None):
    """Converte "Fernandes16' (Pen)" -> "Fernandes 16' (pên)".
    Só altera se TODAS as linhas não vazias estiverem no formato do FotMob.
    Se time_proprio/time_adversario forem passados, troca o sobrenome pelo nome
    completo (data/jogadores.csv) quando achar; gols contra buscam primeiro no adversário."""
    import re
    from utils.jogadores import buscar_jogador
    gol = r"\d+(?:\+\d+)?'(?:\s*\((?:Pen|OG)\))?"
    padrao = re.compile(rf"^(\S.*?[^\s\d])({gol}(?:\s*,\s*{gol})*)$", re.IGNORECASE)
    tags = {"pen": "pên", "og": "GC"}
    linhas = [l.strip() for l in (texto or "").split("\n") if l.strip()]
    if not linhas:
        return texto
    saida = []
    for l in linhas:
        m = padrao.match(l)
        if not m:
            return texto
        nome, minutos = m.groups()
        minutos = re.sub(r"\s*\((Pen|OG)\)", lambda t: f" ({tags[t.group(1).lower()]})", minutos, flags=re.IGNORECASE)
        minutos = re.sub(r"\s*,\s*", ", ", minutos)
        if time_proprio or time_adversario:
            ordem = [time_proprio, time_adversario]
            if re.search(r"\(OG\)", m.group(2), re.IGNORECASE):
                ordem.reverse()
            nome = buscar_jogador(nome.strip(), [t for t in ordem if t]) or nome
        saida.append(f"{nome} {minutos}")
    return "\n".join(saida)


def desenhar_placar(template_path, escudo_casa, escudo_fora, placar_texto, marcadores_casa, marcadores_fora, background=None, alinhamento="Centro"):
    base = Image.open(template_path).convert("RGBA")

    # O template da Premier League é fornecido em alta resolução (2160px);
    # reduz para 1350px de altura para casar com as coordenadas de obter_config_template
    if "premier" in template_path.lower() and base.height > 1350:
        escala = 1350 / base.height
        base = base.resize((round(base.width * escala), 1350), Image.LANCZOS)

    if background:
        bg_raw = Image.open(background).convert("RGBA")
        scale_w = base.width / bg_raw.width
        scale_h = base.height / bg_raw.height
        scale = max(scale_w, scale_h)
        new_width = int(bg_raw.width * scale)
        new_height = int(bg_raw.height * scale)
        bg_resized = bg_raw.resize((new_width, new_height), Image.LANCZOS)

        # Ajusta o recorte baseado no alinhamento
        max_left = new_width - base.width
        if isinstance(alinhamento, (int, float)):
            left = int(max_left * alinhamento / 100)
        elif alinhamento == "Esquerda":
            left = 0
        elif alinhamento == "Direita":
            left = max_left
        else:  # Centro
            left = max_left // 2
        
        top = (new_height - base.height) // 2
        bg_cropped = bg_resized.crop((left, top, left + base.width, top + base.height))

        tpl = template_path.lower()
        gradient_cfg = next(
            (cfg for key, cfg in _GRADIENT_CONFIG.items() if key in tpl),
            None,
        )
        if gradient_cfg is not None:
            bg_cropped = apply_bottom_gradient(
                bg_cropped,
                intensity=gradient_cfg["intensity"],
                color=gradient_cfg["color"],
                start=gradient_cfg["start"],
            )

        final_img = Image.new("RGBA", bg_cropped.size, (0, 0, 0, 0))
        base_x = (bg_cropped.width - base.width) // 2
        base_y = (bg_cropped.height - base.height) // 2
        final_img.paste(bg_cropped, (0, 0))
        final_img.paste(base, (base_x, base_y), base)
        base = final_img

    # Configurações do template
    config = obter_config_template(template_path)
    path_lower = template_path.lower()

    if any(comp in path_lower for comp in ["uel", "uecl"]):
        fonte_normal = ImageFont.truetype(config["fonte_bold"], 28)
    else:
        fonte_normal = ImageFont.truetype(config["fonte_normal"], 32)
    fonte_bold = ImageFont.truetype(config["fonte_bold"], config.get("tamanho_placar", 48))
    fonte_pequena = ImageFont.truetype(config["fonte_normal"], config.get("tamanho_marcadores", 26))
    fonte_mais_pequena = ImageFont.truetype(config["fonte_normal"], 18)
    fonte_nome = (
        ImageFont.truetype(config["fonte_normal"], config["tamanho_nome"])
        if "tamanho_nome" in config else None
    )
    cor_texto = config["cor_texto"]
    cor_texto_placar = config["cor_texto_placar"]
    cor_marcadores = config.get("cor_marcadores", cor_texto)

    draw = ImageDraw.Draw(base)

    # Redimensionar escudos com proporção preservada
    escudo_home = redimensionar_escudo(obter_escudo_path(escudo_casa), config["tamanho_escudo"])
    escudo_away = redimensionar_escudo(obter_escudo_path(escudo_fora), config["tamanho_escudo"])

    # Posição dos escudos
    pos_escudo_casa = config["pos_escudo_casa"]
    pos_escudo_fora_raw = config["pos_escudo_fora"]
    pos_escudo_fora = (
        base.width + pos_escudo_fora_raw[0] if pos_escudo_fora_raw[0] < 0 else pos_escudo_fora_raw[0],
        pos_escudo_fora_raw[1]
    )

    base.paste(escudo_home, pos_escudo_casa, escudo_home)
    base.paste(escudo_away, pos_escudo_fora, escudo_away)
    europeu = any(comp in path_lower for comp in ["ucl", "uel", "uecl"])
    efl = any(comp in path_lower for comp in ["efl", "champ", "leagueone", "leaguetwo", "nationalleague"])
    ing = any(comp in path_lower for comp in ["inglaterra"])

    # 🏷️ Nomes dos times
    for nome, pos_key in [(escudo_casa, "pos_nome_casa"), (escudo_fora, "pos_nome_fora")]:
        pos = config.get(pos_key)
        if not pos:
            continue
        
        x, y = pos
        # Nomes de exibição definidos em config/team_display_names.json
        try:
            with open("config/team_display_names.json", "r", encoding="utf-8") as _f:
                _dn = json.load(_f)
            for _k in ["uecl", "ucl", "uel", "facup", "eflcup", "premierleague", "championship", "leagueone", "leaguetwo", "nationalleague"]:
                _alvo = "premier" if _k == "premierleague" else ("champ" if _k == "championship" else _k)
                if _alvo in path_lower:
                    nome = _dn.get(_k, {}).get(nome, nome)
                    break
        except Exception:
            pass
        if europeu and nome == "Nottingham Forest":
            nome = "Nott'm Forest"
        if europeu and nome == "Borussia Dortmund":
            nome = "Bor. Dortmund"
        if europeu and nome == "Manchester United":
            nome = "Manchester Utd"
        if "facup" in path_lower and nome == "Queens Park Rangers":
            nome = "QPR"
        if "premier" in path_lower and nome == "Tottenham Hotspur":
            nome = "Tottenham"
        if "premier" in path_lower and nome == "Manchester United":
            nome = "Manchester Utd"
        if "premier" in path_lower and nome == "Newcastle United":
            nome = "Newcastle Utd"
        if "premier" in path_lower and nome == "Nottingham Forest":
            nome = "Nott'm Forest"
        nome_maiusculo = nome.upper()

        # Decide a fonte (tamanho_nome no config tem prioridade)
        if fonte_nome is not None:
            fonte_usada = fonte_nome
        elif any(comp in path_lower for comp in ["ucl", "uel", "uecl"]):
            fonte_usada = fonte_normal
        else:
            fonte_usada = fonte_pequena

        w_text = fonte_usada.getbbox(nome_maiusculo)[2] - fonte_usada.getbbox(nome_maiusculo)[0]

        if config.get("alinhamento_nomes") == "lados":
            # Mandante alinhado à esquerda; visitante à direita (x negativo = margem direita)
            x_final = base.width + x - w_text if x < 0 else x
        else:
            # Centralizado na posição x
            x_final = x - w_text // 2

        # Desenha
        if ing:
            draw.text((x_final, y), nome_maiusculo, font=fonte_usada, fill=cor_texto)
        else:
            draw.text((x_final, y), nome_maiusculo, font=fonte_usada, fill=config.get("cor_texto_times", "white"))


    # Placar principal centralizado
    placar = placar_texto.split('(')[0].strip()

    # Remove espaços ao redor de hífens
    placar = re.sub(r'\s*-\s*', '-', placar)

    if config.get("placar_dividido") and '-' in placar:
        # Números separados nos dois lados da linha/escudo central do card
        # pos_placar_split_x guarda o centro de cada número (anchor "mm" centraliza nos dois eixos)
        placar_casa, placar_fora = placar.split('-', 1)
        x_placar_casa, x_placar_fora = config["pos_placar_split_x"]
        draw.text((x_placar_casa, config["pos_placar"]), placar_casa, font=fonte_bold, fill=cor_texto_placar, anchor="mm")
        draw.text((x_placar_fora, config["pos_placar"]), placar_fora, font=fonte_bold, fill=cor_texto_placar, anchor="mm")
    else:
        w_placar = fonte_bold.getbbox(placar)[2] - fonte_bold.getbbox(placar)[0]
        draw.text(((base.width - w_placar) // 2, config["pos_placar"]), placar, font=fonte_bold, fill=cor_texto_placar)

    # Agregado ou pênaltis (centralizado)
    # Posições do config têm prioridade sobre os padrões por competição
    # (x negativo em pos_marcadores_fora = margem da borda direita)
    pos_marc_casa = config.get("pos_marcadores_casa")
    pos_marc_fora = config.get("pos_marcadores_fora")

    # Nos cards de placar dividido (EFL Cup, Championship, League One, League Two)
    # o texto de agregado/pênaltis fica escondido atrás do escudo/placar central se
    # desenhado na posição padrão — em vez disso, ocupa o lugar onde os marcadores
    # ficariam e empurra os marcadores um pouco mais para baixo.
    agregado_abaixo_marcadores = bool(config.get("placar_dividido")) and pos_marc_casa is not None

    if '(' in placar_texto and ')' in placar_texto:
        conteudo = placar_texto.split('(')[1].replace(')', '').strip().lower()

        if "agr" in conteudo:
            label = "Agregado: "
            valor = conteudo.replace("agr.", "").replace("agr", "").strip()
        elif "pên" in conteudo:
            label = "Pênaltis: "
            valor = conteudo.replace("pên.", "").replace("pên", "").strip()
        elif "pen" in conteudo:
            label = "Pênaltis: "
            valor = conteudo.replace("pen.", "").replace("pen", "").strip()
        elif "pro" in conteudo:
            label = "Prorrogação"
            valor = ""
        else:
            label = ""
            valor = conteudo  # fallback

        agregado_texto = label + valor

        path_lower = template_path.lower()
        mais_pra_cima = any(comp in path_lower for comp in ["uel", "uecl", "efl", "championship", "leagueone", "leaguetwo", "nationalleague"])

        if agregado_abaixo_marcadores:
            y_agregado = pos_marc_casa[1]
            # Um pouco maior que a fonte dos marcadores, para se destacar como informação extra
            fonte_agregado = ImageFont.truetype(config["fonte_normal"], config.get("tamanho_marcadores", 26) + 4)
        else:
            y_agregado = 975 if mais_pra_cima else 985
            fonte_agregado = fonte_mais_pequena

        w_agr = fonte_agregado.getbbox(agregado_texto)[2] - fonte_agregado.getbbox(agregado_texto)[0]
        draw.text(((base.width - w_agr) // 2, y_agregado), agregado_texto, font=fonte_agregado, fill=cor_texto)

    # 🟩 Marcadores
    espaco_linha = config.get("espaco_linha", 34)

    tem_agregado = (
        '(' in placar_texto and ')' in placar_texto and
        any(x in placar_texto.split('(')[1].replace(')', '').strip().lower() for x in ["agr", "pên", "pen", "pro"])
    )
    if tem_agregado:
        offset_agregado = 36 if agregado_abaixo_marcadores else 15
    else:
        offset_agregado = 0

    if europeu:
        y_base = 1000 + offset_agregado
    elif efl:
        y_base = 980 + offset_agregado
    else:
        y_base = 990 + offset_agregado

    margem_padrao = 140 if europeu else 200
    maiusculas = europeu or ing or config.get("placar_dividido")

    y_casa = pos_marc_casa[1] + offset_agregado if pos_marc_casa else y_base
    y_fora = pos_marc_fora[1] + offset_agregado if pos_marc_fora else y_base

    # Nos cards de placar dividido, os marcadores ficam ancorados na borda interna
    # (voltada para o centro) do próprio escudo: mandante alinhado à direita,
    # visitante alinhado à esquerda — o oposto do padrão usado nos demais templates.
    if config.get("placar_dividido"):
        badge_w = config["tamanho_escudo"][0]
        if pos_marc_casa:
            x_casa_fim = pos_marc_casa[0]
        else:
            x_casa_fim = pos_escudo_casa[0] + badge_w
        if pos_marc_fora:
            x_fora_inicio = base.width + pos_marc_fora[0] if pos_marc_fora[0] < 0 else pos_marc_fora[0]
        else:
            x_fora_inicio = pos_escudo_fora[0]

        # Mandante (alinhamento à direita)
        for i, linha in enumerate(marcadores_casa.split('\n')):
            if maiusculas:
                linha = linha.upper()
            w_linha = fonte_pequena.getbbox(linha)[2] - fonte_pequena.getbbox(linha)[0]
            draw.text((x_casa_fim - w_linha, y_casa + i * espaco_linha), linha, font=fonte_pequena, fill=cor_marcadores)

        # Visitante (alinhamento à esquerda)
        for i, linha in enumerate(marcadores_fora.split('\n')):
            if maiusculas:
                linha = linha.upper()
            draw.text((x_fora_inicio, y_fora + i * espaco_linha), linha, font=fonte_pequena, fill=cor_marcadores)
    else:
        x_casa = pos_marc_casa[0] if pos_marc_casa else margem_padrao
        margem_fora = -pos_marc_fora[0] if pos_marc_fora else margem_padrao

        # Casa (alinhamento à esquerda)
        for i, linha in enumerate(marcadores_casa.split('\n')):
            if maiusculas:
                linha = linha.upper()
            draw.text((x_casa, y_casa + i * espaco_linha), linha, font=fonte_pequena, fill=cor_marcadores)

        # Visitante (alinhado à direita)
        for i, linha in enumerate(marcadores_fora.split('\n')):
            if maiusculas:
                linha = linha.upper()
            w_linha = fonte_pequena.getbbox(linha)[2] - fonte_pequena.getbbox(linha)[0]
            draw.text((base.width - margem_fora - w_linha, y_fora + i * espaco_linha), linha, font=fonte_pequena, fill=cor_marcadores)

    return base


# ============================================================================
# UTILITÁRIO: HISTÓRICO LOCAL
# ============================================================================

def is_already_in_historico(home_team: str, away_team: str, liga_str: str,
                             match_date: str = None) -> bool:
    """Returns True if (home_team, away_team, liga_str, temporada) exists in
    data/historico.csv, where temporada is derived from match_date.

    Fixture pairings repeat from one season to the next, so the check must be
    scoped to the current season (the 'temporada' column) — otherwise a
    new-season result gets treated as a duplicate of the same fixture played
    the previous year.
    """
    path = "data/historico.csv"
    if not os.path.exists(path):
        return False

    ref = datetime.strptime(match_date, '%Y-%m-%d') if match_date else datetime.now()
    temporada_atual = _season_label(ref)

    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            if (row.get('casa') == home_team and
                    row.get('fora') == away_team and
                    row.get('liga') == liga_str and
                    row.get('temporada') == temporada_atual):
                return True
    return False


def _pull_remote_data(paths: list) -> Optional[str]:
    """Baixa do GitHub as versões mais recentes dos arquivos e sobrescreve as
    cópias locais. Evita que um clone local desatualizado (sem resultados já
    commitados) seja enviado de volta e apague linhas do remoto.
    Retorna None em sucesso (ou se não há credenciais) e uma mensagem de erro
    caso contrário — nesse caso o chamador deve abortar a publicação."""
    if 'GITHUB_TOKEN' not in st.secrets or 'GITHUB_REPO' not in st.secrets:
        return None
    gh = GitHubHandler(token=st.secrets['GITHUB_TOKEN'], repo=st.secrets['GITHUB_REPO'])
    fetched = {}
    for path in paths:
        content, _sha = gh.get_file(path)
        if content is None:
            return f"Não foi possível baixar {path} do GitHub."
        fetched[path] = content
    for path, content in fetched.items():
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(content)
    return None


def _append_to_historico(resultados: list, data_rodada, liga_str: str) -> dict:
    """
    Adiciona resultados finalizados a data/historico.csv.
    - Ignora partidas com mesmo placar já registrado na mesma temporada.
    - Detecta conflito quando (casa, fora, liga, temporada) existe com placar diferente.
    Retorna {'added': int, 'conflicts': list}.

    O confronto (casa, fora, liga) se repete de uma temporada para outra, então a
    checagem de duplicidade/conflito compara também a coluna 'temporada' — do
    contrário um resultado novo é tratado como conflito com o mesmo confronto
    disputado na temporada anterior.
    """
    data_str = (data_rodada.strftime('%Y-%m-%d')
                if hasattr(data_rodada, 'strftime') else str(data_rodada))

    # Ler pares já registrados: (casa, fora, liga, temporada) → placar
    existing = {}
    historico_path = "data/historico.csv"
    if os.path.exists(historico_path):
        with open(historico_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                existing[(row['casa'], row['fora'], row['liga'],
                          row.get('temporada', ''))] = row['placar']

    new_rows = []
    conflicts = []
    for r in resultados:
        if r.get('status') not in ('normal', 'penalties', 'extra_time'):
            continue
        new_score = f"{r['home_score']}-{r['away_score']}"
        row_date = r.get('data', data_str)
        temporada = _season_label(datetime.strptime(row_date, '%Y-%m-%d'))
        key = (r['home_team'], r['away_team'], liga_str, temporada)
        if key in existing:
            if existing[key] != new_score:
                conflicts.append({
                    'home_team': r['home_team'],
                    'away_team': r['away_team'],
                    'liga': liga_str,
                    'old_score': existing[key],
                    'new_score': new_score,
                    'date_str': row_date,
                })
            # same score → skip silently
            continue
        new_rows.append([r['home_team'], new_score, r['away_team'], row_date, liga_str, temporada])
        existing[key] = new_score  # evita duplicatas dentro do mesmo lote

    if new_rows:
        with open(historico_path, 'a', newline='', encoding='utf-8') as f:
            csv.writer(f).writerows(new_rows)
        try:
            rebuild_for_liga(liga_str)
        except Exception:
            pass
    return {'added': len(new_rows), 'conflicts': conflicts}


def _rebuild_tabela_liga(liga_key: str, liga_str: str) -> Optional[str]:
    """Reconstrói do zero a tabela de uma liga (data/tabelas/<liga_key>.txt) a
    partir de data/historico.csv: zera as estatísticas de todos os times já
    presentes na tabela atual e reaplica todos os resultados da temporada
    vigente. Usado para que uma correção de placar em historico.csv (empate
    errado corrigido depois, por exemplo) se reflita na tabela — do contrário
    a tabela fica presa no resultado antigo mesmo após o historico.csv ser
    corrigido.

    Retorna o novo texto da tabela (já salvo em disco), ou None se a tabela
    da liga não existir localmente.
    """
    tabela_path = f"data/tabelas/{liga_key}.txt"
    if not os.path.exists(tabela_path):
        return None

    with open(tabela_path, 'r', encoding='utf-8') as f:
        processor = TableProcessor()
        processor.load_from_text(f.read())

    for team in processor.teams:
        team.games = team.wins = team.draws = team.losses = 0
        team.goals_for = team.goals_against = team.goal_difference = team.points = 0

    temporada_atual = _season_label(datetime.now())
    resultados = []
    with open("data/historico.csv", 'r', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            if row['liga'] != liga_str or row.get('temporada') != temporada_atual:
                continue
            try:
                home_score, away_score = (int(x) for x in row['placar'].split('-'))
            except ValueError:
                continue
            resultados.append({
                'home_team': row['casa'],
                'away_team': row['fora'],
                'home_score': home_score,
                'away_score': away_score,
                'status': 'normal',
            })

    processor.update_with_multiple_results(resultados)
    processor.sort_table()
    novo_texto = processor.to_text()

    with open(tabela_path, 'w', encoding='utf-8') as f:
        f.write(novo_texto)

    return novo_texto


def _update_historico_row(home_team: str, away_team: str, liga_str: str,
                          new_score: str, new_date_str: str):
    """Sobrescreve o placar (e data/temporada) de uma linha existente em historico.csv,
    restrito à mesma temporada da linha original (a correção de um placar não deve
    saltar para o confronto equivalente de outra temporada), e reconstrói a tabela
    da liga a partir do historico.csv corrigido."""
    path = "data/historico.csv"
    temporada_nova = _season_label(datetime.strptime(new_date_str, '%Y-%m-%d'))
    rows = []
    fieldnames = None
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        for row in reader:
            if (row['casa'] == home_team and row['fora'] == away_team
                    and row['liga'] == liga_str
                    and row.get('temporada') == temporada_nova):
                row['placar'] = new_score
                row['data'] = new_date_str
                row['temporada'] = temporada_nova
            rows.append(row)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    try:
        rebuild_for_liga(liga_str)
    except Exception:
        pass
    liga_key = {v: k for k, v in LIGA_DISPLAY_NAMES.items()}.get(liga_str)
    if liga_key:
        try:
            _rebuild_tabela_liga(liga_key, liga_str)
        except Exception:
            pass


# ============================================================================
# FUNÇÕES DE SNAPSHOT / POSIÇÕES
# ============================================================================

# Position history logic lives in utils/position_history.py.
# POSICOES_CSV and compute_position_delta are imported from there.


# ============================================================================
# FUNÇÕES DO MODO TABELA
# ============================================================================

def render_table_mode():
    """Renderiza o modo de geração de tabela com resultados"""
    st.header("📊 Gerar Tabela com Resultados")
    
    # Seleção da liga
    ligas_disponiveis = {
        "Premier League": "premierleague",
        "Championship": "championship",
        "League One": "leagueone",
        "League Two": "leaguetwo",
        "National League": "nationalleague"
    }
    
    liga_selecionada = st.selectbox(
        "Escolha a Liga",
        list(ligas_disponiveis.keys())
    )
    
    liga_key = ligas_disponiveis[liga_selecionada]
    
    st.divider()
    
    # Seção de resultados
    st.subheader("⚽ Inserir Resultados")
    
    col1, col2 = st.columns([3, 1])
    
    with col1:
        resultados_texto = st.text_area(
            "Cole os resultados (um por linha)",
            placeholder="POR 1-0 SOU\nCOV 2-1 WAT\nHUL 0-0 NOR",
            height=150,
            help="Formato: ABV 1-0 XYZ (abreviação de 3 letras, espaço, placar, espaço, abreviação)"
        )
    
    with col2:
        tipo_rodada = st.radio(
            "Tipo",
            ["Rodada", "Jogos Atrasados"]
        )
        
        if tipo_rodada == "Rodada":
            try:
                # Carregar tabela para pegar número de jogos
                tabela_content, _, _ = carregar_tabela_github(liga_key)
                
                if tabela_content:
                    processor = TableProcessor()
                    processor.load_from_text(tabela_content)
                    
                    # Pegar time com mais jogos
                    max_jogos = max(team.games for team in processor.teams)
                    rodada_sugerida = max_jogos + 1
                else:
                    rodada_sugerida = 1
            except:
                rodada_sugerida = 1
            
            numero_rodada = st.number_input(
                "Nº Rodada",
                min_value=1,
                max_value=50,
                value=rodada_sugerida,  # ← Valor calculado automaticamente
                help=f"Rodada sugerida baseada na tabela atual: {rodada_sugerida}"
            )
        else:
            numero_rodada = None

        data_rodada = st.date_input(
            "Data da Rodada",
            value=date.today(),
            help="Data usada para registrar os resultados no histórico de estatísticas"
        )

    # Botão de processar
    if st.button("🔄 Processar Resultados", type="primary"):
        if not resultados_texto.strip():
            st.error("❌ Por favor, insira pelo menos um resultado!")
            return
        
        # Parse dos resultados com suporte a prefixo de data (-N, +N ou N dias)
        parser = ResultsParser()
        _prefix_re = re.compile(r'^([+-]?\d+)\s+')
        resultados = []
        for _line in resultados_texto.strip().split('\n'):
            _line = _line.strip()
            if not _line:
                continue
            _m = _prefix_re.match(_line)
            if _m:
                _days_offset = int(_m.group(1))
                _resolved_date = data_rodada + timedelta(days=_days_offset)
                _clean_line = _line[_m.end():]
            else:
                _resolved_date = data_rodada
                _clean_line = _line
            _result = parser.parse_single_result(_clean_line)
            if _result:
                _result['data'] = _resolved_date.strftime('%Y-%m-%d')
                resultados.append(_result)

        if not resultados:
            st.error("❌ Nenhum resultado válido encontrado! Verifique o formato.")
            return
        
        # Mostrar resultados parseados
        st.success(f"✅ {len(resultados)} resultado(s) processado(s)!")
        
        with st.expander("Ver resultados parseados"):
            for r in resultados:
                status = r.get('status', 'normal')
                _date_label = ""
                if 'data' in r:
                    from datetime import date as _date_cls
                    _d = _date_cls.fromisoformat(r['data'])
                    _date_label = f" — {_d.strftime('%d/%m')}"

                if status == 'normal':
                    st.write(f"**{r['home_team']}** {r['home_score']}-{r['away_score']} **{r['away_team']}**{_date_label}")
                elif status == 'penalties':
                    st.write(f"**{r['home_team']}** {r['home_score']}-{r['away_score']} **{r['away_team']}** (Pênaltis: {r['pen_home']}-{r['pen_away']}) 🥅{_date_label}")
                elif status == 'extra_time':
                    st.write(f"**{r['home_team']}** {r['home_score']}-{r['away_score']} **{r['away_team']}** (Prorrogação) ⏱️{_date_label}")
                elif status == 'future':
                    st.write(f"**{r['home_team']}** vs **{r['away_team']}** - ⏰ *Jogo futuro*{_date_label}")
                elif status == 'vs':
                    st.write(f"**{r['home_team']}** vs. **{r['away_team']}** - 🆚 *Jogo a realizar*{_date_label}")
                elif status == 'postponed':
                    st.write(f"**{r['home_team']}** vs **{r['away_team']}** - 🔄 *Adiado*{_date_label}")
                elif status == 'abandoned':
                    st.write(f"**{r['home_team']}** vs **{r['away_team']}** - ⚠️ *Abandonado*{_date_label}")
        # Salvar na sessão
        st.session_state['resultados_parseados'] = resultados
        st.session_state['tipo_rodada'] = tipo_rodada
        st.session_state['numero_rodada'] = numero_rodada
        st.session_state['liga_selecionada'] = liga_key
        st.session_state['data_rodada'] = data_rodada
        
        # Limpar imagens anteriores
        if 'imagem_rodada_gerada' in st.session_state:
            del st.session_state['imagem_rodada_gerada']
        if 'imagem_tabela_gerada' in st.session_state:
            del st.session_state['imagem_tabela_gerada']
        if 'table_data_atual' in st.session_state:
            del st.session_state['table_data_atual']

        # Step 2 — pre-compute table so mathematical situations are available
        # immediately after "Processar Resultados" without needing "Gerar Tabela"
        try:
            _td = compute_updated_table(liga_key, resultados)
            st.session_state['table_data_atual'] = _td
        except Exception:
            pass  # silently skip if table file is unavailable

        # Step 3 — pre-fill confirmation checkboxes with confirmed statuses.
        # Apenas a National League ainda usa confirmação manual de classificação;
        # Premier League usa template com zonas fixas (baked_template), e
        # Championship/League One/League Two usam templates novos que não
        # precisam mais de confirmação de campeão/promoção/rebaixamento.
        if liga_key == 'nationalleague':
            # Reset the champion key first so stale True values from a previous batch don't persist
            st.session_state['nl_1_champion'] = False
            if 'table_data_atual' in st.session_state:
                try:
                    compute_mathematical_prefill(liga_key, st.session_state['table_data_atual'])
                except Exception:
                    pass

    # ========================================================================
    # SE RESULTADOS FORAM PROCESSADOS, MOSTRAR OPÇÕES
    # ========================================================================
    if 'resultados_parseados' in st.session_state:
        st.divider()
        st.subheader("📋 Configurar Tabela")
        
        # Configurações específicas por liga
        if st.session_state['liga_selecionada'] == "premierleague":
            # A tabela da Premier League usa um template com cabeçalho, números
            # de posição e zonas (UCL/UEL/UECL/rebaixamento) fixos no próprio PNG.
            # Não há mais confirmação de classificação a definir aqui.
            st.info("ℹ️ A tabela da Premier League usa zonas fixas do template — "
                    "não é necessário confirmar classificações.")
        elif st.session_state['liga_selecionada'] in ("championship", "leagueone", "leaguetwo"):
            st.info("ℹ️ Esta tabela usa zonas fixas do template — "
                    "não é necessário confirmar classificações.")
        else:
            render_standard_league_table_options(st.session_state['liga_selecionada'])
        
        st.divider()
        
        # ====================================================================
        # BOTÕES DE GERAR IMAGENS
        # ====================================================================
        st.subheader("🖼️ Gerar Imagens")
        
        col1, col2 = st.columns(2)
        
        with col1:
            if st.button("📸 Gerar Imagem da Rodada", type="primary", width='stretch'):
                generator = ImageGenerator()
                try:
                    generator = ImageGenerator()
                    
                    img = generator.generate_results_image(
                        league=st.session_state['liga_selecionada'],
                        results=st.session_state['resultados_parseados'],
                        round_number=st.session_state.get('numero_rodada'),
                        is_postponed=st.session_state['tipo_rodada'] == "Jogos Atrasados"
                    )
                    
                    # Salvar na sessão
                    st.session_state['imagem_rodada_gerada'] = img
                    st.success("✅ Imagem da rodada gerada com sucesso!")
                    
                except Exception as e:
                    st.error(f"❌ Erro ao gerar imagem: {str(e)}")
        
        with col2:
            if st.button("📊 Gerar Imagem da Tabela", type="primary", width='stretch'):
                try:
                    table_data = compute_updated_table(
                        st.session_state['liga_selecionada'],
                        st.session_state['resultados_parseados']
                    )

                    # Coletar confirmações
                    confirmations = collect_confirmations(st.session_state['liga_selecionada'])

                    # Gerar imagem
                    generator = ImageGenerator()
                    img = generator.generate_table_image(
                        league=st.session_state['liga_selecionada'],
                        table_data=table_data,
                        confirmations=confirmations,
                        table_mode=st.session_state.get('table_mode'),
                        round_number=st.session_state.get('numero_rodada')
                    )
                    
                    # ================================================================
                    # VALIDAÇÃO DA TABELA (ANTES DE SALVAR)
                    # ================================================================
                    validator = TableValidator()

                    has_divergences = False 
                    
                    # 1. Verificar times repetidos
                    num_teams = len(table_data)  # Usar o número de times da tabela
                    is_valid, warnings = validator.validate_results(
                        st.session_state['resultados_parseados'],
                        num_teams
                    )
                    
                    if warnings:
                        for warning in warnings:
                            st.warning(warning)
                    
                    # 2. Comparar com tabela oficial
                    with st.spinner("🔍 Validando tabela com fonte oficial..."):
                        official_table = validator.fetch_official_table(st.session_state['liga_selecionada'])

                    if official_table is not None and not official_table.empty:
                        divergencias = validator.compare_tables(table_data, official_table)
                        
                        if divergencias.empty:
                            st.success("✅ Tabela validada! Nenhuma divergência encontrada.")
                            has_divergences = False
                        else:
                            st.error("❌ Divergências encontradas com a fonte oficial:")
                            has_divergences = True
                            
                            # Mostrar divergências em formato tabela
                            colunas_exibir = ['Time', 'J_calculado', 'J_oficial', 'Pts_calculado', 'Pts_oficial', 
                                            'SG_calculado', 'SG_oficial']
                            
                            # Só mostrar colunas que existem
                            colunas_exibir = [col for col in colunas_exibir if col in divergencias.columns]
                            
                            st.dataframe(divergencias[colunas_exibir], width='stretch')
                    else:
                        st.info("ℹ️ Não foi possível buscar a tabela oficial para validação (verifique sua conexão).")
                        has_divergences = False
                    
                    # ================================================================
                    # Salvar na sessão
                    st.session_state['imagem_tabela_gerada'] = img
                    # tabela_processada already set by compute_updated_table
                    st.session_state['table_data_atual'] = table_data
                    
                    if not has_divergences or official_table is None:
                        st.success("✅ Imagem da tabela gerada com sucesso!")
                    
                except Exception as e:
                    st.error(f"❌ Erro ao gerar tabela: {str(e)}")
        
        # ====================================================================
        # MOSTRAR IMAGENS GERADAS
        # ====================================================================
        if 'imagem_rodada_gerada' in st.session_state or 'imagem_tabela_gerada' in st.session_state:
            st.divider()
            st.subheader("📷 Preview das Imagens")
            
            col1, col2 = st.columns(2)
            
            with col1:
                if 'imagem_rodada_gerada' in st.session_state:
                    st.image(st.session_state['imagem_rodada_gerada'], caption="Imagem da Rodada")
                    
                    # Salvar e oferecer download
                    img_rgb = st.session_state['imagem_rodada_gerada'].convert("RGB")
                    img_rgb.save("rodada.png", format="PNG")
                    
                    with open("rodada.png", "rb") as f:
                        rodada_num = st.session_state.get('numero_rodada')
                        tipo_rodada_atual = st.session_state.get('tipo_rodada', 'Rodada')

                        # MAPEAR PREFIXOS
                        prefixos = {
                            'premierleague': 'PL',
                            'championship': 'CH',
                            'leagueone': 'L1',
                            'leaguetwo': 'L2',
                            'nationalleague': 'NL'
                        }

                        liga_key = st.session_state['liga_selecionada']
                        prefixo = prefixos.get(liga_key, 'XX')
                        rodada_seg = "AD" if tipo_rodada_atual == "Jogos Atrasados" else f"M{rodada_num}"

                        st.download_button(
                            "📥 Baixar Imagem da Rodada",
                            f,
                            file_name=f"{prefixo}-{rodada_seg}-R.png",
                            width='stretch'
                        )
            
            with col2:
                if 'imagem_tabela_gerada' in st.session_state:
                    st.image(st.session_state['imagem_tabela_gerada'], caption="Imagem da Tabela")
                    
                    # Salvar como PNG
                    st.session_state['imagem_tabela_gerada'].save("tabela.png", format="PNG")
                    
                    with open("tabela.png", "rb") as f:
                        rodada_num = st.session_state.get('numero_rodada')
                        tipo_rodada_atual = st.session_state.get('tipo_rodada', 'Rodada')

                        # MAPEAR PREFIXOS
                        prefixos = {
                            'premierleague': 'PL',
                            'championship': 'CH',
                            'leagueone': 'L1',
                            'leaguetwo': 'L2',
                            'nationalleague': 'NL'
                        }

                        liga_key = st.session_state['liga_selecionada']
                        prefixo = prefixos.get(liga_key, 'XX')
                        rodada_seg = "AD" if tipo_rodada_atual == "Jogos Atrasados" else f"M{rodada_num}"

                        st.download_button(
                            "📥 Baixar Tabela",
                            f,
                            file_name=f"{prefixo}-{rodada_seg}-T.png",
                            width='stretch'
                        )
            
            # ================================================================
            # BOTÃO ÚNICO: FECHAR RODADA + ATUALIZAR GITHUB
            # ================================================================
            st.divider()

            _pode_publicar_tabela = require_github_password("tabela")

            if st.button(
                "☁️ Atualizar Tabelas e Histórico no GitHub",
                type="primary",
                width='stretch',
                disabled=not _pode_publicar_tabela,
            ):
                if 'tabela_processada' not in st.session_state:
                    st.error("❌ Gere a tabela primeiro!")
                elif 'GITHUB_TOKEN' not in st.secrets or 'GITHUB_REPO' not in st.secrets:
                    st.error("❌ Configure GITHUB_TOKEN e GITHUB_REPO em .streamlit/secrets.toml")
                else:
                    _liga_key_uni = st.session_state.get('liga_selecionada')
                    _liga_str_uni = LIGA_DISPLAY_NAMES.get(_liga_key_uni, _liga_key_uni)
                    rodada_info = st.session_state.get('numero_rodada', 'atrasados')
                    num_resultados = len(st.session_state['resultados_parseados'])
                    liga_nome = _liga_key_uni.upper()
                    commit_msg = f"[{liga_nome}] Rodada {rodada_info} - {num_resultados} jogo(s)"

                    _summary = []
                    _errors = []

                    with st.spinner("Processando..."):

                        # ── PASSO 0: Sincronizar arquivos locais com o GitHub ────────
                        _sync_err = _pull_remote_data(["data/historico.csv", "data/posicoes.csv"])
                        if _sync_err:
                            st.error(f"❌ {_sync_err} Nada foi publicado.")
                            st.stop()

                        # ── PASSO 1: Salvar histórico local ──────────────────────────
                        # Must run BEFORE fechar rodada so that detect_matchdays
                        # sees the new results when computing the current matchday.
                        hist_result = _append_to_historico(
                            st.session_state['resultados_parseados'],
                            st.session_state.get('data_rodada', date.today()),
                            _liga_str_uni
                        )
                        n_hist = hist_result['added']
                        if hist_result['conflicts']:
                            st.session_state['historico_conflitos'] = hist_result['conflicts']
                            st.session_state['historico_conflitos_liga'] = _liga_key_uni
                            st.warning(f"⚠️ {len(hist_result['conflicts'])} resultado(s) com placar diferente do registrado. Verifique abaixo.")

                        # ── PASSO 2: Fechar rodada (posicoes.csv local) ──────────────
                        _current_md = None
                        _data_fim_uni = None
                        _added_pos = 0
                        try:
                            from datetime import date as _date_cls
                            _today = _date_cls.today()
                            _md_map = detect_matchdays(_liga_str_uni)
                            if not _md_map:
                                _errors.append("Nenhum dado histórico encontrado para fechar rodada.")
                            else:
                                for _md_num in sorted(_md_map.keys(), reverse=True):
                                    _last_date = max(
                                        _date_cls.fromisoformat(d)
                                        for d in _md_map[_md_num]
                                    )
                                    if _last_date <= _today:
                                        _current_md = _md_num
                                        _data_fim_uni = _last_date.strftime("%Y-%m-%d")
                                        break
                                if _current_md is None:
                                    _errors.append("Nenhum matchday passado encontrado para registrar.")
                                elif 'table_data_atual' not in st.session_state:
                                    _errors.append("Gere a imagem da tabela antes de atualizar.")
                                else:
                                    _positions_uni = {
                                        team['name']: team['position']
                                        for team in st.session_state['table_data_atual']
                                    }
                                    _added_pos = append_matchday_positions(
                                        _liga_str_uni,
                                        _positions_uni,
                                        _data_fim_uni,
                                    )
                                    _summary.append(
                                        f"Rodada fechada ({_added_pos} times, data fim: {_data_fim_uni})"
                                    )
                        except Exception as _e_pos:
                            _errors.append(f"Erro ao fechar rodada: {_e_pos}")

                        # ── PASSO 3: Push para GitHub (commit único) ─────────────────
                        try:
                            github = GitHubHandler(
                                token=st.secrets['GITHUB_TOKEN'],
                                repo=st.secrets['GITHUB_REPO']
                            )

                            _gh_msg = (
                                f"{_liga_str_uni} — ({_data_fim_uni})"
                                if _current_md else commit_msg
                            )

                            tabela_path_uni = f"data/tabelas/{_liga_key_uni}.txt"
                            with open(tabela_path_uni, 'w', encoding='utf-8') as _ft:
                                _ft.write(st.session_state['tabela_processada'])

                            with open(tabela_path_uni, 'r', encoding='utf-8') as _ft:
                                _tab_content = _ft.read()
                            with open("data/historico.csv", 'r', encoding='utf-8') as _fh:
                                _hist_content = _fh.read()
                            with open("data/posicoes.csv", 'r', encoding='utf-8') as _fp:
                                _pos_content = _fp.read()

                            _ok_multi = github.update_files(
                                files=[
                                    {"path": tabela_path_uni,
                                     "content": _tab_content},
                                    {"path": "data/historico.csv", "content": _hist_content},
                                    {"path": "data/posicoes.csv", "content": _pos_content},
                                ],
                                message=_gh_msg,
                            )
                            if _ok_multi:
                                _summary.append(f"Tabela, historico.csv e posicoes.csv enviados ({n_hist} novo(s))")
                                try:
                                    rebuild_for_liga(_liga_str_uni)
                                    _summary.append("estatísticas atualizadas")
                                except Exception:
                                    pass
                            else:
                                _errors.append("Falha ao enviar arquivos para o GitHub.")

                            carregar_tabela_github.clear()

                        except Exception as _e_gh:
                            _errors.append(f"Erro de conexão com GitHub: {_e_gh}")

                    for _err in _errors:
                        st.error(f"❌ {_err}")
                    if _summary:
                        st.success("✅ " + " · ".join(_summary))
                        st.balloons()

    # Conflict resolution — persists across reruns via session_state
    if st.session_state.get('historico_conflitos'):
        st.divider()
        st.subheader("⚠️ Resultados com placar diferente do registrado")
        _pode_publicar_conflito = require_github_password("conflito")
        remaining = []
        for conflict in st.session_state['historico_conflitos']:
            col1, col2, col3 = st.columns([4, 1, 1])
            col1.write(
                f"**{conflict['home_team']} vs {conflict['away_team']}** "
                f"({conflict['liga']})  \n"
                f"Registrado: `{conflict['old_score']}` → Novo: `{conflict['new_score']}`"
            )
            key_base = f"conf_{conflict['home_team']}_{conflict['away_team']}"
            if col2.button("✅ Atualizar", key=f"{key_base}_sim", disabled=not _pode_publicar_conflito):
                _update_historico_row(
                    conflict['home_team'], conflict['away_team'],
                    conflict['liga'], conflict['new_score'], conflict['date_str']
                )
                try:
                    github = GitHubHandler(st.secrets['GITHUB_TOKEN'], st.secrets['GITHUB_REPO'])
                    files_to_sync = [{"path": "data/historico.csv"}]
                    liga_key = {v: k for k, v in LIGA_DISPLAY_NAMES.items()}.get(conflict['liga'])
                    tabela_path = f"data/tabelas/{liga_key}.txt" if liga_key else None
                    if tabela_path and os.path.exists(tabela_path):
                        files_to_sync.append({"path": tabela_path})

                    commit_msg = f"[CORRECAO] {conflict['home_team']} {conflict['new_score']} {conflict['away_team']}"
                    for entry in files_to_sync:
                        with open(entry["path"], 'r', encoding='utf-8') as f:
                            entry["content"] = f.read()
                    github.update_files(files=files_to_sync, message=commit_msg)
                    st.success(f"✅ Placar atualizado para {conflict['new_score']} (histórico e tabela sincronizados).")
                except Exception as e:
                    st.warning(f"Arquivos atualizados localmente, mas não foi possível sincronizar: {e}")
            elif col3.button("❌ Ignorar", key=f"{key_base}_nao"):
                pass  # drop from remaining
            else:
                remaining.append(conflict)
        st.session_state['historico_conflitos'] = remaining


def compute_updated_table(liga_key: str, resultados: list) -> list:
    """
    Loads the standings for liga_key, filters out results already in historico,
    applies the remaining results, sorts the table, and returns a list of team dicts.
    As a side effect also stores st.session_state['tabela_processada'].
    """
    processor = TableProcessor()
    tabela_path = f"data/tabelas/{liga_key}.txt"
    with open(tabela_path, 'r', encoding='utf-8') as f:
        processor.load_from_text(f.read())

    _liga_str = LIGA_DISPLAY_NAMES.get(liga_key, '')
    _novos = [r for r in resultados
              if not is_already_in_historico(r['home_team'], r['away_team'], _liga_str,
                                              r.get('data'))]
    processor.update_with_multiple_results(_novos)
    processor.sort_table()

    st.session_state['tabela_processada'] = processor.to_text()

    table_data = []
    for team in processor.teams:
        team_dict = {
            'name': team.name,
            'position': team.position,
            'games': team.games,
            'wins': team.wins,
            'draws': team.draws,
            'losses': team.losses,
            'goals_for': team.goals_for,
            'goals_against': team.goals_against,
            'goal_difference': team.goal_difference,
            'points': team.points,
        }
        if team.name == "Sheffield Wednesday":
            team_dict['penalty_note'] = "Sheffield Wednesday perdeu 18 pontos por adm. judicial e atraso de salários."
        if team.name == "Leicester City":
            team_dict['penalty_note'] = "Leicester City perdeu 6 pontos por violação das regras de lucratividade e sustentabilidade."
        if team.name == "West Bromwich":
            team_dict['penalty_note'] = "West Bromwich perdeu 2 pontos por violação das regras de lucratividade e sustentabilidade."
        if liga_key == "championship" and team.name == "Southampton":
            team_dict['penalty_note'] = "Southampton perdeu 4 pontos por Spygate."
        table_data.append(team_dict)

    return table_data


def compute_mathematical_prefill(liga_key: str, table_data: list) -> None:
    """
    Inspects table_data and writes True to session-state checkbox keys whose
    classification status is mathematically confirmed (can no longer change).
    Only sets keys that are not already True. Does not call st.rerun().
    """
    TOTAL_ROUNDS = {
        'premierleague': 38,
        'championship': 46,
        'leagueone': 46,
        'leaguetwo': 46,
        'nationalleague': 46,
    }
    total = TOTAL_ROUNDS.get(liga_key, 46)

    by_pos = {t['position']: t for t in table_data}

    def pts(pos):
        t = by_pos.get(pos)
        return t['points'] if t else 0

    def max_pts(pos):
        t = by_pos.get(pos)
        if t is None:
            return 0
        rem = max(0, total - t['games'])
        return t['points'] + rem * 3

    def best_rival_max_pts(from_pos):
        """Highest reachable points among all teams ranked from_pos and below."""
        return max((max_pts(pos) for pos in range(from_pos, len(by_pos) + 1)), default=0)

    def set_key(key):
        if not st.session_state.get(key, False):
            st.session_state[key] = True

    if liga_key == 'premierleague':
        table_mode = st.session_state.get('table_mode', 'G7 Europeu (5 UCL + 1 UEL + 1 UECL)')
        if 'G6' in table_mode:
            ucl, uel, uecl = 5, 1, 0
        elif 'G7' in table_mode and '2 UEL' in table_mode:
            ucl, uel, uecl = 5, 2, 0
        elif 'G7' in table_mode and '1 UEL + 1 UECL' in table_mode:
            ucl, uel, uecl = 5, 1, 1
        elif 'G8' in table_mode:
            ucl, uel, uecl = 5, 2, 1
        else:
            ucl, uel, uecl = 5, 1, 1

        # Champion
        if pts(1) > best_rival_max_pts(2):
            set_key('pl_1_champion')

        # UCL (positions 1..ucl confirmed when pos(ucl+1) can no longer catch them)
        for pos in range(1, ucl + 1):
            if pts(pos) > max_pts(ucl + 1):
                set_key(f'pl_{pos}_ucl')

        # UEL
        for pos in range(ucl + 1, ucl + uel + 1):
            if pts(pos) > max_pts(ucl + uel + 1):
                set_key(f'pl_{pos}_uel')

        # UECL
        if uecl > 0:
            for pos in range(ucl + uel + 1, ucl + uel + uecl + 1):
                if pts(pos) > max_pts(ucl + uel + uecl + 1):
                    set_key(f'pl_{pos}_uecl')

        # Relegated
        for pos in [18, 19, 20]:
            if max_pts(pos) < pts(17):
                set_key(f'pl_{pos}_relegated')

    elif liga_key == 'nationalleague':
        # Champion
        if pts(1) > best_rival_max_pts(2):
            set_key('nl_1_champion')

        # Playoffs semi (pos 2-3 only — pos 1 is champion/auto-promoted)
        # Only confirm when locked into semi AND can no longer be champion
        for pos in [2, 3]:
            if pts(pos) > max_pts(4) and max_pts(pos) < pts(1):
                set_key(f'nl_{pos}_playoffs_semi')

        # Playoffs quarter (pos 4-7 only — 1-3 are champion/semi spots)
        # Only confirm when locked into QF AND can no longer reach a semi spot
        for pos in range(4, 8):
            if pts(pos) > max_pts(8) and max_pts(pos) < pts(3):
                set_key(f'nl_{pos}_playoffs_quarter')

        # Relegated
        for pos in [21, 22, 23, 24]:
            if max_pts(pos) < pts(20):
                set_key(f'nl_{pos}_relegated')


def collect_confirmations(liga_key: str) -> Dict:
    """
    Coleta todas as confirmações dos checkboxes

    Returns:
        Dict com {position: {'champion': bool, 'ucl': bool, ...}}
    """
    confirmations = {}
    
    if liga_key == 'premierleague':
        for pos in range(1, 21):
            confirmations[pos] = {
                'champion': st.session_state.get(f'pl_{pos}_champion', False),
                'ucl': st.session_state.get(f'pl_{pos}_ucl', False),
                'uel': st.session_state.get(f'pl_{pos}_uel', False),
                'uecl': st.session_state.get(f'pl_{pos}_uecl', False),
                'relegated': st.session_state.get(f'pl_{pos}_relegated', False)
            }
    
    elif liga_key == 'nationalleague':
        for pos in range(1, 25):
            confirmations[pos] = {
                'champion': st.session_state.get(f'nl_{pos}_champion', False),
                'playoffs_semi': st.session_state.get(f'nl_{pos}_playoffs_semi', False),
                'playoffs_quarter': st.session_state.get(f'nl_{pos}_playoffs_quarter', False),
                'relegated': st.session_state.get(f'nl_{pos}_relegated', False)
            }
    
    
    return confirmations

def render_premier_league_table_options():
    """Opções específicas para Premier League"""
    
    # Carregar times da tabela
    processor = TableProcessor()
    team_to_pos = {}

    # Tentar carregar tabela real ou usar padrão
    try:
        with open('data/tabelas/premierleague.txt', 'r', encoding='utf-8') as f:
            processor.load_from_text(f.read())
        times_pl = [team.name for team in processor.teams]
        team_to_pos = {team.name: i + 1 for i, team in enumerate(processor.teams)}
    except:
        times_pl = ["Arsenal", "Manchester City", "Liverpool", "Chelsea",
                    "Aston Villa", "Manchester United", "Tottenham Hotspur",
                    "Newcastle United", "Brighton", "Brentford",
                    "Fulham", "Crystal Palace", "Everton", "West Ham",
                    "Bournemouth", "Nottingham Forest", "Wolves",
                    "Burnley", "Sheffield United", "Luton Town"]
    
    st.write("### ⚙️ Configuração das vagas europeias")
    
    table_modes = [
        "G6 Europeu (5 UCL + 1 UEL)",
        "G7 Europeu (5 UCL + 2 UEL)",
        "G7 Europeu (5 UCL + 1 UEL + 1 UECL)",
        "G8 Europeu (5 UCL + 2 UEL + 1 UECL)"
    ]
    
    selected_mode = st.selectbox("Modo da tabela", table_modes, index=2)
    
    st.divider()
    
    st.write("### 🏆 Times confirmados em competições europeias")
    
    col1, col2 = st.columns(2)
    
    with col1:
        confirmed_uel = st.multiselect(
            "Confirmados na UEL (máx. 2)",
            options=times_pl,
            max_selections=2,
            help="Times que garantiram vaga na Europa League por copa"
        )
    
    with col2:
        confirmed_uecl = st.multiselect(
            "Confirmados na UECL (máx. 1)",
            options=times_pl,
            max_selections=1,
            help="Times que garantiram vaga na Conference League por copa"
        )
    
    # Translate multiselect team names → position-based session state keys
    # so that cup-winner confirmations are reflected in the image
    for team_name in confirmed_uel:
        pos = team_to_pos.get(team_name)
        if pos:
            st.session_state[f'pl_{pos}_uel'] = True

    for team_name in confirmed_uecl:
        pos = team_to_pos.get(team_name)
        if pos:
            st.session_state[f'pl_{pos}_uecl'] = True

    st.divider()

    st.write("### ✅ Confirmações de Classificação")

    # Campeão e posições europeias (1-8)
    st.write("**Zona Europeia:**")

    for pos in range(1, 9):
        cols = st.columns([1, 2, 2, 2, 2])

        with cols[0]:
            st.write(f"**{pos}º**")

        with cols[1]:
            if pos == 1:
                st.checkbox("Campeão", key=f"pl_{pos}_champion")
            else:
                st.write("")

        with cols[2]:
            if pos <= 5:
                st.checkbox("UCL", key=f"pl_{pos}_ucl")
            else:
                st.write("")

        with cols[3]:
            if 6 <= pos <= 7:
                st.checkbox("UEL", key=f"pl_{pos}_uel")
            else:
                st.write("")

        with cols[4]:
            if 7 <= pos <= 8:
                st.checkbox("UECL", key=f"pl_{pos}_uecl")
            else:
                st.write("")
    
    st.divider()
    
    # Zona de rebaixamento (18-20)
    st.write("**Zona de Rebaixamento:**")
    
    for pos in [18, 19, 20]:
        st.checkbox(f"{pos}º colocado - Rebaixado", key=f"pl_{pos}_relegated")
    
    # Salvar configurações na sessão
    st.session_state['table_mode'] = selected_mode
    st.session_state['confirmed_uel'] = confirmed_uel
    st.session_state['confirmed_uecl'] = confirmed_uecl

def render_standard_league_table_options(liga_key):
    """Opções para National League"""
    st.write("**Confirmações de classificação:**")

    if liga_key == "nationalleague":
        render_confirmation_checkboxes_nationalleague()


def render_confirmation_checkboxes_nationalleague():
    """Checkboxes para National League"""
    # 1º colocado
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.write("**1º**")
    with col2:
        st.checkbox("Campeão", key="nl_1_champion")
    with col3:
        st.write("")
    with col4:
        st.write("")

    # 2º e 3º — apenas Play-offs Semi
    for pos in range(2, 4):
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.write(f"**{pos}º**")
        with col2:
            st.checkbox("Play-offs Semi", key=f"nl_{pos}_playoffs_semi")
        with col3:
            st.write("")
        with col4:
            st.write("")
    
    
    # 3º ao 6º - Play-offs
    for pos in range(4, 8):
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.write(f"**{pos}º**")
        with col2:
            st.checkbox("Play-offs Quartas", key=f"nl_{pos}_playoffs_quarter")
        with col3:
            st.write("")
        with col4:
            st.write("")
    
    st.divider()
    
    st.write("**Zona de Rebaixamento:**")
    for pos in [21, 22, 23, 24]:
        st.checkbox(f"{pos}º colocado - Rebaixado", key=f"nl_{pos}_relegated")


# ============================================================================
# UTILITÁRIOS — ESTATÍSTICAS
# ============================================================================

def process_badge_for_dark_mode(img_bytes: bytes) -> bytes:
    """Inverts monochromatic dark badges so they remain visible in dark mode."""
    import statistics
    img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    pixels = list(img.getdata())
    opaque = [(px[0], px[1], px[2]) for px in pixels if px[3] > 10]
    if not opaque:
        return img_bytes
    all_channels = [v for p in opaque for v in p]
    avg_brightness = sum(all_channels) / len(all_channels)
    std_dev = statistics.stdev(all_channels)
    if std_dev >= 30 or avg_brightness >= 80:
        return img_bytes
    r, g, b, a = img.split()
    r = r.point(lambda x: 255 - x)
    g = g.point(lambda x: 255 - x)
    b = b.point(lambda x: 255 - x)
    result = Image.merge("RGBA", (r, g, b, a))
    out = io.BytesIO()
    result.save(out, format="PNG")
    return out.getvalue()


def _get_recent_form(selected_team: str, liga_str: str, n: int = 5) -> list:
    """Returns list of 'V'/'E'/'D' for the last n matches of selected_team in liga_str, current season only."""
    csv_path = os.path.join("data", "historico.csv")
    if not os.path.exists(csv_path):
        return []
    from datetime import datetime
    season_start = _season_start()
    games = []
    with open(csv_path, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get('liga') != liga_str:
                continue
            if row.get('casa') == selected_team or row.get('fora') == selected_team:
                try:
                    if datetime.strptime(row['data'], '%Y-%m-%d') < season_start:
                        continue
                except (ValueError, KeyError):
                    continue
                games.append(row)
    def _parse_date(row):
        try:
            return datetime.strptime(row['data'], '%Y-%m-%d')
        except Exception:
            return datetime.min
    games.sort(key=_parse_date, reverse=True)
    games = games[:n]
    results = []
    for g in games:
        placar_clean = re.sub(r'\s*\(.*?\)', '', g.get('placar', '')).strip()
        parts = placar_clean.split('-')
        if len(parts) != 2:
            continue
        try:
            home_score = int(parts[0].strip())
            away_score = int(parts[1].strip())
        except ValueError:
            continue
        if g.get('casa') == selected_team:
            results.append('V' if home_score > away_score else ('E' if home_score == away_score else 'D'))
        else:
            results.append('V' if away_score > home_score else ('E' if away_score == home_score else 'D'))
    return results


def _get_recent_games(team: str, liga_str: str) -> list:
    """Returns all game dicts for team in liga_str in the current season, most recent first."""
    csv_path = os.path.join("data", "historico.csv")
    if not os.path.exists(csv_path):
        return []
    from datetime import datetime
    season_start = _season_start()
    games = []
    with open(csv_path, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get('liga') != liga_str:
                continue
            if row.get('casa') == team or row.get('fora') == team:
                try:
                    if datetime.strptime(row['data'], '%Y-%m-%d') < season_start:
                        continue
                except (ValueError, KeyError):
                    continue
                games.append(dict(row))
    games.sort(key=lambda r: datetime.strptime(r['data'], '%Y-%m-%d') if r.get('data') else datetime.min, reverse=True)
    return games


@st.cache_data
def _crest_b64(team_name: str) -> str:
    path = obter_escudo_path(team_name)
    if not path or not os.path.exists(path):
        return ''
    with open(path, 'rb') as f:
        return base64.b64encode(f.read()).decode()


def _game_rows_html(games: list, selected_team: str) -> str:
    def img_tag(name: str) -> str:
        b64 = _crest_b64(name)
        if b64:
            return (
                f'<img src="data:image/png;base64,{b64}" '
                f'style="width:32px;height:32px;object-fit:contain;flex-shrink:0">'
            )
        return '<span style="width:32px;display:inline-block;flex-shrink:0"></span>'

    rows = []
    for g in games:
        casa = g['casa']
        fora = g['fora']
        placar_clean = re.sub(r'\s*\(.*?\)', '', g.get('placar', '')).strip()

        result_color = '#9ca3af'
        parts = placar_clean.split('-')
        if len(parts) == 2:
            try:
                hs, aws = int(parts[0].strip()), int(parts[1].strip())
                if casa == selected_team:
                    result_color = '#22c55e' if hs > aws else ('#ef4444' if hs < aws else '#9ca3af')
                else:
                    result_color = '#22c55e' if aws > hs else ('#ef4444' if aws < hs else '#9ca3af')
            except ValueError:
                pass

        raw_date = g.get('data', '')
        try:
            from datetime import datetime as _dt
            date_str = _dt.strptime(raw_date, '%Y-%m-%d').strftime('%d/%m/%Y')
        except (ValueError, TypeError):
            date_str = ''

        rows.append(
            f'<div style="display:flex;align-items:center;gap:8px;padding:5px 0;border-bottom:1px solid #2d2d2d">'
            f'{img_tag(casa)}'
            f'<span style="flex:1;font-weight:600;font-size:13px;text-align:right">{casa}</span>'
            f'<span style="font-weight:bold;font-size:15px;color:{result_color};'
            f'min-width:44px;text-align:center">{placar_clean}</span>'
            f'<span style="flex:1;font-weight:600;font-size:13px">{fora}</span>'
            f'{img_tag(fora)}'
            f'<span style="font-size:11px;color:#6b7280;white-space:nowrap;min-width:72px;text-align:right">{date_str}</span>'
            f'</div>'
        )
    return ''.join(rows)


# ============================================================================
# MODO ESTATÍSTICAS
# ============================================================================

# Primary shirt/brand color per team.
# Fallback for any team not listed: "white".
TEAM_COLORS: dict[str, str] = {
    # ── Premier League ──────────────────────────────────────────────────
    "Arsenal":              "red",          # CSS named color
    "Aston Villa":          "#670E36",      # hex – claret (CSS maroon too dark/cool)
    "Bournemouth":          "#da291c",      # hex – cherry red
    "Brentford":            "#e30613",      # hex – no close CSS named color
    "Brighton":             "#0057B8",      # hex – Brighton blue
    "Burnley":              "#6C1D45",      # hex – claret
    "Chelsea":              "#034694",      # hex – royal blue (CSS blue/navy off)
    "Crystal Palace":       "red",          # CSS named color
    "Everton":              "#003399",      # hex – royal blue
    "Fulham":               "white",        # CSS named color
    "Leeds United":         "white",        # CSS named color
    "Liverpool":            "red",          # CSS named color
    "Manchester City":      "#6cabdd",      # hex – sky blue (CSS skyblue too light)
    "Manchester United":    "red",          # CSS named color
    "Newcastle United":     "black",        # CSS named color
    "Nottingham Forest":    "red",          # CSS named color
    "Sunderland":           "red",          # CSS named color
    "Tottenham Hotspur":    "white",        # CSS named color
    "West Ham":             "#7a263a",      # hex – claret
    "Wolverhampton":        "#fdb913",      # hex – old gold (CSS gold too yellow)
    # ── Championship ────────────────────────────────────────────────────
    "Birmingham City":      "blue",         # CSS named color
    "Blackburn Rovers":     "#009EE3",      # hex – Blackburn blue
    "Bristol City":         "red",          # CSS named color
    "Charlton Athletic":    "red",          # CSS named color
    "Coventry City":        "#59cbe8",      # hex – sky blue
    "Derby County":         "white",        # CSS named color
    "Hull City":            "#f5a12d",      # hex – amber (CSS orange close but off)
    "Ipswich Town":         "#0070bf",      # hex – Ipswich blue
    "Leicester City":       "#003090",      # hex – Leicester blue
    "Middlesbrough":        "red",          # CSS named color
    "Millwall":             "navy",         # CSS named color
    "Norwich City":         "yellow",       # CSS named color
    "Oxford United":        "yellow",       # CSS named color
    "Portsmouth":           "navy",         # CSS named color
    "Preston North End":    "white",        # CSS named color
    "Queens Park Rangers":  "#1D5BA4",      # hex – QPR blue
    "Sheffield United":     "red",          # CSS named color
    "Sheffield Wednesday":  "#003893",      # hex – Wednesday blue
    "Southampton":          "red",          # CSS named color
    "Stoke City":           "red",          # CSS named color
    "Swansea City":         "white",        # CSS named color
    "Watford":              "yellow",       # CSS named color
    "West Bromwich":        "navy",         # CSS named color
    "Wrexham":              "red",          # CSS named color
    # ── League One ──────────────────────────────────────────────────────
    "AFC Wimbledon":        "#1766A6",      # hex – Wimbledon blue
    "Barnsley":             "red",          # CSS named color
    "Blackpool":            "orange",       # CSS named color – tangerine
    "Bolton Wanderers":     "white",        # CSS named color
    "Bradford City":        "#801638",      # hex – claret
    "Burton Albion":        "yellow",       # CSS named color
    "Cardiff City":         "#0070b5",      # hex – Cardiff blue
    "Doncaster Rovers":     "red",          # CSS named color
    "Exeter City":          "red",          # CSS named color
    "Huddersfield Town":    "#0E63AD",      # hex – Huddersfield blue
    "Leyton Orient":        "red",          # CSS named color
    "Lincoln City":         "red",          # CSS named color
    "Luton Town":           "orange",       # CSS named color
    "Mansfield Town":       "gold",         # CSS named color – amber
    "Northampton Town":     "maroon",       # CSS named color
    "Peterborough":         "navy",         # CSS named color
    "Plymouth Argyle":      "green",        # CSS named color
    "Port Vale":            "white",        # CSS named color
    "Reading":              "#004494",      # hex – Reading blue
    "Rotherham United":     "red",          # CSS named color
    "Stevenage":            "red",          # CSS named color
    "Stockport County":     "#0052a5",      # hex – Stockport blue
    "Wigan Athletic":       "#1D3784",      # hex – Wigan blue
    "Wycombe Wanderers":    "navy",         # CSS named color
    # ── League Two ──────────────────────────────────────────────────────
    "Accrington":           "red",          # CSS named color
    "Barnet":               "#F5A623",      # hex – amber (CSS gold too yellow)
    "Barrow":               "#003090",      # hex – Barrow blue
    "Bristol Rovers":       "#005197",      # hex – Bristol Rovers blue
    "Bromley":              "white",        # CSS named color
    "Cambridge United":     "#f5a800",      # hex – amber
    "Cheltenham Town":      "red",          # CSS named color
    "Chesterfield":         "#1E3A71",      # hex – Chesterfield blue
    "Colchester United":    "navy",         # CSS named color
    "Crawley Town":         "red",          # CSS named color
    "Crewe Alexandra":      "red",          # CSS named color
    "Fleetwood Town":       "red",          # CSS named color
    "Gillingham":           "navy",         # CSS named color
    "Grimsby Town":         "black",        # CSS named color
    "Harrogate Town":       "yellow",       # CSS named color
    "Milton Keynes Dons":   "white",        # CSS named color
    "Newport County":       "#f5a800",      # hex – amber
    "Notts County":         "black",        # CSS named color
    "Oldham Athletic":      "blue",         # CSS named color
    "Salford City":         "red",          # CSS named color
    "Shrewsbury Town":      "blue",         # CSS named color
    "Swindon Town":         "red",          # CSS named color
    "Tranmere Rovers":      "white",        # CSS named color
    "Walsall":              "red",          # CSS named color
    # ── National League ─────────────────────────────────────────────────
    "Aldershot Town":       "red",          # CSS named color
    "Altrincham":           "red",          # CSS named color
    "Boston United":        "gold",         # CSS named color
    "Boreham Wood":         "white",        # CSS named color
    "Brackley Town":        "red",          # CSS named color
    "Braintree Town":       "orange",       # CSS named color
    "Carlisle United":      "blue",         # CSS named color
    "Eastleigh":            "navy",         # CSS named color
    "FC Halifax Town":      "navy",         # CSS named color
    "Forest Green Rovers":  "green",        # CSS named color
    "Gateshead":            "white",        # CSS named color
    "Hartlepool United":    "#1D3784",      # hex – Victoria blue
    "Morecambe":            "red",          # CSS named color
    "Rochdale":             "blue",         # CSS named color
    "Scunthorpe United":    "#591F2D",      # hex – claret
    "Solihull Moors":       "yellow",       # CSS named color
    "Southend United":      "navy",         # CSS named color
    "Sutton United":        "#F5A800",      # hex – amber/old gold
    "Tamworth":             "red",          # CSS named color
    "Truro City":           "red",        # CSS named color
    "Wealdstone":           "red",          # CSS named color
    "Woking":               "red",          # CSS named color
    "Yeovil Town":          "green",        # CSS named color
    "York City":            "red",          # CSS named color
}


def _build_claude_text(liga_label: str, liga_key: str, liga_str: str, data: dict) -> str:
    """Builds the 3-section text (results + table + insights) for the 'Copiar para Claude' button."""
    import csv as _csv
    import re as _re

    # Zone label markers inserted before each boundary position (position → label).
    _ZONE_LABELS: dict[str, dict[int, str]] = {
        'premierleague': {
            1: '[CAMPEÃO]', 2: '[UCL]', 6: '[UEL]', 8: '[UECL]',
            9: '[MEIO DE TABELA]', 18: '[REBAIXAMENTO]',
        },
        'championship': {
            1: '[PROMOÇÃO DIRETA]', 3: '[PLAY-OFFS]',
            9: '[MEIO DE TABELA]', 22: '[REBAIXAMENTO]',
        },
        'leagueone': {
            1: '[PROMOÇÃO DIRETA]', 3: '[PLAY-OFFS]',
            7: '[MEIO DE TABELA]', 21: '[REBAIXAMENTO]',
        },
        'leaguetwo': {
            1: '[PROMOÇÃO DIRETA]', 4: '[PLAY-OFFS]',
            8: '[MEIO DE TABELA]', 23: '[REBAIXAMENTO]',
        },
        'nationalleague': {
            1: '[CAMPEÃO]', 2: '[PLAY-OFFS]',
            8: '[MEIO DE TABELA]', 21: '[REBAIXAMENTO]',
        },
    }

    # Teams with active point deductions → show asterisk in table.
    _PENALTY_TEAMS: dict[str, set[str]] = {
        'championship': {'Southampton'},
    }

    # ── 1. Read standings file (needed for round number + table section) ──────
    zone_map = _ZONE_LABELS.get(liga_key, {})
    penalty_teams = _PENALTY_TEAMS.get(liga_key, set())
    position_map: dict[str, int] = {}
    _proc_teams: list = []
    max_jogos = 0
    num_teams = 0

    try:
        _proc = TableProcessor()
        with open(f"data/tabelas/{liga_key}.txt", 'r', encoding='utf-8') as _f:
            _proc.load_from_text(_f.read())
        _proc_teams = _proc.teams
        num_teams = len(_proc_teams)
        max_jogos = max(t.games for t in _proc_teams) if _proc_teams else 0
        for _t in _proc_teams:
            position_map[_t.name] = _t.position
    except Exception:
        pass

    # ── 2. Read the last matchday block from historico.csv ──────────────────
    matchday_map = detect_matchdays(liga_str)
    block_games: list[dict] = []
    teams_played: set[str] = set()

    if matchday_map:
        last_dates = set(matchday_map[max(matchday_map.keys())])
        try:
            with open('data/historico.csv', newline='', encoding='utf-8') as _f:
                for row in _csv.DictReader(_f):
                    if row.get('liga') == liga_str and row.get('data') in last_dates:
                        block_games.append({
                            'casa': row.get('casa', ''),
                            'placar': row.get('placar', ''),
                            'fora': row.get('fora', ''),
                            'data': row.get('data', ''),
                        })
                        if row.get('casa'):
                            teams_played.add(row['casa'])
                        if row.get('fora'):
                            teams_played.add(row['fora'])
        except Exception:
            pass

    teams_played &= set(data.get('teams', []))

    # Round number = max games played (same logic as the "Nº Rodada" suggestion in the UI).
    # If the block has ≤ half the games of a full round, it's delayed games, not a new round.
    max_games_per_round = num_teams // 2
    is_adiados = (
        bool(block_games)
        and max_games_per_round > 0
        and len(block_games) <= max_games_per_round // 2
    )

    if is_adiados:
        rodada_str = " JOGOS ATRASADOS"
    elif max_jogos:
        rodada_str = f" RODADA {max_jogos}"
    else:
        rodada_str = ""

    # ── 3. Results section ──────────────────────────────────────────────────
    _PT_DAYS = ['Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira',
                'Sexta-feira', 'Sábado', 'Domingo']
    res_lines = [f"RESULTADOS — {liga_label}{rodada_str}", ""]
    for g in block_games:
        base_score = _re.sub(r'\(.*?\)', '', g['placar']).strip()
        line = f"{g['casa']} {base_score} {g['fora']}"
        if liga_key == 'premierleague' and g.get('data'):
            try:
                from datetime import date as _date
                wd = _date.fromisoformat(g['data']).weekday()
                line += f" - {_PT_DAYS[wd]}"
            except ValueError:
                pass
        res_lines.append(line)

    # ── 4. Table section ────────────────────────────────────────────────────
    tab_lines = [f"TABELA — {liga_label} APÓS{rodada_str}", ""]

    if _proc_teams:
        for team in _proc_teams:
            pos = team.position
            if pos in zone_map:
                tab_lines.append(zone_map[pos])
            asterisk = '*' if team.name in penalty_teams else ''
            sg = f"+{team.goal_difference}" if team.goal_difference > 0 else str(team.goal_difference)
            tab_lines.append(
                f"{pos}. {team.name}{asterisk} — "
                f"{team.games}j {team.wins}v {team.draws}e {team.losses}d "
                f"SG{sg} {team.points}pts"
            )
    else:
        tab_lines.append("(Tabela não disponível.)")

    # ── 4. Destaques section ────────────────────────────────────────────────
    dest_lines = [f"DESTAQUES DA LIGA — {liga_label}", ""]
    dest_lines.append(f"Melhor mandante: {data.get('best_home', '—')}")
    dest_lines.append(f"Pior mandante: {data.get('worst_home', '—')}")
    dest_lines.append(f"Melhor visitante: {data.get('best_away', '—')}")
    dest_lines.append(f"Pior visitante: {data.get('worst_away', '—')}")
    dest_lines.append(f"Melhor ataque: {data.get('best_attack_team', '—')} ({data.get('best_attack_gols', '—')} gols)")
    dest_lines.append(f"Pior ataque: {data.get('worst_attack_team', '—')} ({data.get('worst_attack_gols', '—')} gols)")
    dest_lines.append(f"Melhor defesa: {data.get('best_defense_team', '—')} ({data.get('best_defense_gols', '—')} sofridos)")
    dest_lines.append(f"Pior defesa: {data.get('worst_defense_team', '—')} ({data.get('worst_defense_gols', '—')} sofridos)")

    # ── 5. Insights section ─────────────────────────────────────────────────
    ins_lines = [f"INSIGHTS — {liga_label}{rodada_str}", ""]

    if not teams_played:
        ins_lines.append("(Nenhum jogo encontrado no histórico para esta liga.)")
    else:
        # Same source as the "📊 Insights de {time}" panel: data['insights'] filtered by team name.
        played_sorted = sorted(
            teams_played,
            key=lambda t: position_map.get(t, 999),
        )
        for team in played_sorted:
            pos = position_map.get(team, '?')
            team_ins = [ins for ins in data.get('insights', []) if team in ins]

            delta = compute_position_delta(team, liga_str)
            if delta is None:
                delta_str = "—"
            elif delta > 0:
                delta_str = f"▲{delta}"
            elif delta < 0:
                delta_str = f"▼{abs(delta)}"
            else:
                delta_str = "— (Mesma posição)"

            ins_lines.append(f"{team} [{pos}º]")
            if team_ins:
                for ins in team_ins:
                    ins_lines.append(f"- {ins}")
            else:
                ins_lines.append("- Sem insights relevantes")
            ins_lines.append(f"- Variação: {delta_str}")
            ins_lines.append("")

    # ── Combine sections with a blank line between them ─────────────────────
    return "\n\n".join(
        "\n".join(section).strip()
        for section in [res_lines, tab_lines, dest_lines, ins_lines]
    )


def render_stats_mode():
    st.header("📈 Estatísticas")

    LIGAS_STATS = {
        "Premier League":  ("premierleague",  "Premier League"),
        "Championship":    ("championship",   "Championship"),
        "League One":      ("leagueone",      "League One"),
        "League Two":      ("leaguetwo",      "League Two"),
        "National League": ("nationalleague", "National League"),
    }

    liga_label = st.selectbox("Liga", list(LIGAS_STATS.keys()))
    liga_key, liga_str = LIGAS_STATS[liga_label]

    _BADGE_FOLDERS = {
        "premierleague":  "escudos-pl",
        "championship":   "escudos-ch",
        "leagueone":      "escudos-l1",
        "leaguetwo":      "escudos-l2",
        "nationalleague": "escudos-nl",
    }

    # ── Auto-load from file cache on page load / league switch ──────────────
    if 'stats_cache' not in st.session_state:
        st.session_state['stats_cache'] = {}
    if 'badges_cache' not in st.session_state:
        st.session_state['badges_cache'] = {}

    if liga_key not in st.session_state['stats_cache']:
        _file_data = load_cached_stats(liga_str)
        if _file_data is not None:
            st.session_state['stats_cache'][liga_key] = _file_data
            _badge_folder = _BADGE_FOLDERS.get(liga_key, "escudos-pl")
            _badge_cache = []
            for _team in _file_data['teams']:
                _badge_path = f"{_badge_folder}/{_team}.png"
                if os.path.exists(_badge_path):
                    with open(_badge_path, "rb") as _f:
                        _raw = _f.read()
                    _b64 = base64.b64encode(process_badge_for_dark_mode(_raw)).decode()
                    _badge_cache.append(f"data:image/png;base64,{_b64}")
                else:
                    _badge_cache.append("")
            st.session_state['badges_cache'][liga_key] = _badge_cache

    # ── Staleness indicator ───────────────────────────────────────────────────
    if is_stale(liga_str):
        _meta = get_cache_meta(liga_str)
        _updated_at = _meta.get('updated_at', '').replace('T', ' ') if _meta else ''
        _suffix = f" Última atualização: {_updated_at}." if _updated_at else ""
        st.warning(f"⚠️ Novos jogos no histórico. Clique em **Atualizar Estatísticas** para atualizar os dados.{_suffix}")
    else:
        _meta = get_cache_meta(liga_str)
        if _meta and _meta.get('updated_at'):
            st.caption(f"Atualizado em: {_meta['updated_at'].replace('T', ' ')}")

    if st.button("🔄 Atualizar Estatísticas", type="primary"):
        with st.spinner("Calculando estatísticas..."):
            try:
                data = rebuild_for_liga(liga_str)
                st.session_state['stats_cache'][liga_key] = data

                # Pre-process and cache badge base64 strings eagerly
                badge_folder = _BADGE_FOLDERS.get(liga_key, "escudos-pl")
                badge_cache = []
                for team in data['teams']:
                    badge_path = f"{badge_folder}/{team}.png"
                    if os.path.exists(badge_path):
                        with open(badge_path, "rb") as _f:
                            _raw = _f.read()
                        _processed = process_badge_for_dark_mode(_raw)
                        _b64 = base64.b64encode(_processed).decode()
                        badge_cache.append(f"data:image/png;base64,{_b64}")
                    else:
                        badge_cache.append("")
                st.session_state['badges_cache'][liga_key] = badge_cache

                # Push insights_cache.json to GitHub so it survives app restarts
                try:
                    if hasattr(st, 'secrets') and 'GITHUB_TOKEN' in st.secrets:
                        _gh = GitHubHandler(st.secrets['GITHUB_TOKEN'], st.secrets['GITHUB_REPO'])
                        with open("data/insights_cache.json", "r", encoding="utf-8") as _f:
                            _cache_content = _f.read()
                        _gh.update_files(
                            [{"path": "data/insights_cache.json", "content": _cache_content}],
                            f"Update insights cache — {liga_str}",
                        )
                except Exception:
                    pass

                st.success("✅ Estatísticas atualizadas!")
            except Exception as e:
                st.error(f"❌ Erro ao calcular estatísticas: {e}")
                import traceback
                with st.expander("Detalhes do erro"):
                    st.code(traceback.format_exc())

    cache = st.session_state.get('stats_cache', {})
    if liga_key not in cache:
        st.info("Clique em '🔄 Atualizar Estatísticas' para gerar os dados.")
        return

    data = cache[liga_key]

    if not data.get('teams'):
        st.warning("Nenhum dado histórico encontrado para esta liga em data/historico.csv.")
        return

    # ── Destaques ─────────────────────────────────────────────────────────
    st.subheader("🏆 Destaques da Liga")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown(f"🏠 **Melhor mandante:** {data['best_home']}")
        st.markdown(f"🏠 **Pior mandante:** {data['worst_home']}")
        st.markdown(f"⚽ **Melhor ataque:** {data['best_attack_team']} ({data['best_attack_gols']} gols)")
        st.markdown(f"😟 **Pior ataque:** {data['worst_attack_team']} ({data['worst_attack_gols']} gols)")
    with col2:
        st.markdown(f"✈️ **Melhor visitante:** {data['best_away']}")
        st.markdown(f"✈️ **Pior visitante:** {data['worst_away']}")
        st.markdown(f"🛡️ **Melhor defesa:** {data['best_defense_team']} ({data['best_defense_gols']} sofridos)")
        st.markdown(f"😬 **Pior defesa:** {data['worst_defense_team']} ({data['worst_defense_gols']} sofridos)")

    st.divider()

    # ── Copiar para Claude ────────────────────────────────────────────────
    _copy_key = f'claude_copy_text_{liga_key}'
    if st.button("📋 Copiar para Claude", key=f"btn_copiar_claude_{liga_key}"):
        st.session_state[_copy_key] = _build_claude_text(liga_label, liga_key, liga_str, data)

    if _copy_key in st.session_state:
        st.code(st.session_state[_copy_key], language=None)
        st.divider()

    # ── Tabelas Mandante / Visitante ──────────────────────────────────────
    import pandas as _pd_tables
    _ht = data.get('home_table_full')
    _at = data.get('away_table_full')
    if isinstance(_ht, list):
        _ht = _pd_tables.DataFrame(_ht)
    if isinstance(_at, list):
        _at = _pd_tables.DataFrame(_at)
    if _ht is not None and isinstance(_ht, _pd_tables.DataFrame) and not _ht.empty and _at is not None and isinstance(_at, _pd_tables.DataFrame) and not _at.empty:
        st.subheader("🏠 Mandante  ·  ✈️ Visitante")
        _col_cfg = {
            'J':   st.column_config.NumberColumn('J',   width='small'),
            'V':   st.column_config.NumberColumn('V',   width='small'),
            'E':   st.column_config.NumberColumn('E',   width='small'),
            'D':   st.column_config.NumberColumn('D',   width='small'),
            'Pts': st.column_config.NumberColumn('Pts', width='small'),
        }
        _col_h, _col_a = st.columns(2)
        with _col_h:
            st.markdown("**Mandante**")
            st.dataframe(
                _ht[['Time', 'J', 'V', 'E', 'D', 'Pts']].reset_index(drop=True),
                hide_index=True,
                column_config=_col_cfg,
                width='stretch',
            )
        with _col_a:
            st.markdown("**Visitante**")
            st.dataframe(
                _at[['Time', 'J', 'V', 'E', 'D', 'Pts']].reset_index(drop=True),
                hide_index=True,
                column_config=_col_cfg,
                width='stretch',
            )
        st.divider()

    # ── Insights gerais ────────────────────────────────────────────────────
    selected_team = None
    if data['teams']:
        # Map each team to the subset of insights that mention it (all teams shown)
        team_insight_map = {
            team: [ins for ins in data['insights'] if team in ins]
            for team in data['teams']
        }
        all_teams = data['teams']

        filter_key = f'stats_team_filter_{liga_key}'
        if filter_key not in st.session_state:
            st.session_state[filter_key] = None
        selected_team = st.session_state[filter_key]

        insights_col, badges_col = st.columns([3, 1])

        # Badge filter — 4 crests per row inside the right column
        with badges_col:
            images_b64 = st.session_state.get('badges_cache', {}).get(liga_key, [])

            clicked = clickable_images(
                images_b64,
                titles=all_teams,
                div_style={"display": "grid", "grid-template-columns": "repeat(4, 1fr)", "gap": "6px"},
                img_style={"width": "100%", "height": "60px", "object-fit": "contain", "cursor": "pointer", "border-radius": "6px"},
                key=f"clickable_{liga_key}",
            )

            if clicked > -1:
                team_clicado = all_teams[clicked]
                st.session_state[filter_key] = None if selected_team == team_clicado else team_clicado
                selected_team = st.session_state[filter_key]

        # Insights list on the left
        with insights_col:
            heading = f"📊 Insights de {selected_team}" if selected_team else "📊 Insights da Liga"
            st.subheader(heading)

            if selected_team:
                # Últimos jogos
                all_games = _get_recent_games(selected_team, liga_str)
                if all_games:
                    st.markdown("**Últimos 5 jogos**")
                    st.markdown(_game_rows_html(all_games[:5], selected_team), unsafe_allow_html=True)
                    st.write("")
                    if len(all_games) > 5:
                        with st.expander(f"Ver todos os jogos ({len(all_games)})"):
                            st.markdown(_game_rows_html(all_games, selected_team), unsafe_allow_html=True)
                    st.write("")

                # Forma recente
                form = _get_recent_form(selected_team, liga_str)
                if form:
                    _COLOR_MAP = {'V': '#22c55e', 'E': '#6b7280', 'D': '#ef4444'}
                    badges_html = " ".join(
                        f'<span style="background:{_COLOR_MAP[r]};color:white;font-weight:bold;'
                        f'font-size:16px;padding:4px 10px;border-radius:4px;">{r}</span>'
                        for r in reversed(form)
                    )
                    st.markdown(
                        f"<small>Forma (últimos 5 jogos):</small><br>{badges_html}",
                        unsafe_allow_html=True
                    )
                    st.write("")

                # Delta de posição (entre as duas últimas rodadas registradas)
                _d = compute_position_delta(selected_team, liga_str)
                if _d is not None:
                    if _d > 0:
                        st.markdown(
                            f'<span style="color:#22c55e;font-weight:bold;font-size:16px;">▲{_d}</span>'
                            f'<span style="color:#22c55e;font-size:14px;"> posições desde a rodada anterior</span>',
                            unsafe_allow_html=True
                        )
                    elif _d < 0:
                        st.markdown(
                            f'<span style="color:#ef4444;font-weight:bold;font-size:16px;">▼{abs(_d)}</span>'
                            f'<span style="color:#ef4444;font-size:14px;"> posições desde a rodada anterior</span>',
                            unsafe_allow_html=True
                        )
                    else:
                        st.markdown(
                            '<span style="color:#6b7280;font-size:14px;">─ Mesma posição</span>',
                            unsafe_allow_html=True
                        )
                    st.write("")

                team_insights = team_insight_map.get(selected_team, [])
                if team_insights:
                    for insight in team_insights:
                        st.write(f"• {insight}")
                else:
                    st.write("• Sem insights relevantes")
            else:
                # Determine each team's last game venue so we can suppress
                # insights about the venue they did NOT just play at.
                import pandas as _pd
                try:
                    _df_h = _pd.read_csv('data/historico.csv', parse_dates=['data'])
                    _df_h = _df_h[_df_h['liga'] == liga_str].sort_values('data')
                    _last_venue = {}
                    for _team in data['teams']:
                        _tg = _df_h[(_df_h['casa'] == _team) | (_df_h['fora'] == _team)]
                        if not _tg.empty:
                            _last_venue[_team] = 'home' if _tg.iloc[-1]['casa'] == _team else 'away'
                except Exception:
                    _last_venue = {}

                for insight in data['insights']:
                    _insight_team = next((t for t in data['teams'] if t in insight), None)
                    if _insight_team and _insight_team in _last_venue:
                        _venue = _last_venue[_insight_team]
                        if _venue == 'home' and 'fora de casa' in insight:
                            continue
                        if _venue == 'away' and 'em casa' in insight:
                            continue
                    st.write(f"• {insight}")

                # ── Variação de Posições ───────────────────────────────────
                st.write("")
                st.markdown("**Variação de Posições**")
                _deltas = []
                for _team in data['teams']:
                    _d = compute_position_delta(_team, liga_str)
                    if _d is not None:
                        _deltas.append((_team, _d))
                _deltas.sort(key=lambda x: x[1], reverse=True)
                for _team, _d in _deltas:
                    if _d > 0:
                        _badge = (
                            f'<span style="color:#22c55e;font-weight:bold;">▲{_d}</span>'
                        )
                    elif _d < 0:
                        _badge = (
                            f'<span style="color:#ef4444;font-weight:bold;">▼{abs(_d)}</span>'
                        )
                    else:
                        _badge = (
                            '<span style="color:#6b7280;">─ Mesma posição</span>'
                        )
                    st.markdown(
                        f'{_team} {_badge}',
                        unsafe_allow_html=True
                    )

    # Gráfico de trajetória (fora das colunas, abaixo dos insights)
    if selected_team:
        if not os.path.exists(POSICOES_CSV):
            st.info("Feche ao menos duas rodadas para gerar o gráfico de trajetória.")
        else:
            import pandas as pd
            _df = pd.read_csv(POSICOES_CSV, dtype=str)
            _df_team = _df[
                (_df['time'] == selected_team) & (_df['liga'] == liga_str)
            ].copy()
            _df_team['matchday'] = _df_team['matchday'].astype(int)
            _df_team['posicao'] = _df_team['posicao'].astype(int)
            _df_team['data_fim_matchday'] = pd.to_datetime(_df_team['data_fim_matchday'])
            _df_team = _df_team.sort_values('matchday')

            if len(_df_team) < 2:
                st.info(
                    "Feche ao menos duas rodadas para gerar o gráfico de trajetória."
                )
            else:
                _num_times = len(data.get('teams', []))
                _max_pos = _num_times if _num_times > 0 else 24
                fig = go.Figure()
                _team_color = TEAM_COLORS.get(selected_team, "white")
                fig.add_trace(go.Scatter(
                    x=_df_team['data_fim_matchday'],
                    y=_df_team['posicao'],
                    mode='lines+markers',
                    line=dict(color=_team_color, width=2),
                    marker=dict(color=_team_color, size=7),
                    name=selected_team,
                ))
                fig.update_layout(
                    title=f"Trajetória de {selected_team}",
                    xaxis_title="Data",
                    yaxis_title="Posição",
                    xaxis=dict(tickformat="%d/%m"),
                    yaxis=dict(
                        autorange='reversed',
                        range=[_max_pos + 0.5, 0.5],
                        dtick=1,
                    ),
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(color="white"),
                    height=350,
                    margin=dict(l=40, r=20, t=50, b=40),
                )
                st.plotly_chart(fig, width='stretch')

    # ── Tabela dinâmica: últimos N jogos ──────────────────────────────────
    _last_n_raw = data.get('last_n_games_data', {})
    if _last_n_raw:
        st.divider()
        st.subheader("📅 Forma Recente — Últimos N jogos")
        _n = st.slider("Número de jogos", min_value=5, max_value=10, value=5, key=f"slider_n_{liga_key}")
        import pandas as _pd_lastn
        _rows_n = []
        for _t, _games in _last_n_raw.items():
            _recent = _games[:_n]
            _j = len(_recent)
            _v = sum(1 for g in _recent if g == 'V')
            _e = sum(1 for g in _recent if g == 'E')
            _d = sum(1 for g in _recent if g == 'D')
            _rows_n.append({'Time': _t, 'J': _j, 'V': _v, 'E': _e, 'D': _d, 'Pts': _v * 3 + _e})
        _df_lastn = (_pd_lastn.DataFrame(_rows_n)
                     .sort_values('Pts', ascending=False)
                     .reset_index(drop=True))
        _col_cfg_n = {
            'J':   st.column_config.NumberColumn('J',   width='small'),
            'V':   st.column_config.NumberColumn('V',   width='small'),
            'E':   st.column_config.NumberColumn('E',   width='small'),
            'D':   st.column_config.NumberColumn('D',   width='small'),
            'Pts': st.column_config.NumberColumn('Pts', width='small'),
        }
        st.dataframe(_df_lastn, hide_index=True, column_config=_col_cfg_n, width='stretch')


# ============================================================================
# INTERFACE PRINCIPAL
# ============================================================================

st.set_page_config(
    page_title="Gerador BBI",
    page_icon="⚽",
    layout="wide"
)

st.title("⚽ Gerador de Conteúdo BBI")

# Seleção do modo
modo = st.radio(
    "Escolha o modo:",
    ["📰 Gerar Notícia", "🔢 Gerar Placar", "📊 Gerar Tabela com Resultados", "🏆 Gerar Copa", "📈 Estatísticas"],
    horizontal=True
)

st.divider()

if modo == "🔢 Gerar Placar":
    # MODO ORIGINAL DE PLACAR
    st.header("Gerador de Placares")
    
    templates = [f for f in TEMPLATE_ORDER if f in TEMPLATE_LABELS]
    
    template_escolhido_label = st.selectbox(
        "Escolha o Template",
        [TEMPLATE_LABELS[t] for t in templates]
    )
    
    template_escolhido = [k for k, v in TEMPLATE_LABELS.items() if v == template_escolhido_label][0]
    times = carregar_escudos(template_escolhido)
    
    idx_default = times.index("Inglaterra") if "Inglaterra" in times else 0
    
    col1, col2 = st.columns(2)
    
    with col1:
        mandante = st.selectbox("Time Mandante", times, index=idx_default, key=f"mandante_{template_escolhido}")
    
    with col2:
        visitante = st.selectbox("Time Visitante", times, index=idx_default, key=f"visitante_{template_escolhido}")
    
    placar = st.text_input("Placar (ex: 1-0 ou 2-1 (3-2 agr.))")
    
    col3, col4 = st.columns(2)
    
    with col3:
        marcadores_mandante = st.text_area("Marcadores do Mandante", placeholder="Jogador A 45'\nJogador B 67'", key="marc_mandante")

    with col4:
        marcadores_visitante = st.text_area("Marcadores do Visitante", placeholder="Jogador X 88'", key="marc_visitante")

    def _pretty_print_marcadores():
        casa = st.session_state.get(f"mandante_{template_escolhido}")
        fora = st.session_state.get(f"visitante_{template_escolhido}")
        for k, own, opp in (("marc_mandante", casa, fora), ("marc_visitante", fora, casa)):
            st.session_state[k] = tratar_marcadores_fotmob(st.session_state.get(k, ""), own, opp)

    st.button("Pretty Printer", on_click=_pretty_print_marcadores)

    background = st.file_uploader("Upload da imagem de fundo (opcional)", type=["png", "jpg", "jpeg", "webp", "avif"])
    alinhamento = st.select_slider(
        "Posição horizontal da imagem de fundo:",
        options=list(range(0, 101, 5)),
        value=50,
        format_func=lambda v: f"Esquerda ({v}%)" if v == 0 else (f"Centro ({v}%)" if v == 50 else (f"Direita ({v}%)" if v == 100 else f"{v}%")),
    )

    if st.button("Gerar Placar", type="primary"):
        marcadores_mandante = tratar_marcadores_fotmob(marcadores_mandante)
        marcadores_visitante = tratar_marcadores_fotmob(marcadores_visitante)
        template_path = os.path.join(TEMPLATE_DIR, template_escolhido)
        bg_path = None

        if background:
            img = Image.open(background)
            if img.size[0] * img.size[1] > Image.MAX_IMAGE_PIXELS:
                st.error("Imagem muito grande. Use uma imagem com menos de 100 MP.")
                st.stop()
            img = img.convert("RGBA")
            bg_path = "temp_bg.png"
            img.save(bg_path, format="PNG")

        try:
            img = desenhar_placar(
                template_path, mandante, visitante, placar,
                marcadores_mandante, marcadores_visitante,
                background=bg_path,
                alinhamento=alinhamento
            )
        finally:
            if bg_path and os.path.exists(bg_path):
                os.remove(bg_path)

        img_rgb = img.convert("RGB")
        img_rgb.save("placar_final.jpeg", format="JPEG", quality=100)

        st.session_state['placar_gerado'] = {
            'template': template_escolhido,
            'mandante': mandante,
            'visitante': visitante,
            'placar_str': placar,
        }

    _PLACAR_LIGA_MAP = {
        "premierleague.png": "Premier League",
        "championship.png":  "Championship",
        "leagueone.png":     "League One",
        "leaguetwo.png":     "League Two",
        "nationalleague.png":"National League",
    }

    if 'placar_gerado' in st.session_state and os.path.exists("placar_final.jpeg"):
        _pg = st.session_state['placar_gerado']
        st.image("placar_final.jpeg")
        with open("placar_final.jpeg", "rb") as f:
            _nome_arquivo = f"{_pg['mandante']} {_pg['placar_str']} {_pg['visitante']}.jpeg".replace("/", "-")
            st.download_button("📥 Baixar Imagem", f, file_name=_nome_arquivo)
        _liga_str_pg = _PLACAR_LIGA_MAP.get(_pg['template'])
        if _liga_str_pg:
            _pode_publicar_placar = require_github_password("placar")
            if st.button("💾 Salvar e Atualizar", disabled=not _pode_publicar_placar):
                _score_m = re.match(r'(\d+)-(\d+)', _pg['placar_str'].strip())
                if not _score_m:
                    st.error("❌ Não foi possível extrair o placar. Use o formato X-Y.")
                else:
                    _result_pg = {
                        'home_team': _pg['mandante'],
                        'away_team': _pg['visitante'],
                        'home_score': int(_score_m.group(1)),
                        'away_score': int(_score_m.group(2)),
                        'status': 'normal',
                    }
                    _abort_pg = False
                    _steps_pg = []

                    # Passo 0: Sincronizar arquivos locais com o GitHub
                    _liga_key_sync = {v: k for k, v in LIGA_DISPLAY_NAMES.items()}.get(_liga_str_pg)
                    _sync_err_pg = _pull_remote_data([
                        "data/historico.csv", "data/posicoes.csv",
                        f"data/tabelas/{_liga_key_sync}.txt",
                    ])
                    if _sync_err_pg:
                        st.error(f"❌ {_sync_err_pg} Nada foi publicado.")
                        _abort_pg = True

                    # Passo 1: Salvar no histórico
                    _hist_pg = (_append_to_historico([_result_pg], date.today(), _liga_str_pg)
                                if not _abort_pg else {'added': 0, 'conflicts': []})
                    if _abort_pg:
                        pass
                    elif _hist_pg['added'] == 0 and not _hist_pg['conflicts']:
                        st.warning("⚠️ Resultado já existe no histórico.")
                        _abort_pg = True
                    elif _hist_pg['conflicts']:
                        st.error(f"❌ Conflito: placar diferente já registrado para {_pg['mandante']} vs {_pg['visitante']}.")
                        _abort_pg = True
                    else:
                        _steps_pg.append("resultado salvo no histórico")

                    # Passo 2: Atualizar tabela local
                    _liga_key_pg = {v: k for k, v in LIGA_DISPLAY_NAMES.items()}.get(_liga_str_pg)
                    _tabela_str_pg = None
                    if not _abort_pg:
                        try:
                            _tabela_path_pg = f"data/tabelas/{_liga_key_pg}.txt"
                            _proc_pg = TableProcessor()
                            with open(_tabela_path_pg, 'r', encoding='utf-8') as _f_pg:
                                _proc_pg.load_from_text(_f_pg.read())
                            _proc_pg.update_with_multiple_results([_result_pg])
                            _proc_pg.sort_table()
                            _tabela_str_pg = _proc_pg.to_text()
                            with open(_tabela_path_pg, 'w', encoding='utf-8') as _f_pg:
                                _f_pg.write(_tabela_str_pg)
                            _steps_pg.append("tabela atualizada")
                        except Exception as _e_tab_pg:
                            st.error(f"❌ Erro ao atualizar tabela: {_e_tab_pg}")
                            _abort_pg = True

                    # Passo 3: Fechar rodada (posicoes.csv)
                    _current_md_pg = None
                    _data_fim_pg = None
                    if not _abort_pg:
                        try:
                            from datetime import date as _date_cls_pg
                            _today_pg = _date_cls_pg.today()
                            _md_map_pg = detect_matchdays(_liga_str_pg)
                            if not _md_map_pg:
                                st.error("❌ Nenhum dado histórico encontrado para fechar rodada.")
                                _abort_pg = True
                            else:
                                for _md_num_pg in sorted(_md_map_pg.keys(), reverse=True):
                                    _last_date_pg = max(
                                        _date_cls_pg.fromisoformat(d)
                                        for d in _md_map_pg[_md_num_pg]
                                    )
                                    if _last_date_pg <= _today_pg:
                                        _current_md_pg = _md_num_pg
                                        _data_fim_pg = _last_date_pg.strftime("%Y-%m-%d")
                                        break
                                if _current_md_pg is None:
                                    st.error("❌ Nenhum matchday passado encontrado para registrar.")
                                    _abort_pg = True
                                else:
                                    # Usa a tabela já atualizada no Passo 2 (fonte
                                    # centralizada) em vez de recalcular do zero a
                                    # partir do historico.csv — evita divergência
                                    # em relação à tabela oficial (ex.: deduções de
                                    # pontos ou correções manuais já aplicadas).
                                    _positions_pg = {
                                        team.name: team.position for team in _proc_pg.teams
                                    }
                                    append_matchday_positions(
                                        _liga_str_pg, _positions_pg, _data_fim_pg,
                                    )
                                    _steps_pg.append(f"rodada fechada (data fim: {_data_fim_pg})")
                        except Exception as _e_pos_pg:
                            st.error(f"❌ Erro ao fechar rodada: {_e_pos_pg}")
                            _abort_pg = True

                    # Passo 4: Push para GitHub (commit único)
                    if not _abort_pg:
                        try:
                            if 'GITHUB_TOKEN' not in st.secrets or 'GITHUB_REPO' not in st.secrets:
                                st.error("❌ Configure GITHUB_TOKEN e GITHUB_REPO em .streamlit/secrets.toml")
                                _abort_pg = True
                            else:
                                _github_pg = GitHubHandler(
                                    token=st.secrets['GITHUB_TOKEN'],
                                    repo=st.secrets['GITHUB_REPO']
                                )
                                _data_pg_str = date.today().strftime("%Y-%m-%d")
                                _commit_pg = f"Placar — {_pg['mandante']} {_pg['placar_str']} {_pg['visitante']} ({_data_pg_str})"
                                with open("data/historico.csv", 'r', encoding='utf-8') as _fh_pg:
                                    _hist_content_pg = _fh_pg.read()
                                with open("data/posicoes.csv", 'r', encoding='utf-8') as _fp_pg:
                                    _pos_content_pg = _fp_pg.read()
                                _ok_pg = _github_pg.update_files(
                                    files=[
                                        {"path": f"data/tabelas/{_liga_key_pg}.txt",
                                         "content": _tabela_str_pg},
                                        {"path": "data/historico.csv", "content": _hist_content_pg},
                                        {"path": "data/posicoes.csv", "content": _pos_content_pg},
                                    ],
                                    message=_commit_pg,
                                )
                                if _ok_pg:
                                    _steps_pg.append("enviado ao GitHub")
                                    carregar_tabela_github.clear()
                                    try:
                                        rebuild_for_liga(_liga_str_pg)
                                        _steps_pg.append("estatísticas atualizadas")
                                    except Exception:
                                        pass
                                else:
                                    st.error("❌ Falha ao enviar arquivos para o GitHub.")
                                    _abort_pg = True
                        except Exception as _e_gh_pg:
                            st.error(f"❌ Erro ao enviar para GitHub: {_e_gh_pg}")
                            _abort_pg = True

                    # Passo 5: Feedback
                    if not _abort_pg:
                        st.success("✅ " + " · ".join(_steps_pg))

elif modo == "📰 Gerar Notícia":
    # MODO NOTÍCIA
    st.header("📰 Gerador de Notícias")
    
    # Seleção da liga
    liga_noticia = st.selectbox(
        "Escolha a Liga",
        ["Premier League", "Championship"]
    )
    
    # Mapear para chave
    liga_key_map = {
        "Premier League": "premierleague",
        "Championship": "championship"
    }
    liga_key = liga_key_map[liga_noticia]
    
    # Input da manchete
    manchete = st.text_area(
        "Digite a manchete",
        placeholder="Ex: JOGADOR X CONTRATADO",
        height=100,
        help="O texto será automaticamente dividido em linhas balanceadas se for muito longo"
    )
    
    # Upload de imagem de fundo (NOVO)
    background = st.file_uploader(
        "Upload da imagem de fundo (opcional)", 
        type=["png", "jpg", "jpeg", "webp", "avif"]
    )
    
    # Alinhamento do background (NOVO)
    alinhamento = st.radio(
        "Alinhamento da imagem de fundo:", 
        ["Centro", "Esquerda", "Direita"], 
        horizontal=True
    )
    
    if st.button("🖼️ Gerar Notícia", type="primary"):
        if not manchete.strip():
            st.error("❌ Digite uma manchete!")
        else:
            try:
                # Salvar background temporário se foi enviado
                bg_path = None
                if background:
                    _bg_img = Image.open(background)
                    if _bg_img.size[0] * _bg_img.size[1] > Image.MAX_IMAGE_PIXELS:
                        st.error("Imagem muito grande. Use uma imagem com menos de 100 MP.")
                        st.stop()
                    _bg_img.convert("RGBA").save("temp_bg_noticia.png", format="PNG")
                    bg_path = "temp_bg_noticia.png"

                generator = NewsGenerator()

                img = generator.generate_news_image(
                    league=liga_key,
                    headline=manchete,
                    background=bg_path,
                    alinhamento=alinhamento
                )
                
                st.image(img, caption="Notícia Gerada")
                
                # Salvar como PNG
                img.save("noticia.png", format="PNG")
                
                with open("noticia.png", "rb") as f:
                    # Nome do arquivo baseado na manchete (primeiras palavras)
                    palavras = manchete.split()[:3]
                    nome_arquivo = "-".join(palavras).replace(" ", "-") + ".png"
                    
                    st.download_button(
                        "📥 Baixar Notícia",
                        f,
                        file_name=nome_arquivo,
                        width='stretch'
                    )
                
                # Limpar arquivo temporário
                if bg_path and os.path.exists(bg_path):
                    os.remove(bg_path)
            
            except Exception as e:
                st.error(f"❌ Erro ao gerar notícia: {str(e)}")
elif modo == "🏆 Gerar Copa":
    # MODO COPA
    st.header("🏆 Gerador de Copas")
    
    # Seleção da copa
    copa_selecionada = st.selectbox(
        "Escolha a Copa",
        ["FA Cup", "EFL Cup"]
    )
    
    copa_key = "facup" if copa_selecionada == "FA Cup" else "eflcup"
    
    # Título da fase
    titulo_fase = st.text_input(
        "Título da Fase",
        placeholder="Ex: 3ª RODADA - RESULTADOS",
        help="Texto que aparecerá no topo da imagem"
    )
    
    # Input dos resultados
    resultados_texto = st.text_area(
        "Cole os resultados (um por linha)",
        placeholder="POR 1-0 SOU\nCOV 2-1 WAT\nHUL D-D MID",
        height=200,
        help="Formato: ABV 1-0 XYZ. Use D-D para jogos futuros, ADI. para adiados, ABD. para abandonados"
    )
    
    if st.button("🖼️ Gerar Imagens da Copa", type="primary"):
        if not titulo_fase.strip():
            st.error("❌ Digite um título para a fase!")
        elif not resultados_texto.strip():
            st.error("❌ Insira pelo menos um resultado!")
        else:
            try:
                # Parse dos resultados
                from utils.results_parser import ResultsParser
                parser = ResultsParser()
                resultados = parser.parse_multiple_results(resultados_texto)
                
                if not resultados:
                    st.error("❌ Nenhum resultado válido encontrado! Verifique o formato.")
                else:
                    st.success(f"✅ {len(resultados)} resultado(s) processado(s)!")
                    
                    # Gerar imagens
                    generator = CupGenerator()
                    images = generator.generate_cup_images(
                        cup=copa_key,
                        results=resultados,
                        title=titulo_fase
                    )
                    
                    # SALVAR NA SESSÃO (para não perder após download)
                    st.session_state['imagens_copa_geradas'] = images
                    st.session_state['copa_selecionada'] = copa_selecionada
                    _titulo_up = titulo_fase.upper()
                    if "SORTEIO" in _titulo_up:
                        st.session_state['copa_tipo_arquivo'] = "Sorteio"
                    elif "RESULTADOS" in _titulo_up:
                        st.session_state['copa_tipo_arquivo'] = "Resultado"
                    else:
                        st.session_state['copa_tipo_arquivo'] = ""
                    
                    st.success(f"✅ {len(images)} imagem(ns) gerada(s)!")
            
            except Exception as e:
                st.error(f"❌ Erro ao gerar imagens: {str(e)}")
                import traceback
                with st.expander("Ver detalhes do erro"):
                    st.code(traceback.format_exc())

    # ========================================================
    # MOSTRAR E BAIXAR IMAGENS (FORA DO BOTÃO)
    # ========================================================
    if 'imagens_copa_geradas' in st.session_state:
        st.divider()
        st.subheader("📸 Imagens Geradas")
        
        images = st.session_state['imagens_copa_geradas']
        copa_nome = st.session_state.get('copa_selecionada', 'Copa')
        copa_tipo = st.session_state.get('copa_tipo_arquivo', '')
        copa_prefixo = copa_nome.replace(' ', '-') + (f"-{copa_tipo}" if copa_tipo else "")
        
        # BOTÃO PARA BAIXAR TODAS DE UMA VEZ
        if len(images) > 1:
            import io
            import zipfile
            
            # Criar ZIP em memória
            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for idx, img in enumerate(images, start=1):
                    # Salvar imagem em buffer
                    img_buffer = io.BytesIO()
                    img.save(img_buffer, format="PNG")
                    img_buffer.seek(0)
                    
                    # Adicionar ao ZIP
                    filename = f"{copa_prefixo}-{idx}.png"
                    zip_file.writestr(filename, img_buffer.getvalue())
            
            zip_buffer.seek(0)
            
            st.download_button(
                "📦 Baixar Todas as Imagens (ZIP)",
                zip_buffer,
                file_name=f"{copa_prefixo}-todas.zip",
                mime="application/zip",
                width='stretch',
                type="primary"
            )
            
            st.divider()
        
        # Mostrar cada imagem individualmente
        for idx, img in enumerate(images, start=1):
            st.image(img, caption=f"Imagem {idx} de {len(images)}")
            
            # Salvar temporariamente
            filename = f"copa_{idx}.png"
            img.save(filename, format="PNG")
            
            # Botão de download individual
            with open(filename, "rb") as f:
                st.download_button(
                    f"📥 Baixar Imagem {idx}",
                    f,
                    file_name=f"{copa_prefixo}-{idx}.png",
                    mime="image/png",
                    width='stretch',
                    key=f"download_copa_{idx}"  # ← Key única evita conflitos
                )
            
            if idx < len(images):
                st.divider()
elif modo == "📈 Estatísticas":
    render_stats_mode()
else:
    # MODO TABELA COM RESULTADOS
    render_table_mode()