"""
Shopee pela API oficial de afiliados: preco atual, desconto, foto e o SEU link curto.

Credenciais em shopee.json (App ID e App Secret do painel de afiliados). Nao compartilhe esse arquivo.
A pagina do produto bloqueia leitura automatica, entao tudo vem da API.
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request

PASTA = os.path.dirname(os.path.abspath(__file__))
ARQ_CONFIG = os.path.join(PASTA, "shopee.json")
API = "https://open-api.affiliate.shopee.com.br/graphql"


def config():
    try:
        with open(ARQ_CONFIG, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    # Na nuvem (GitHub Actions) as credenciais vem dos segredos do repositorio.
    return ((os.environ.get("SHOPEE_APP_ID") or cfg.get("app_id", "")).strip(),
            (os.environ.get("SHOPEE_APP_SECRET") or cfg.get("app_secret", "")).strip())


def disponivel():
    return all(config())


def chamar(consulta):
    app, segredo = config()
    corpo = json.dumps({"query": consulta}, separators=(",", ":"))
    ts = str(int(time.time()))
    assinatura = hashlib.sha256((app + ts + corpo + segredo).encode()).hexdigest()
    req = urllib.request.Request(API, data=corpo.encode(), headers={
        "Content-Type": "application/json", "User-Agent": "ComparaWhey/1.0",
        "Authorization": f"SHA256 Credential={app}, Timestamp={ts}, Signature={assinatura}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read().decode("utf-8"))
    if res.get("errors"):
        raise RuntimeError("API da Shopee: " + str(res["errors"][0].get("message"))[:150])
    return res["data"]


class _SemSeguir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def destino(link):
    """Para onde o link curto aponta, sem abrir a pagina do produto."""
    abridor = urllib.request.build_opener(_SemSeguir)
    try:
        abridor.open(urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0"}), timeout=30)
    except urllib.error.HTTPError as e:
        return e.headers.get("Location") or ""
    return ""


def ids_do_link(link):
    """(loja, anuncio) a partir do link curto."""
    m = re.search(r"-i\.(\d+)\.(\d+)|shopee\.com\.br/[^/?]+/(\d+)/(\d+)", destino(link))
    if not m:
        raise RuntimeError("link curto sem os codigos do anuncio")
    a, b = [x for x in m.groups() if x]
    return int(a), int(b)


def produto(loja, item):
    """Mesmos campos de gerar_post.extrair, para montar_post e os filtros de desconto."""
    nos = chamar("{productOfferV2(shopId:%d,itemId:%d){nodes{productName priceMin priceMax priceDiscountRate imageUrl}}}"
                 % (loja, item))["productOfferV2"]["nodes"]
    if not nos:
        raise RuntimeError("anuncio nao encontrado na API")
    return _dados(nos[0], item)


def _dados(n, item):
    por, teto = float(n["priceMin"]), float(n["priceMax"])
    taxa = float(n.get("priceDiscountRate") or 0)
    return {
        "titulo": n["productName"],
        "de": por / (1 - taxa / 100) if 0 < taxa < 100 else None,
        "por": por,
        "a_partir": por != teto,  # anuncio com variacoes de preco
        "selo": "",
        "loja_oficial": False,
        "imagem": n.get("imageUrl"),
        "produto": f"shopee:{item}",
    }


def listar(paginas=20):
    """Produtos em destaque na API de afiliados (50 por pagina, ~1.000 no total; testado em 17/12/2026).
    A busca por palavra (keyword) e por categoria (productCatId) responde "System Error"."""
    lista = {}
    for p in range(1, paginas + 1):
        try:
            nos = chamar("{productOfferV2(page:%d,limit:50){nodes{productName priceMin priceMax priceDiscountRate "
                         "imageUrl itemId shopId sales ratingStar}}}" % p)["productOfferV2"]["nodes"]
        except (OSError, RuntimeError) as e:
            if not lista:
                raise
            print(f"Shopee: pagina {p} falhou ({e}); sigo com {len(lista)} produtos")
            break
        for n in nos:
            item, loja = int(n["itemId"]), int(n["shopId"])
            lista[item] = {**_dados(n, item), "loja": loja, "item": item, "teto": float(n["priceMax"]),
                           "desconto": float(n.get("priceDiscountRate") or 0) / 100,
                           "vendas": int(n.get("sales") or 0), "nota": float(n.get("ratingStar") or 0)}
        if len(nos) < 50:
            break
        time.sleep(0.5)
    return list(lista.values())


def gerar_link(loja, item):
    url = f"https://shopee.com.br/product/{loja}/{item}"
    return chamar('mutation{generateShortLink(input:{originUrl:"%s",subIds:["canal"]}){shortLink}}' % url)["generateShortLink"]["shortLink"]
