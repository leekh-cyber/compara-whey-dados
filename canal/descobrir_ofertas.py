"""
Descobre ofertas novas do Mercado Livre (qualquer categoria) e gera os posts com o SEU link.

Fonte: pagina de ofertas do Mercado Livre no Promobit (comunidade de promocoes), que lista
as ofertas mais recentes com preco, preco anterior e engajamento.

Caminho de cada oferta (engenharia reversa):
  Promobit /promocoes/loja/mercado-livre/  (JSON __NEXT_DATA__ com as ofertas)
    -> /Redirect/to/<id>/                    (pagina que contem o meli.la do Promobit)
    -> meli.la -> pagina social do ML        (produto em destaque: URL, preco atual)
    -> ml_afiliado gera o SEU meli.la a partir da URL do produto
    -> gerar_post monta o texto no formato do canal

O preco e conferido no proprio ML na hora: se a oferta ja acabou, nao posta.

Uso:
  python descobrir_ofertas.py              # mostra os posts e coloca em fila_posts.txt
  python descobrir_ofertas.py --enviar     # tambem posta no Canal (Whapi)
  python descobrir_ofertas.py --listar     # so lista as ofertas encontradas, sem gerar links

Com o PC desligado (GitHub Actions do repositorio compara-whey-dados, pasta canal/):
  python descobrir_ofertas.py --abastecer  # PC: gera os links do ML e deixa os posts prontos na fila da nuvem
  python descobrir_ofertas.py --nuvem --enviar   # nuvem: cupom, Shopee e os posts do ML que estao na fila
O link meli.la so sai do Chrome logado deste PC; o resto roda na nuvem, que e quem posta.
"""
import argparse
import base64
import ctypes
import json
import math
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

import cupons
import shopee
from gerar_post import enviar_whapi, extrair, montar_post

PASTA = os.path.dirname(os.path.abspath(__file__))
ARQ_VISTAS = os.path.join(PASTA, "ofertas_vistas.json")
ARQ_FILA = os.path.join(PASTA, "fila_posts.txt")
FONTE = "https://www.promobit.com.br/promocoes/loja/mercado-livre/"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"

# ---- Filtros (ajuste a vontade) ----
DESCONTO_MINIMO = 0.25      # so ofertas com >= 25% de desconto
PRECO_MINIMO = 15.0         # ignora itens muito baratos
IDADE_MAXIMA_HORAS = 6      # so ofertas publicadas nas ultimas N horas
MAX_POSTS_POR_RODADA = 3    # quantos posts no maximo por execucao
TOLERANCIA_PRECO = 0.05     # aceita o preco atual no ML ate 5% acima do anunciado
DESCONTO_SUSPEITO = 0.60    # acima disso o "De" costuma ser inflado: o post sai sem o "De"
DESCONTO_RESERVA = 0.15     # sem oferta nova: aceita desconto menor, conferido no preco atual do ML
DIAS_REPOST = 3             # sem oferta nova: reposta achados publicados ha mais de N dias
DOBRAR_DESDE = "2026-11-08"  # a partir desta data, com --enviar: 2 achados por rodada e ate 10 cupons por dia
CATEGORIAS_BLOQUEADAS = {"aplicativos-e-software"}  # ex.: {"bebidas"}
PAUSA_ENTRE_POSTS = 60      # segundos entre posts no Canal (--enviar)
# Promobit: em 14/11/2026 rajadas de /Redirect/to/ levaram a 429 seguidos por dias neste PC
PAUSA_PROMOBIT = 8          # segundos entre dois /Redirect/to/ seguidos
MAX_REDIRECTS_RODADA = 10   # ofertas avaliadas por rodada do PC, no maximo
PAUSA_APOS_429_MIN = 120    # depois de um 429, o PC fica N minutos sem pedir ao Promobit
DESCONTO_CUPOM_MAXIMO = 0.40  # cupom sem regras conhecidas: aceita o preco do Promobit ate 40% abaixo do ML
ARQ_429 = os.path.join(PASTA, "promobit_429.txt")
# Link dos posts de cupom: o seu perfil social de afiliado (link da pagina inicial do ML nao paga comissao)
LINK_CUPONS = "https://www.mercadolivre.com.br/social/ferreiradasilvaalex61"

# ---- Nuvem ----
REPO = "leekh-cyber/compara-whey-dados"
ARQ_FILA_ML = os.path.join(PASTA, "fila_ml.json")  # na nuvem: lida do repositorio
REPO_VISTAS = "canal/ofertas_vistas.json"          # so a nuvem grava (ela e quem posta)
REPO_FILA_ML = "canal/fila_ml.json"                # so o PC grava
# Desde 07/12/2026 a nuvem confere o preco no ML (pelo link meli.la) antes de postar: a fila pode ser
# grande e durar mais, e o PC so precisa ficar ligado algumas horas por dia para gerar os links.
FILA_ALVO = 40              # posts do ML prontos na fila
FILA_HORAS = 48             # post da fila mais velho que isso nao sai
FILA_SEM_CONFERIR_H = 12    # se a nuvem nao conseguir ler o ML, so sai sem conferencia o post mais novo que isso
FOLGA_CONFERIR_FILA = 3     # por rodada, a nuvem confere no maximo (posts a fazer + N) itens da fila
ACHADOS_POR_DIA = 50        # teto de achados da nuvem (os cupons tem o proprio)
INTERVALO_MINIMO_NUVEM = 20  # minutos: dois disparos proximos (cron-job.org e a agenda do GitHub) viram uma rodada
HORARIO_NUVEM = (8, 23)     # a nuvem so posta das 8h as 22h59

# ---- Grupos de nicho (desde 09/12/2026): mesmo robo, outro registro, outra fila e outro destino ----
# PC: o --abastecer do canal geral chama em seguida o --abastecer de cada nicho (mesma tarefa agendada).
# Nuvem: canal.yml roda "--nuvem --nicho carro" depois da rodada do canal geral. Sem destino, o nicho nao posta.
NICHOS = {
    "carro": {
        "fonte": "https://www.promobit.com.br/promocoes/pecas-e-acessorios-para-automoveis/",
        "categoria": "pecas-e-acessorios-para-automoveis",
        # ofertas de outras categorias que tambem sao de carro (ex.: produto de limpeza em "casa")
        "palavras": re.compile(
            r"automotiv|veicular|\bcarros?\b|\bpneus?\b|\bfar[oó]is\b|\bfarol\b|palheta|limpador de para|para-?brisa"
            r"|\bcera (automotiva|l[ií]quida|em pasta)|vonixx|vintex|\bpolidor|\bpoliment|\bextintor|\bmacaco (hidr|sanfona|jacar)"
            r"|\bcalibrador|compressor de ar|\bestepe|central multim[ií]dia|alto[- ]falante|subwoofer automotivo|\bdash ?cam"
            r"|c[aâ]mera de r[eé]|sensor de estacionamento|\bengate\b|capa (para |de )?banco|\b[oó]leo (de )?motor"
            r"|\baditivo (de |para )?radiador|fluido de freio|\bvelas? de igni|filtro de (ar|[oó]leo|combust[ií]vel)"
            r"|\bmoura\b|\bheliar\b|lava ?jato|\bshampoo automotivo|\bpretinho|\bcheirinho", re.I),
        "excluir": re.compile(r"caix(a|inha) (caixinha )?de som|\balaxe|\balexa|[aá]rvore de natal|\bla[cç]o\b|infantil|brinquedo|controle remoto|miniatura|hot ?wheels|\blego\b|carrinho de"
                              r"|\bbeb[eê]\b|\bmoto(cicleta)? el[eé]trica infantil", re.I),
        "achados_por_dia": 20,      # escolha do usuario: ~10 ofertas novas por dia + reposts com desconto real
        "idade_horas": 30,          # o nicho tem poucas ofertas: aceita as do ultimo dia e pouco
        "max_redirects": 4,         # pedidos ao Promobit por rodada do PC, alem dos do canal geral
        "max_abastecer": 2,         # posts do ML por rodada do PC
        "destinos_env": "WHAPI_DESTINOS_CARRO",
    },
}
NICHO = None                # nicho em uso nesta execucao (None = canal geral)
_NICHO_PAGINA = {}


def usar_nicho(nome):
    """Troca registro, fila, fontes, limites e destino para o nicho. Devolve False se ele nao tem destino."""
    global NICHO, ARQ_VISTAS, ARQ_FILA, REPO_VISTAS, REPO_FILA_ML, ARQ_FILA_ML, ACHADOS_POR_DIA, ACHADOS_PICO
    global IDADE_MAXIMA_HORAS, MAX_REDIRECTS_RODADA
    NICHO = NICHOS[nome]
    ARQ_VISTAS = os.path.join(PASTA, f"ofertas_vistas_{nome}.json")
    ARQ_FILA = os.path.join(PASTA, f"fila_posts_{nome}.txt")
    REPO_VISTAS = f"canal/ofertas_vistas_{nome}.json"
    REPO_FILA_ML = f"canal/fila_ml_{nome}.json"
    ARQ_FILA_ML = os.path.join(PASTA, f"fila_ml_{nome}.json")
    ACHADOS_POR_DIA = ACHADOS_PICO = NICHO["achados_por_dia"]
    IDADE_MAXIMA_HORAS = NICHO["idade_horas"]
    MAX_REDIRECTS_RODADA = NICHO["max_redirects"]
    destinos = os.environ.get(NICHO["destinos_env"], "").strip()
    # o whapi.py le WHAPI_DESTINOS: sem destino proprio, o nicho cairia no canal geral
    os.environ["WHAPI_DESTINOS"] = destinos
    return bool(destinos)


def do_nicho(o):
    return o["categoria"] == NICHO["categoria"] or bool(NICHO["palavras"].search(o["titulo"])
                                                         and not NICHO["excluir"].search(o["titulo"]))


def ofertas_da_rodada(pp, loja):
    """Ofertas da loja na pagina dela; no nicho, so as do nicho, mais as da pagina da categoria do nicho."""
    lista = ofertas_promobit(pp, loja)
    if not NICHO:
        return lista
    lista = [o for o in lista if do_nicho(o)]
    if "pp" not in _NICHO_PAGINA:
        try:
            _NICHO_PAGINA["pp"] = next_data(baixar(NICHO["fonte"], tentativas=2))
        except (OSError, RuntimeError, ValueError) as e:
            print(f"Pagina da categoria do nicho: ERRO {e}")
            _NICHO_PAGINA["pp"] = None
    if _NICHO_PAGINA["pp"]:
        ids = {o["id"] for o in lista}
        lista += [o for o in ofertas_promobit(_NICHO_PAGINA["pp"], loja)
                  if o["id"] not in ids and not NICHO["excluir"].search(o["titulo"])]
    return lista


# ---- Datas comemorativas e grandes promocoes (datas.json) ----
ARQ_DATAS = os.path.join(PASTA, "datas.json")
ACHADOS_PICO = 80           # teto de achados nos dias de pico ("pico": true)
ACHADOS_POR_RODADA_PICO = 3  # 29 rodadas x 3 alcancam o teto de pico
HORA_AVISOS = 9             # contagem, vespera e aviso do dia saem a partir desta hora (1 por dia por campanha)
SELO = ""                   # selo da campanha no topo dos achados; so a rodada da nuvem liga

# ---- Ofertas encerradas: o post e editado (o Canal aceita editar posts antigos) ----
ENCERRADA = "❌ *OFERTA ENCERRADA*\n_O preço subiu ou o produto esgotou._"
CUPOM_ENCERRADO = "❌ *CUPOM ENCERRADO*\n_Venceu ou esgotou._"
FONTE_CUPONS = "https://www.promobit.com.br/cupons/loja/mercado-livre/"  # so os cupons no ar (40)
HORAS_CONFERIR = 48         # confere os achados postados nas ultimas N horas
CONFERIR_SHOPEE_H = 3       # nuvem: cada post da Shopee e conferido de N em N horas
CONFERIR_ML_H = 6           # nuvem: cada post do ML e conferido de N em N horas (pelo link meli.la)
MAX_CONFERIR_SHOPEE = 15    # por rodada da nuvem
MAX_CONFERIR_ML = 6         # por rodada da nuvem
REPO_ENCERRAR_ML = "canal/encerrar_ml.json"        # ate 07/12/2026 o PC gravava; a nuvem ainda le o que sobrou
ARQ_ENCERRAR_ML = os.path.join(PASTA, "encerrar_ml.json")  # na nuvem: lida do repositorio


def baixar(url, tentativas=1):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR",
                                               "Referer": "https://www.promobit.com.br/"})
    for tentativa in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", errors="replace")
        except OSError:
            if tentativa == tentativas - 1:
                raise
            time.sleep(10)


def next_data(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise RuntimeError("Promobit sem __NEXT_DATA__ (o site mudou?)")
    return json.loads(m.group(1))["props"]["pageProps"]


def ofertas_promobit(pp, loja="mercado-livre"):
    offs = pp["serverOffers"]["offers"]
    agora = datetime.now(timezone.utc)
    lista = []
    for o in offs:
        if o.get("offerPriceType") != "NORMAL" or o.get("storeParam") != loja:
            continue
        preco, antes = float(o.get("offerPrice") or 0), float(o.get("offerOldPrice") or 0)
        publicado = datetime.strptime(o["offerPublished"], "%Y-%m-%dT%H:%M:%S%z")
        lista.append({
            "id": str(o["offerId"]),
            "titulo": o["offerTitle"],
            "preco": preco,
            "antes": antes,
            "desconto": (1 - preco / antes) if antes > preco > 0 else 0,
            "categoria": o.get("categorySlug") or "",
            "cupom": o.get("offerCoupon") or "",
            "engajamento": o.get("offerEngagementScore") or 0,
            "horas": (agora - publicado).total_seconds() / 3600,
        })
    return lista


_REDIRECTS = {"feitos": 0, "ultimo": 0.0}


def link_do_promobit(id_oferta):
    """A pagina /Redirect/to/<id>/ contem o meli.la (de afiliado do Promobit) do produto.
    Espera PAUSA_PROMOBIT segundos desde o pedido anterior, para nao disparar o limite do site."""
    espera = _REDIRECTS["ultimo"] + PAUSA_PROMOBIT - time.time()
    if espera > 0:
        time.sleep(espera)
    _REDIRECTS["feitos"] += 1
    _REDIRECTS["ultimo"] = time.time()
    m = re.search(r'https://meli\.la/[A-Za-z0-9]+', baixar(f"https://www.promobit.com.br/Redirect/to/{id_oferta}/"))
    return m.group(0) if m else None


def promobit_em_pausa():
    """Minutos que ainda faltam da pausa depois de um 429 do Promobit (0 = liberado)."""
    try:
        with open(ARQ_429, encoding="utf-8") as f:
            quando = datetime.fromisoformat(f.read().strip())
    except (OSError, ValueError):
        return 0
    return max(0, PAUSA_APOS_429_MIN - int((datetime.now() - quando).total_seconds() // 60))


def internet_ok():
    try:
        socket.create_connection(("www.promobit.com.br", 443), timeout=5).close()
        return True
    except OSError:
        return False


def limite_de_pedidos(e):
    """HTTP 429: o site pediu para esperar. A rodada para em vez de insistir nas outras ofertas
    (insistir mantem o bloqueio); a proxima rodada tenta de novo. Diz qual site recusou."""
    if isinstance(e, urllib.error.HTTPError) and e.code == 429:
        site = urllib.parse.urlsplit(e.filename or "").hostname or "site desconhecido"
        print(f"   {site} pediu para esperar (429): rodada encerrada, a proxima tenta de novo")
        if "promobit" in site and os.name == "nt":  # so o PC pausa; a nuvem tem outro endereco
            with open(ARQ_429, "w", encoding="utf-8") as f:
                f.write(datetime.now().isoformat())
            print(f"   o PC fica {PAUSA_APOS_429_MIN} min sem pedir ao Promobit")
        return True
    return False


def preparar_ao_acordar(segundos=120):
    """Quando a tarefa acorda o PC: impede que ele volte a dormir durante a rodada e espera o Wi-Fi voltar."""
    if os.name != "nt":
        return
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    fim = time.time() + segundos
    while time.time() < fim:
        if internet_ok():
            return
        time.sleep(5)


def carregar_vistas():
    try:
        with open(ARQ_VISTAS, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def salvar_vistas(vistas):
    limite = (datetime.now() - timedelta(days=30)).isoformat()
    vistas = {k: v for k, v in vistas.items() if v.get("quando", "") >= limite}
    # texto, foto e ids dos posts so servem para editar posts recentes; sem isso o registro passou de 1 MB (30/11/2026)
    velho = (datetime.now() - timedelta(hours=HORAS_CONFERIR + 24)).isoformat()
    for v in vistas.values():
        if v.get("quando", "") < velho:
            for campo in ("texto", "imagem", "msgs", "msg", "conferido"):
                v.pop(campo, None)
    with open(ARQ_VISTAS, "w", encoding="utf-8") as f:
        json.dump(vistas, f, ensure_ascii=False, indent=1)


def publicar(texto, imagem, rotulo, enviar, registro=None):
    """registro: a entrada do achado em vistas; guarda o id do post e o texto para editar se a oferta acabar."""
    if SELO and rotulo.startswith(("achado", "repost")):
        texto = f"{SELO}\n\n{texto}"
    print(f"\n===== POST ({rotulo}) =====\n{texto}")
    with open(ARQ_FILA, "a", encoding="utf-8") as f:
        f.write(f"### {time.strftime('%Y-%m-%d %H:%M')} | {rotulo}\n{texto}\n\n")
    if enviar:
        try:
            from whapi import postar_em_todos
            ids = postar_em_todos(texto, imagem)  # grupo e Canal espelhado (whapi.destinos)
            if registro is not None and ids:
                # msgs: id do post em cada destino, para editar quando a oferta ou o cupom acabar
                registro.update(msg=next(iter(ids.values())), msgs=ids, texto=texto, imagem=imagem)
                registro.pop("encerrada", None)
                registro.pop("conferido", None)
            time.sleep(PAUSA_ENTRE_POSTS)
        except BaseException as e:
            print(f"ERRO ao enviar: {e}")


FEMININO = re.compile(r"femin|\bmulher|\bvestido|\bsuti[aã]|\bcalcinha|\bbatom|\bmaquiagem", re.I)
MASCULINO = re.compile(r"masculin|\bhomem\b|\bhomens\b|\bcueca|\bbarba\b|\bbarbeador", re.I)


def publico(titulo, categoria=""):
    """feminino, masculino ou None (geral, unissex ou os dois no mesmo titulo)."""
    texto = f"{titulo} {categoria}"
    f, m = bool(FEMININO.search(texto)), bool(MASCULINO.search(texto))
    return None if f == m else "feminino" if f else "masculino"


def carregar_datas():
    try:
        with open(ARQ_DATAS, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def campanha(dia=None):
    """(campanha, "dia" ou "esquenta") de hoje, ou (None, None). O dia real vence o esquenta; entre iguais, a mais curta."""
    dia = (dia or datetime.now().date()).isoformat()
    achadas = []
    for c in carregar_datas():
        ini, fim = date.fromisoformat(c["inicio"]), date.fromisoformat(c["fim"])
        if c["inicio"] <= dia <= c["fim"]:
            achadas.append((0, (fim - ini).days, c, "dia"))
        elif c.get("esquenta", c["inicio"]) <= dia < c["inicio"]:
            achadas.append((1, (ini - date.fromisoformat(c["esquenta"])).days, c, "esquenta"))
    if not achadas:
        return None, None
    _, _, c, fase = min(achadas, key=lambda x: (x[0], x[1]))
    return c, fase


def na_campanha(titulo, categoria=""):
    """0 = combina com a campanha de hoje (palavras ou publico) e vai na frente, 1 = nao. Sem campanha, tudo 0."""
    c, _ = campanha()
    if not c or not (c.get("palavras") or c.get("publico")):
        return 0
    if c.get("palavras") and re.search(c["palavras"], f"{titulo} {categoria}", re.I):
        return 0
    return 0 if c.get("publico") and publico(titulo, categoria) == c["publico"] else 1


def avisos_do_dia(dia=None):
    """[(chave, texto)] de contagem regressiva, vespera e dia das campanhas. "vespera"/"dia" null no datas.json desliga."""
    dia = dia or datetime.now().date()
    avisos = []
    for c in carregar_datas():
        falta = (date.fromisoformat(c["inicio"]) - dia).days
        nome = c["nome"]
        if falta == 0:
            texto = c.get("dia", f"🛍️ *Hoje é {nome}!*\n\nAs melhores ofertas saem aqui o dia todo.\n\n"
                                 "🔔 Ative as notificações para não perder.")
        elif falta == 1:
            texto = c.get("vespera", f"🚨 *Amanhã é {nome}!*\n\nAs ofertas vão sair aqui o dia todo.\n\n"
                                     "🔔 Ative as notificações para não perder.")
        elif (falta > 1 and c.get("contagem") and c.get("esquenta", c["inicio"]) <= dia.isoformat()
              and falta <= c.get("contagem_dias", falta)):
            texto = (f"⏳ *Faltam {falta} dias para {c.get('artigo', 'o')} {nome}!*\n\n"
                     f"O esquenta já começou: os achados com o selo {c.get('selo_esquenta', '')} saem aqui todos os dias.\n\n"
                     "🔔 Ative as notificações para não perder.")
        else:
            continue
        if texto:
            avisos.append((f"aviso:{nome}:{dia.isoformat()}", texto))
    return avisos


def publico_da_vez(vistas):
    """Alterna mulher e homem: a vez e do publico oposto ao ultimo achado com genero.
    Campanha com publico (ex.: Dia das Maes) fixa a vez nesse publico."""
    c, _ = campanha()
    if c and c.get("publico"):
        return c["publico"]
    postados = [v for v in vistas.values() if v.get("link") and (v.get("publico") or publico(v.get("titulo", "")))]
    if not postados:
        return "feminino"
    ultimo = max(postados, key=lambda v: v.get("quando", ""))
    return "masculino" if (ultimo.get("publico") or publico(ultimo.get("titulo", ""))) == "feminino" else "feminino"


def prioridade(p, vez):
    """0 = publico da vez, 1 = o outro genero, 2 = geral."""
    return 2 if p is None else 0 if p == vez else 1


def ja_postado(vistas, link, produto, ignorar=None):
    """O Promobit pode publicar o mesmo produto como ofertas diferentes: compara o link e o produto, nao so o id."""
    limite = (datetime.now() - timedelta(days=DIAS_REPOST)).isoformat()
    return any(k != ignorar and v.get("link") and v.get("quando", "") >= limite
               and (v["link"] == link or (produto and v.get("produto") == produto))
               for k, v in vistas.items())


def desconto_real(d):
    """O desconto vale para a reserva e a repostagem so se aparecer no preco atual do ML e nao parecer inflado."""
    return bool(d["de"] and d["por"]) and DESCONTO_RESERVA <= 1 - d["por"] / d["de"] <= DESCONTO_SUSPEITO


def repostar(vistas, quantos, enviar):
    """Ultimo recurso da rodada: reposta os achados mais antigos que ainda estao com desconto."""
    limite = (datetime.now() - timedelta(days=DIAS_REPOST)).isoformat()
    antigas = [(k, v) for k, v in vistas.items()
               if v.get("link") and v.get("quando", "") < limite and v.get("loja") != "shopee"]
    feitos = 0
    vez = publico_da_vez(vistas)
    antigas.sort(key=lambda i: (prioridade(i[1].get("publico") or publico(i[1].get("titulo", "")), vez), i[1]["quando"]))
    for k, v in antigas:
        if feitos >= quantos:
            break
        try:
            d = extrair(v["link"])
        except OSError as e:
            print(f"[{k}] ERRO: {e}")
            if limite_de_pedidos(e) or not internet_ok():
                break
            continue
        except SystemExit as e:
            print(f"[{k}] repostagem: {e}; pulando")
            continue
        if not desconto_real(d) or ja_postado(vistas, v["link"], d["produto"], ignorar=k):
            continue
        v["quando"] = datetime.now().isoformat()
        v["produto"] = d["produto"]
        v["preco"] = d["por"]
        feitos += 1
        publicar(montar_post(d, v["link"]), d["imagem"], f"repost | {v['titulo'][:50]}", enviar, registro=v)
    return feitos


def filtrar(todas, vistas, listar):
    """Separa as ofertas em candidatas (filtros normais) e folga (reserva), melhores primeiro."""
    candidatas = []
    folga = []
    for o in todas:
        motivo = None
        if o["id"] in vistas:
            motivo = "ja vista"
        elif o["desconto"] < DESCONTO_MINIMO:
            motivo = f"desconto {o['desconto'] * 100:.0f}%"
        elif o["preco"] < PRECO_MINIMO:
            motivo = "preco baixo"
        elif o["horas"] > IDADE_MAXIMA_HORAS:
            motivo = f"antiga ({o['horas']:.0f}h)"
        elif o["categoria"] in CATEGORIAS_BLOQUEADAS:
            motivo = "categoria bloqueada"
        if listar or not motivo:
            print(f"{'OK ' if not motivo else '-- '} {o['desconto'] * 100:3.0f}% R${o['preco']:>8.2f} {o['horas']:4.1f}h "
                  f"{o['categoria'][:18]:18} | {o['titulo'][:55]}" + (f"  ({motivo})" if motivo else ""))
        if not motivo:
            candidatas.append(o)
        elif (motivo.startswith(("desconto", "antiga")) and o["desconto"] >= DESCONTO_RESERVA
              and o["preco"] >= PRECO_MINIMO and o["categoria"] not in CATEGORIAS_BLOQUEADAS):
            folga.append(o)

    # melhores primeiro: mais desconto, depois mais engajamento
    ordem = lambda o: (o["desconto"], o["engajamento"])
    candidatas.sort(key=ordem, reverse=True)
    folga.sort(key=ordem, reverse=True)
    return candidatas, folga


def cota_shopee(vistas, total):
    """Com 2 ou mais posts por rodada, divide entre as lojas; com 1, reveza com o ultimo achado postado.
    No dia de campanha com "foco": "shopee" (11.11, 12.12), a Shopee fica com todos menos 1."""
    if total >= 2:
        c, fase = campanha()
        return total - 1 if c and fase == "dia" and c.get("foco") == "shopee" else total // 2
    postados = [v for v in vistas.values() if v.get("link")]
    if not postados:
        return 1
    return 0 if max(postados, key=lambda v: v.get("quando", "")).get("loja") == "shopee" else 1


# A lista da API nao tem a curadoria que o Promobit fazia: nota, vendas e assunto sao conferidos aqui
NOTA_MINIMA_SHOPEE = 4.5
VENDAS_MINIMAS_SHOPEE = 100
VARIACAO_MAXIMA_SHOPEE = 2      # preco maximo ate 2x o minimo (evita isca: variacao barata que nao e o produto)
DIAS_REPETIR_SHOPEE = 7         # canal geral: so repete o mesmo produto depois de N dias (nicho: DIAS_REPOST)
BLOQUEADOS_SHOPEE = re.compile(
    r"\bsexy?\b|sexual|er[oó]tic|vibrador|lubrificante [ií]ntim|preservativ|camisinha|[ií]ntim[ao]s?\b|virilha"
    r"|canivete|\barmas?\b|airsoft|muni[cç][aã]o|\btaser|spray de pimenta|cigarr|\bvape|narguil|tabaco|\bbong\b"
    r"|emagrec|detox|mounjaro|ozempic|termog[eê]nic|testoster|horm[oô]ni|rem[eé]dio|comprimido|minoxidil"
    r"|r[eé]plica|primeira linha|\b1:1\b|iptv|tv ?box|desbloquead|jammer|c[aâ]mera (espi|escondida)|e-?book", re.I)
_LISTA_SHOPEE = []
GENERICAS = {"para", "mini", "conjunto", "jogo", "pecas", "peças", "unidades", "novo", "nova", "original", "produto"}


def tipo_produto(titulo):
    """Primeira palavra que diz o que e o produto (ex.: "Kit 2 Panelas..." -> "panel"), para variar os posts."""
    for p in re.findall(r"[a-zà-ú]{4,}", titulo.lower()):
        if p not in GENERICAS:
            return p[:5]
    return ""


def candidatas_shopee(vistas):
    """Produtos da API que passam nos filtros, melhores primeiro; os ja postados ha dias ficam por ultimo."""
    if not _LISTA_SHOPEE:
        _LISTA_SHOPEE.extend(shopee.listar())
    agora = datetime.now()
    ultimo, tipos = {}, set()
    for v in vistas.values():
        if v.get("link") and v.get("produto"):
            ultimo[v["produto"]] = max(ultimo.get(v["produto"], ""), v.get("quando", ""))
        if v.get("loja") == "shopee" and v.get("link") and v.get("quando", "") >= (agora - timedelta(hours=12)).isoformat():
            tipos.add(tipo_produto(v.get("titulo", "")))
    repetir = (agora - timedelta(days=DIAS_REPOST if NICHO else DIAS_REPETIR_SHOPEE)).isoformat()
    boas = [d for d in _LISTA_SHOPEE
            if d["desconto"] >= DESCONTO_MINIMO and d["por"] >= PRECO_MINIMO and d["nota"] >= NOTA_MINIMA_SHOPEE
            and d["vendas"] >= VENDAS_MINIMAS_SHOPEE and d["teto"] <= d["por"] * VARIACAO_MAXIMA_SHOPEE
            and d["imagem"] and not BLOQUEADOS_SHOPEE.search(d["titulo"])
            and (not NICHO or do_nicho({"categoria": "", "titulo": d["titulo"]}))
            and ultimo.get(d["produto"], "") < repetir]
    vez = publico_da_vez(vistas)
    # desconto acima de DESCONTO_SUSPEITO nao conta: costuma ser "De" inflado
    boas.sort(key=lambda d: (d["produto"] in ultimo, tipo_produto(d["titulo"]) in tipos, na_campanha(d["titulo"]),
                             prioridade(publico(d["titulo"]), vez),
                             -((d["desconto"] if d["desconto"] <= DESCONTO_SUSPEITO else 0) + math.log10(d["vendas"]) / 10)))
    print(f"\n{len(_LISTA_SHOPEE)} produtos na API da Shopee, {len(boas)} passaram nos filtros "
          f"({sum(d['produto'] in ultimo for d in boas)} repeticoes).")
    return boas


def rodada_shopee(vistas, quantos, enviar):
    """Posta ate N achados da Shopee, da lista da API oficial. Falha aqui nao derruba a rodada do ML.
    Ate 17/12/2026 as ofertas vinham do Promobit, que passou a recusar a nuvem (403) em 15/12."""
    if quantos <= 0 or not shopee.disponivel():
        return 0
    try:
        fila = candidatas_shopee(vistas)
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        print(f"Shopee: ERRO ao ler a API: {e}")
        return 0
    feitos = 0
    tipos = set()
    for d in fila:
        if feitos >= quantos:
            break
        if tipo_produto(d["titulo"]) in tipos:
            continue
        try:
            meu_link = shopee.gerar_link(d["loja"], d["item"])
        except (OSError, RuntimeError, ValueError, KeyError) as e:
            print(f"[{d['produto']}] ERRO: {e}")
            if isinstance(e, OSError) and not internet_ok():
                break
            continue
        feitos += 1
        tipos.add(tipo_produto(d["titulo"]))
        post = {**d, "de": None} if d["desconto"] > DESCONTO_SUSPEITO else d
        # Sem cupom na Shopee: os divulgados sao de criador/afiliado e so valem pelo link de quem divulgou (03/12/2026)
        vistas[d["produto"]] = {"quando": datetime.now().isoformat(), "titulo": d["titulo"], "loja": "shopee",
                                "link": meu_link, "publico": publico(d["titulo"]), "produto": d["produto"],
                                "preco": d["por"], "shopee": [d["loja"], d["item"]]}
        publicar(montar_post(post, meu_link), d["imagem"],
                 f"achado Shopee | {d['desconto'] * 100:.0f}% OFF | {d['titulo'][:50]}", enviar, registro=vistas[d["produto"]])
    return feitos


_CUPONS = {}


def cupom_da_oferta(o, loja, preco):
    """(codigo, detalhes ou None, preco com cupom ou None) do cupom que o Promobit indicou na propria oferta.
    O preco do Promobit costuma ja vir com esse cupom descontado."""
    cod = cupons.codigo_valido(o.get("cupom"))
    if not cod:
        return None, None, None
    if loja not in _CUPONS:
        try:
            _CUPONS[loja] = cupons.por_codigo(next_data(baixar(f"https://www.promobit.com.br/cupons/loja/{loja}/", tentativas=2)))
        except (OSError, RuntimeError, ValueError) as e:
            print(f"Cupons da {loja}: ERRO ao ler o Promobit: {e}")
            _CUPONS[loja] = {}
    c = _CUPONS[loja].get(cod.upper())
    if c:
        return cod, c, cupons.com_cupom(c, preco)
    # cupom sem regras na pagina de cupons (ex.: R$20 OFF de festival): o preco do Promobit ja e o preco com
    # cupom; vale se o desconto do cupom for plausivel
    if preco and preco * (1 - DESCONTO_CUPOM_MAXIMO) <= o["preco"] < preco:
        return cod, None, o["preco"]
    return cod, None, None


def achados_ml(fila, vistas, tag, lista_cupons, quantos, entregar):
    """Confere o preco no ML e gera o SEU link (Chrome logado deste PC) para ate N ofertas.
    entregar(texto, imagem, oferta) posta ou poe na fila da nuvem. Devolve (feitos, caiu)."""
    from ml_afiliado import GeradorLinks
    gerador = None
    feitos = 0
    caiu = False
    try:
        for o in fila:
            if feitos >= quantos:
                break
            if _REDIRECTS["feitos"] >= MAX_REDIRECTS_RODADA:
                print(f"Limite de {MAX_REDIRECTS_RODADA} ofertas avaliadas nesta rodada; o resto fica para a proxima.")
                break
            vistas[o["id"]] = {"quando": datetime.now().isoformat(), "titulo": o["titulo"]}
            try:
                link_deles = link_do_promobit(o["id"])
                if not link_deles:
                    print(f"[{o['id']}] sem link do ML na oferta; pulando")
                    continue
                atual = extrair(link_deles)
                if not atual["por"] or not atual["url_produto"]:
                    print(f"[{o['id']}] produto indisponivel; pulando")
                    continue
                cod, cdet, preco_cupom = cupom_da_oferta(o, "mercado-livre", atual["por"])
                if o.get("preco_atual"):
                    if not desconto_real(atual):
                        continue
                elif (preco_cupom or atual["por"]) > o["preco"] * (1 + TOLERANCIA_PRECO):
                    print(f"[{o['id']}] oferta acabou (ML: R${preco_cupom or atual['por']:.2f}"
                          f"{' com cupom' if preco_cupom else ''}, anunciado R${o['preco']:.2f}); pulando")
                    if desconto_real(atual):
                        fila.append({**o, "preco_atual": True})
                    continue

                gerador = gerador or GeradorLinks(tag)
                meu_link = gerador.gerar(atual["url_produto"])
                d = extrair(meu_link)
                if d["produto"] != atual["produto"]:
                    print(f"[{o['id']}] link gerado aponta para outro produto ({d['produto']}); pulando")
                    continue
                if ja_postado(vistas, meu_link, d["produto"]):
                    print(f"[{o['id']}] mesmo produto postado ha menos de {DIAS_REPOST} dias; pulando")
                    continue
                if d["de"] and 1 - d["por"] / d["de"] > DESCONTO_SUSPEITO:
                    d["de"] = None
                if not cod:
                    # cupom da mesma categoria: so sugere o codigo (o preco do post nao desconta o cupom,
                    # porque nem todo item da categoria participa)
                    cdet = cupons.cupom_para(o, d["por"], lista_cupons)
                    cod = cdet and cdet["codigo"]
                texto = montar_post(d, meu_link, cupom=cod, cupom_detalhe=cdet and cupons.resumo(cdet),
                                    com_cupom=preco_cupom)
            except BaseException as e:
                print(f"[{o['id']}] ERRO: {e}")
                if limite_de_pedidos(e):
                    del vistas[o["id"]]  # a oferta nao foi avaliada: volta na proxima rodada
                    break
                if "Chrome" in str(e) or (isinstance(e, OSError) and not internet_ok()):
                    # conexao caiu (PC dormiu?): a oferta nao foi avaliada e as proximas falhariam igual.
                    # Pagina lenta de uma oferta so nao para a rodada: ela e pulada.
                    del vistas[o["id"]]
                    caiu = True
                    break
                continue

            feitos += 1
            vistas[o["id"]].update(link=meu_link, publico=publico(o["titulo"], o["categoria"]), produto=d["produto"],
                                   preco=d["por"], cupom=cod and cupons.registro(cod, cdet))
            entregar(texto, d["imagem"], o)
    finally:
        if gerador:
            gerador.fechar()
    return feitos, caiu


# ---- Fila do ML para a nuvem ----

def repo_ler(caminho):
    """(texto, sha) de um arquivo do repositorio, pelo gh (o git e bloqueado neste PC). (None, None) se nao existir."""
    r = subprocess.run(["gh", "api", f"repos/{REPO}/contents/{caminho}"],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        if "Not Found" in r.stdout + r.stderr:
            return None, None
        raise RuntimeError(f"gh api: {(r.stderr or r.stdout).strip()[:200]}")
    j = json.loads(r.stdout)
    if j.get("encoding") == "base64" and j.get("content"):
        return base64.b64decode(j["content"]).decode("utf-8"), j["sha"]
    # acima de 1 MB a API nao manda o conteudo junto (encoding "none"): baixa o arquivo cru
    r = subprocess.run(["gh", "api", f"repos/{REPO}/contents/{caminho}", "-H", "Accept: application/vnd.github.raw"],
                       capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"gh api (arquivo grande): {r.stderr.decode(errors='replace').strip()[:200]}")
    return r.stdout.decode("utf-8"), j["sha"]


def repo_gravar(caminho, texto, sha, mensagem):
    corpo = {"message": mensagem, "content": base64.b64encode(texto.encode("utf-8")).decode()}
    if sha:
        corpo["sha"] = sha
    # pelo arquivo: a linha de comando do Windows nao comporta o conteudo inteiro
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(corpo, f)
    try:
        r = subprocess.run(["gh", "api", "-X", "PUT", f"repos/{REPO}/contents/{caminho}", "--input", f.name],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
    finally:
        os.remove(f.name)
    if r.returncode != 0:
        raise RuntimeError(f"gh api: {(r.stderr or r.stdout).strip()[:200]}")


def sem_fila(vistas):
    """No PC, o que foi para a fila fica marcado como visto ("fila"); isso nao quer dizer postado."""
    return {k: v for k, v in vistas.items() if not v.get("fila")}


def fila_valida(fila, postadas):
    """Tira da fila o que a nuvem ja postou ou descartou (oferta acabou) e o que ficou velho demais."""
    limite = (datetime.now() - timedelta(hours=FILA_HORAS)).isoformat()
    return [i for i in fila if i["quando"] >= limite
            and not postadas.get(i["id"], {}).get("link") and not postadas.get(i["id"], {}).get("fora")]


def conferir_da_fila(i):
    """Nuvem: le o preco de agora no ML pelo link do post. Devolve ("ok", dados), ("fora", motivo) ou
    ("sem_leitura", erro)."""
    try:
        d = extrair(i["link"])
    except (OSError, SystemExit, ValueError, LookupError) as e:
        return "sem_leitura", str(e)[:120]
    if not d["por"] or not d["url_produto"]:
        return "fora", "indisponivel"
    if i.get("produto") and d["produto"] != i["produto"]:
        return "fora", f"o link passou a mostrar outro produto ({d['produto']})"
    if i.get("preco") and d["por"] > i["preco"] * (1 + TOLERANCIA_PRECO):
        return "fora", f"R${i['preco']:.2f} -> R${d['por']:.2f}"
    return "ok", d


def texto_com_preco(texto, d):
    """Texto do post da fila com o preco de agora. Se o preco mostrado mudou, sai o "com o cupom" (era calculado
    sobre o preco antigo) e o "De" que deixou de fazer sentido; o codigo do cupom continua."""
    from gerar_post import reais
    novo = reais(d["por"], arredondar=True)
    linhas, mudou = [], False
    for linha in texto.split("\n"):
        m = re.match(r"(?:Por|A partir de) \*(R\$\d+)\*", linha)
        if m and m.group(1) != novo:
            linha, mudou = linha.replace(m.group(1), novo, 1), True
        linhas.append(linha)
    if not mudou:
        return texto
    saida = []
    for linha in linhas:
        m = re.match(r"De ~R\$(\d+)~", linha)
        if m and (int(m.group(1)) <= round(d["por"]) or 1 - d["por"] / int(m.group(1)) > DESCONTO_SUSPEITO):
            continue
        if linha.startswith("💸 Com o cupom:"):
            continue
        saida.append(linha)
    return "\n".join(saida)


def achados_da_fila(vistas, quantos, enviar):
    """Nuvem: posta ate N achados do ML que o PC deixou prontos, o mais recente primeiro dentro do publico da vez.
    Antes de postar confere o preco no ML: se subiu ou o produto sumiu, o item e descartado; se mudou pouco,
    o post sai com o preco de agora."""
    if quantos <= 0:
        return 0
    try:
        with open(ARQ_FILA_ML, encoding="utf-8") as f:
            fila = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        fila = []
    prontos = [i for i in fila_valida(fila, vistas) if not ja_postado(vistas, i["link"], i["produto"])]
    vez = publico_da_vez(vistas)
    prontos.sort(key=lambda i: i["quando"], reverse=True)
    prontos.sort(key=lambda i: (na_campanha(i["titulo"]), prioridade(i["publico"], vez)))
    print(f"\nFila do ML: {len(fila)} post(s), {len(prontos)} prontos para postar.")
    novo = (datetime.now() - timedelta(hours=FILA_SEM_CONFERIR_H)).isoformat()
    feitos = conferidos = 0
    for i in prontos:
        if feitos >= quantos or conferidos >= quantos + FOLGA_CONFERIR_FILA:
            break
        if ja_postado(vistas, i["link"], i["produto"]):
            continue
        if conferidos:
            time.sleep(2)
        conferidos += 1
        situacao, d = conferir_da_fila(i)
        # posts enfileirados antes de 16/11/2026 ainda trazem o aviso de afiliado (agora na descricao do Canal)
        texto = i["texto"].replace("\n\n_Canal de afiliados: posso ganhar comissão pelos links._", "")
        preco, imagem = i.get("preco"), i["imagem"]
        if situacao == "fora":
            print(f"[{i['id']}] fora da fila ({d}): {i['titulo'][:50]}")
            vistas[i["id"]] = {"quando": datetime.now().isoformat(), "titulo": i["titulo"], "fora": d}
            continue
        if situacao == "sem_leitura":
            if i["quando"] < novo:
                print(f"[{i['id']}] nao consegui ler o ML ({d}); post de mais de {FILA_SEM_CONFERIR_H}h fica para depois")
                continue
            print(f"[{i['id']}] nao consegui ler o ML ({d}); post recente sai sem conferencia")
        else:
            antes, texto = texto, texto_com_preco(texto, d)
            if texto != antes and preco:
                print(f"[{i['id']}] preco mudou de R${preco:.2f} para R${d['por']:.2f}; post atualizado")
            preco, imagem = d["por"], d["imagem"] or imagem
        vistas[i["id"]] = {"quando": datetime.now().isoformat(), "titulo": i["titulo"], "link": i["link"],
                           "publico": i["publico"], "produto": i["produto"], "preco": preco,
                           "cupom": i.get("cupom")}
        publicar(texto, imagem, f"achado da fila | {i['titulo'][:50]}", enviar, registro=vistas[i["id"]])
        feitos += 1
    return feitos


# ---- Ofertas encerradas ----

def a_conferir(vistas, horas, filtro):
    """Achados postados nas ultimas HORAS_CONFERIR horas, ainda nao encerrados, sem conferencia nas ultimas `horas`."""
    agora = datetime.now()
    limite = (agora - timedelta(hours=HORAS_CONFERIR)).isoformat()
    ultimo = (agora - timedelta(hours=horas)).isoformat()
    alvos = [(k, v) for k, v in vistas.items()
             if v.get("msg") and v.get("preco") and not v.get("encerrada") and filtro(v)
             and v.get("quando", "") >= limite and (v.get("conferido") or v["quando"]) <= ultimo]
    return sorted(alvos, key=lambda i: i[1].get("conferido") or i[1]["quando"])


def acabou(v, agora):
    """None = indisponivel; preco acima do postado alem da tolerancia = acabou."""
    return agora is None or agora > v["preco"] * (1 + TOLERANCIA_PRECO)


MAX_REENVIOS_RODADA = 2     # ofertas encerradas reenviadas com o aviso nos grupos, por rodada
_REENVIOS = {"feitos": 0}


def editar_post(v, texto, imagem, reenviar=False):
    """Edita o post em cada Canal em que saiu (o Canal aceita editar post antigo). Grupo: o WhatsApp so aceita
    editar nos primeiros 15 min; com reenviar, o grupo recebe o texto novo como resposta ao post original
    (pedido do usuario em 09/12/2026: grupo de carro e depois o grupo do canal geral). True se algo foi aceito."""
    import whapi
    msgs = v.get("msgs") or {whapi.config()["canal"]: v["msg"]}  # posts de antes do grupo: so o Canal
    grupos = {d: m for d, m in msgs.items() if not d.endswith("@newsletter")} if reenviar else {}
    if grupos and _REENVIOS["feitos"] >= MAX_REENVIOS_RODADA:
        # nem edita o Canal: se marcasse agora, o grupo nunca receberia o aviso
        print("Limite de reenvios desta rodada; fica para a proxima.")
        return False
    ok = False
    for destino, mid in msgs.items():
        try:
            if destino.endswith("@newsletter"):
                print(destino, whapi.postar(texto, imagem, editar=mid, para=destino))
                time.sleep(5)
            elif destino in grupos:
                print(destino, whapi.postar(texto, imagem, para=destino, citar=mid))
                time.sleep(PAUSA_ENTRE_POSTS)
            else:
                continue
            ok = True
        except BaseException as e:
            print(f"ERRO ao marcar em {destino}: {e}")
    if grupos and ok:
        _REENVIOS["feitos"] += 1
    return ok


def encerrar(v, imagem, motivo, enviar, aviso=ENCERRADA):
    """Edita o post: o aviso no topo e o texto original embaixo (o link continua, para quem quiser conferir)."""
    texto = f"{aviso}\n\n{v['texto']}"
    print(f"\n===== OFERTA ENCERRADA ({motivo}) | {v.get('titulo', '')[:50]} =====")
    if enviar and not editar_post(v, texto, imagem or v.get("imagem"), reenviar=True):
        return False
    v["encerrada"] = datetime.now().isoformat()
    return True


def conferir_shopee(vistas, enviar):
    """Nuvem: confere pela API da Shopee o preco dos posts recentes da Shopee."""
    if not shopee.disponivel():
        return 0
    feitos = 0
    for k, v in a_conferir(vistas, CONFERIR_SHOPEE_H, lambda v: v.get("shopee"))[:MAX_CONFERIR_SHOPEE]:
        v["conferido"] = datetime.now().isoformat()
        imagem = None
        try:
            d = shopee.produto(*v["shopee"])
            preco, imagem = d["por"], d["imagem"]
        except RuntimeError as e:
            if "nao encontrado" not in str(e):
                print(f"[{k}] conferir Shopee: {e}")
                continue
            preco = None
        except Exception as e:
            print(f"[{k}] conferir Shopee: {e}")
            continue
        if acabou(v, preco):
            motivo = "indisponivel" if preco is None else f"R${v['preco']:.2f} -> R${preco:.2f}"
            feitos += encerrar(v, imagem, motivo, enviar)
    return feitos


def encerrar_ml_da_fila(vistas, enviar):
    """Nuvem: edita os posts do ML que o PC achou encerrados (encerrar_ml.json)."""
    try:
        with open(ARQ_ENCERRAR_ML, encoding="utf-8") as f:
            lista = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return 0
    feitos = 0
    for e in lista:
        v = vistas.get(e["id"])
        # o post pode ter sido repostado depois da conferencia: so vale conferencia posterior ao post
        if v and v.get("msg") and not v.get("encerrada") and e["quando"] >= v.get("quando", ""):
            feitos += encerrar(v, e.get("imagem"), e.get("motivo", "ML"), enviar)
    return feitos


def _quando_promobit(txt):
    try:
        return datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", str(txt).replace("Z", "+00:00")))
    except ValueError:
        return None


def conferir_cupons(vistas, enviar):
    """Nuvem: cupom postado nas ultimas 48h que venceu, ou que o Promobit tirou do ar (esgotou), tem o post editado.
    A pagina so mostra os cupons no ar mais recentes: sumir so conta para cupom mais novo que o mais velho da lista."""
    limite = (datetime.now() - timedelta(hours=HORAS_CONFERIR)).isoformat()
    recentes = [(k, v) for k, v in vistas.items() if v.get("msg") and v.get("texto")
                and not v.get("encerrada") and v.get("quando", "") >= limite]
    posts_cupom = [(k, v) for k, v in recentes if k.startswith("cupom:")]
    # cupom de criador/afiliado da Shopee (postados ate 03/12/2026): nao vale pelo nosso link
    shopee_cupom = [(k, v) for k, v in recentes if v.get("loja") == "shopee" and (v.get("cupom") or {}).get("codigo")
                    and not v["cupom"].get("encerrado")]
    com_cupom = [(k, v) for k, v in recentes if (v.get("cupom") or {}).get("id") and not v["cupom"].get("encerrado")
                 and v.get("loja") != "shopee"]
    feitos = 0
    for k, v in shopee_cupom:
        feitos += riscar_cupom(v, "indisponivel pelo nosso link", enviar, nota="cupom indisponível")
    if not posts_cupom and not com_cupom:
        return feitos
    agora = datetime.now(timezone.utc)
    paginas = {}

    def situacao(loja):
        """(ids no ar, publicacao do cupom mais velho da lista) da pagina de cupons da loja."""
        if loja not in paginas:
            try:
                brutos = (next_data(baixar(f"https://www.promobit.com.br/cupons/loja/{loja}/", tentativas=2))
                          .get("serverCoupons") or {}).get("coupons") or []
            except (OSError, RuntimeError, ValueError) as e:
                print(f"Conferir cupons da {loja}: ERRO ao ler o Promobit: {e}")
                paginas[loja] = None
                return None
            no_ar = {str(c.get("couponId")) for c in brutos if c.get("couponStatusName") == "APPROVED"}
            # cupons fixos antigos (ex.: de setembro) ficam na lista: a cobertura e medida so pelos da ultima semana
            datas = [d for d in (_quando_promobit(c.get("couponPublished")) for c in brutos)
                     if d and agora - d < timedelta(days=7)]
            paginas[loja] = (no_ar, min(datas) if len(datas) >= 10 else None)
        return paginas[loja]

    def motivo(info, loja):
        ate, publicado = _quando_promobit(info.get("ate") or ""), _quando_promobit(info.get("publicado") or "")
        if ate and ate < agora:
            return "venceu"
        s = situacao(loja) if info.get("id") and publicado else None
        if s and info["id"] not in s[0] and s[1] and publicado > s[1]:
            return "saiu do ar no Promobit"
        return None

    for k, v in posts_cupom:
        m = motivo(v, "mercado-livre")
        if m:
            feitos += encerrar(v, None, f"cupom {m}", enviar, aviso=CUPOM_ENCERRADO)
    for k, v in com_cupom:
        m = motivo(v["cupom"], "shopee" if v.get("loja") == "shopee" else "mercado-livre")
        if m:
            feitos += riscar_cupom(v, m, enviar)
    return feitos


def riscar_cupom(v, motivo, enviar, nota="venceu ou esgotou"):
    """Post de produto cujo cupom venceu: risca a linha do cupom; a oferta continua no ar."""
    texto = cupons.riscar(v["texto"], v["cupom"]["codigo"], nota)
    print(f"\n===== CUPOM DO POST {motivo.upper()} ({v['cupom']['codigo']}) | {v.get('titulo', '')[:50]} =====\n{texto}")
    if enviar and not editar_post(v, texto, v.get("imagem")):
        return False
    v["texto"] = texto  # se a oferta acabar depois, o aviso entra em cima deste texto
    v["cupom"]["encerrado"] = datetime.now().isoformat()
    return True


def conferir_ml(vistas, enviar):
    """Nuvem: confere pelo link meli.la o preco dos posts recentes do ML (ate 07/12/2026 era o PC que conferia)."""
    feitos = 0
    alvos = a_conferir(vistas, CONFERIR_ML_H, lambda v: v.get("loja") != "shopee" and not v.get("shopee") and v.get("link"))
    for n, (k, v) in enumerate(alvos[:MAX_CONFERIR_ML]):
        if n:
            time.sleep(2)
        v["conferido"] = datetime.now().isoformat()
        try:
            d = extrair(v["link"])
        except (OSError, SystemExit, ValueError, LookupError) as e:
            print(f"[{k}] conferir ML: {str(e)[:120]}; fica para depois")
            continue
        preco = d["por"] if d.get("url_produto") else None
        if acabou(v, preco):
            motivo = "indisponivel" if preco is None else f"R${v['preco']:.2f} -> R${preco:.2f}"
            feitos += encerrar(v, d.get("imagem"), motivo, enviar)
    return feitos


def rodada_nuvem(a):
    """GitHub Actions: cupom, Shopee e os achados do ML da fila. Nao usa o Chrome nem o PC."""
    agora = datetime.now()
    if a.enviar and not os.environ.get("WHAPI_TOKEN"):
        print("Falta o segredo WHAPI_TOKEN no repositorio; nada a fazer.")
        return
    if not HORARIO_NUVEM[0] <= agora.hour < HORARIO_NUVEM[1]:
        print(f"Fora do horario de postagem ({HORARIO_NUVEM[0]}h-{HORARIO_NUVEM[1]}h).")
        return
    if NICHO and a.enviar and not os.environ.get("WHAPI_DESTINOS"):
        print(f"Nicho sem destino ({NICHO['destinos_env']} vazio no canal.yml); nada a postar.")
        return
    vistas = sem_fila(carregar_vistas())
    ultima = vistas.get("rodada:nuvem", {}).get("quando")
    if a.enviar and ultima and agora - datetime.fromisoformat(ultima) < timedelta(minutes=INTERVALO_MINIMO_NUVEM):
        print(f"Ultima rodada as {ultima[11:16]}: menos de {INTERVALO_MINIMO_NUVEM} min, esta fica de fora.")
        return
    if a.enviar:
        vistas["rodada:nuvem"] = {"quando": agora.isoformat(), "titulo": "ultima rodada da nuvem"}
    global SELO
    c, fase = campanha()
    SELO = ((c.get("selo") if fase == "dia" else c.get("selo_esquenta")) or "") if c else ""
    pico = bool(c and fase == "dia" and c.get("pico"))
    teto = ACHADOS_PICO if pico else ACHADOS_POR_DIA
    if pico:
        a.max = max(a.max, ACHADOS_POR_RODADA_PICO)
    if c:
        print(f"Campanha: {c['nome']} ({fase}){' - dia de pico' if pico else ''}; selo: {SELO or '(nenhum)'}")
    hoje = agora.date().isoformat()
    achados_hoje = sum(1 for k, v in vistas.items() if v.get("link") and v.get("quando", "")[:10] == hoje)
    quantos = max(0, min(a.max, teto - achados_hoje))
    if NICHO:
        # poucos posts por dia: espalha das 8h as 23h em vez de bater o teto no comeco da tarde
        horas = agora.hour + agora.minute / 60 - HORARIO_NUVEM[0] + 0.5
        quantos = max(0, min(quantos, -(-teto * horas // (HORARIO_NUVEM[1] - HORARIO_NUVEM[0])) - achados_hoje))
        quantos = int(quantos)
    feitos = feitos_shopee = feitos_cupom = reposts = 0
    tem_canal = not NICHO or "@newsletter" in os.environ.get("WHAPI_DESTINOS", "")
    try:
        if agora.hour >= HORA_AVISOS and not NICHO:
            for chave, texto in avisos_do_dia():
                if chave not in vistas:
                    vistas[chave] = {"quando": agora.isoformat(), "titulo": chave}
                    publicar(texto, None, f"aviso | {chave}", a.enviar)
                    break  # um aviso por rodada; outra campanha no mesmo dia sai na proxima
        if not a.sem_cupons and not NICHO:
            try:
                lista_cupons = cupons.cupons_validos(next_data(baixar(FONTE, tentativas=3)))
                feitos_cupom = posts_de_cupom(lista_cupons, vistas, a.enviar, False)
            except (OSError, RuntimeError, ValueError, KeyError) as e:
                print(f"Cupons: ERRO ao ler o Promobit: {e}")
        cota = cota_shopee(vistas, quantos) if quantos else 0
        feitos_shopee = rodada_shopee(vistas, cota, a.enviar)
        feitos = achados_da_fila(vistas, quantos - feitos_shopee, a.enviar)
        # faltou achado do ML na fila: a Shopee completa
        if feitos + feitos_shopee < quantos and feitos_shopee == cota:
            feitos_shopee += rodada_shopee(vistas, quantos - feitos - feitos_shopee, a.enviar)
        if NICHO and feitos + feitos_shopee < quantos:
            # escolha do usuario no nicho: completa com achados antigos que ainda estao com desconto de verdade
            reposts = repostar(vistas, quantos - feitos - feitos_shopee, a.enviar)
        encerradas = 0
        # nicho so com grupo: a oferta encerrada e reenviada com o aviso (o grupo nao aceita editar post antigo)
        encerradas = (conferir_shopee(vistas, a.enviar) + encerrar_ml_da_fila(vistas, a.enviar)
                      + conferir_ml(vistas, a.enviar))
        # cupom riscado so por edicao (no grupo nao vale um post novo so para isso)
        if not a.sem_cupons and (tem_canal or not a.enviar):
            encerradas += conferir_cupons(vistas, a.enviar)
    finally:
        salvar_vistas(vistas)
    print(f"\n{feitos} achado(s) do ML (fila), {feitos_shopee} da Shopee, {reposts} repost(s) e {feitos_cupom} cupom(ns). "
          f"Achados hoje: {achados_hoje + feitos + feitos_shopee + reposts}/{teto}. Ofertas encerradas nesta rodada: {encerradas}.")


def posts_de_cupom(lista, vistas, enviar, listar):
    """Posta ate cupons.CUPONS_POR_DIA cupons novos por dia (com codigo primeiro, maior desconto primeiro)."""
    hoje = datetime.now().date().isoformat()
    de_hoje = [v["quando"] for k, v in vistas.items() if k.startswith("cupom:") and v.get("quando", "")[:10] == hoje]
    feitos_hoje = len(de_hoje)
    novos = [c for c in lista if cupons.vale_post(c) and f"cupom:{c['codigo'] or c['id']}" not in vistas]
    novos.sort(key=lambda c: (bool(c["codigo"]), c["pct"] or 0, c["fixo"] or 0), reverse=True)
    print(f"\nCupons: {len(lista)} validos, {len(novos)} novos para post, {feitos_hoje} ja postados hoje "
          f"(limite {cupons.CUPONS_POR_DIA}/dia)")
    if listar:
        for c in novos:
            print(f"   {c['codigo'] or '(automatico)':16} {cupons.resumo(c):34} {c['categoria']}")
        return 0
    feitos = 0
    if de_hoje and datetime.now() - datetime.fromisoformat(max(de_hoje)) < timedelta(hours=cupons.INTERVALO_CUPOM_HORAS):
        return 0
    for c in novos[:min(cupons.CUPONS_POR_RODADA, max(0, cupons.CUPONS_POR_DIA - feitos_hoje))]:
        chave = f"cupom:{c['codigo'] or c['id']}"
        vistas[chave] = {"quando": datetime.now().isoformat(), "titulo": c["titulo"], "id": c["id"],
                         "publicado": c["publicado"].isoformat(), "ate": c["ate"]}
        publicar(cupons.post_cupom(c, LINK_CUPONS), None, f"cupom | {c['codigo'] or 'automatico'}", enviar,
                 registro=vistas[chave])
        feitos += 1
    return feitos


def main():
    ap = argparse.ArgumentParser(description="Descobre ofertas do ML e gera posts com o seu link")
    ap.add_argument("--tag", default=os.environ.get("ML_TAG"), help="etiqueta de afiliado (ou ML_TAG)")
    ap.add_argument("--enviar", action="store_true", help="posta no Canal via Whapi")
    ap.add_argument("--listar", action="store_true", help="so lista as ofertas e cupons, sem gerar links")
    ap.add_argument("--max", type=int, default=MAX_POSTS_POR_RODADA, help="maximo de posts nesta execucao")
    ap.add_argument("--sem-cupons", action="store_true", help="nao gera posts proprios de cupom")
    ap.add_argument("--abastecer", action="store_true", help="PC: gera os links do ML e deixa os posts na fila da nuvem")
    ap.add_argument("--nuvem", action="store_true", help="GitHub Actions: cupom, Shopee e os posts do ML da fila")
    ap.add_argument("--nicho", choices=sorted(NICHOS), help="grupo de nicho (registro, fila e destino proprios)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.abastecer and not a.nicho:
        try:
            return executar(a)
        finally:
            abastecer_nichos(a)
    return executar(a)


def abastecer_nichos(a):
    """PC: depois da fila do canal geral, abastece a fila de cada nicho (processo separado: outros arquivos)."""
    # este processo ainda segura a trava do Chrome: sem soltar, o nicho espera ate o timeout (ate 17/12/2026)
    from ml_afiliado import soltar_vez
    soltar_vez()
    for nome, n in NICHOS.items():
        print(f"\n########## Nicho: {nome} ##########", flush=True)
        cmd = [sys.executable, os.path.abspath(__file__), "--abastecer", "--nicho", nome, "--max", str(n["max_abastecer"])]
        if a.tag:
            cmd += ["--tag", a.tag]
        try:
            subprocess.run(cmd, timeout=1200)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"Nicho {nome}: ERRO {e}")


def executar(a):
    if a.nicho:
        usar_nicho(a.nicho)
    if a.enviar and not a.nicho and datetime.now().date().isoformat() >= DOBRAR_DESDE:
        a.max *= 2
        cupons.CUPONS_POR_DIA *= 2
        cupons.INTERVALO_CUPOM_HORAS = 1.1  # rodadas a cada 35 min: 1 cupom a cada 2 rodadas
    if a.nuvem:
        return rodada_nuvem(a)

    preparar_ao_acordar()
    vistas = carregar_vistas()
    if a.abastecer:
        # o registro da nuvem vale: e ela quem posta
        texto, _ = repo_ler(REPO_VISTAS)
        postadas = sem_fila(json.loads(texto) if texto else {})
        vistas.update(postadas)
        texto, sha_fila = repo_ler(REPO_FILA_ML)
        fila_antes = json.loads(texto) if texto else []
        fila_ml = fila_valida(fila_antes, postadas)
        a.max = max(0, min(a.max, FILA_ALVO - len(fila_ml)))
        print(f"Fila da nuvem: {len(fila_ml)} post(s) do ML prontos (alvo {FILA_ALVO}); gerando ate {a.max}.")
        pausa = promobit_em_pausa()
        if pausa:
            # o Promobit pediu para esperar: so limpa a fila
            print(f"Promobit em pausa por mais {pausa} min (429); sem ofertas novas nesta rodada.")
            if len(fila_ml) != len(fila_antes):
                repo_gravar(REPO_FILA_ML, json.dumps(fila_ml, ensure_ascii=False, indent=1), sha_fila,
                            f"Fila do canal: {len(fila_ml)} post(s) do ML")
            return
    pp = next_data(baixar(FONTE, tentativas=3))
    lista_cupons = cupons.cupons_validos(pp)
    todas = ofertas_da_rodada(pp, "mercado-livre")
    candidatas, folga = filtrar(todas, vistas, a.listar)
    print(f"\n{len(todas)} ofertas do ML no Promobit, {len(candidatas)} passaram nos filtros, {len(folga)} de reserva.")
    if a.listar:
        for o in candidatas:
            c = cupons.cupom_para(o, o["preco"], lista_cupons)
            if c:
                print(f"   cupom para '{o['titulo'][:40]}': {c['codigo']} ({cupons.resumo(c)})")
        posts_de_cupom(lista_cupons, vistas, False, True)
        return
    # genero primeiro, alternando mulher e homem; a ordem de desconto e mantida dentro de cada grupo.
    # A lista cresce no laco: ofertas que subiram de preco voltam no fim.
    vez = publico_da_vez(vistas)
    fila = sorted(candidatas + folga, key=lambda o: (na_campanha(o["titulo"], o["categoria"]),
                                                     prioridade(publico(o["titulo"], o["categoria"]), vez)))
    if fila and not a.tag:
        raise SystemExit("Informe --tag ou defina ML_TAG.")

    if a.abastecer:
        def enfileirar(texto, imagem, o):
            v = vistas[o["id"]]
            v["fila"] = True
            fila_ml.append({"id": o["id"], "quando": v["quando"], "titulo": o["titulo"], "texto": texto, "imagem": imagem,
                            "link": v["link"], "produto": v["produto"], "publico": v["publico"], "preco": v.get("preco"),
                            "cupom": v.get("cupom")})
            print(f"\n===== NA FILA DA NUVEM ({o['desconto'] * 100:.0f}% OFF | {o['titulo'][:50]}) =====\n{texto}")

        try:
            feitos = achados_ml(fila, vistas, a.tag, lista_cupons, a.max, enfileirar)[0] if a.max else 0
            if feitos or len(fila_ml) != len(fila_antes):
                repo_gravar(REPO_FILA_ML, json.dumps(fila_ml, ensure_ascii=False, indent=1), sha_fila,
                            f"Fila do canal: {len(fila_ml)} post(s) do ML")
        finally:
            salvar_vistas(vistas)
        print(f"\n{feitos} post(s) do ML na fila; fila com {len(fila_ml)}.")
        return

    feitos = feitos_shopee = feitos_cupom = reposts = 0
    caiu = False
    try:
        if not a.sem_cupons:
            feitos_cupom = posts_de_cupom(lista_cupons, vistas, a.enviar, False)
        cota = cota_shopee(vistas, a.max)
        feitos_shopee = rodada_shopee(vistas, cota, a.enviar)
        feitos, caiu = achados_ml(fila, vistas, a.tag, lista_cupons, a.max - feitos_shopee, lambda texto, imagem, o: publicar(
            texto, imagem, f"achado | {o['desconto'] * 100:.0f}% OFF | {o['titulo'][:50]}", a.enviar, registro=vistas[o["id"]]))
        # faltou achado do ML: a Shopee completa, se ainda nao tiver esgotado as dela nesta rodada
        if feitos + feitos_shopee < a.max and not caiu and feitos_shopee == cota:
            feitos_shopee += rodada_shopee(vistas, a.max - feitos - feitos_shopee, a.enviar)
        if feitos + feitos_shopee < a.max and not caiu:
            reposts = repostar(vistas, a.max - feitos - feitos_shopee, a.enviar)
    finally:
        salvar_vistas(vistas)
    print(f"\n{feitos} achado(s) do ML, {feitos_shopee} da Shopee, {reposts} repost(s) e {feitos_cupom} cupom(ns) gerados. "
          "Fila em fila_posts.txt")


if __name__ == "__main__":
    main()
