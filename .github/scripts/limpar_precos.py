"""
Confere e corrige o precos.json depois de cada coleta. Regras fixas, sem rede:

  1. Loja cujo link e pagina de busca ou listagem (ex.: magazineluiza.com.br/busca/...) sai, com o
     historico dela: nao da para garantir que o preco e do produto certo.
  2. Se o endereco do produto diz outro peso (ex.: "...-1kg-..."), a embalagem da loja e corrigida.
     O Mercado Livre e a Shopee ficam de fora: a embalagem deles vem do afiliados.js do site.
  3. "oferta" volta a ser a loja com o menor preco por grama entre os precos recentes. Antes ela so
     descia: quando uma loja aumentava o preco, o valor antigo ficava gravado.

E chamado pelas coletas do Mercado Livre, da Shopee e da Growth e pela rotina diaria da nuvem.
Uso: python .github/scripts/limpar_precos.py [precos.json]
"""
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone

RECENTE_DIAS = 7     # igual a LOJA_RECENTE_DIAS no core.js do site
TOLERANCIA_G = 10    # igual a mesmoTamanho() no core.js do site
AFILIADAS = ("Mercado Livre", "Shopee")
LISTAGEM = re.compile(r"/(busca|buscar|search|pesquisa|nav|lista|categoria|s)([/?]|$)|[?&](q|query|busca|search|termo|ft)=", re.I)


def e_listagem(url):
    """True se o endereco e uma pagina de busca/listagem, e nao de um produto."""
    return bool(LISTAGEM.search(re.sub(r"^https?://[^/]+", "", url or "")))


def pesos_da_url(url):
    """Pesos em gramas citados no caminho do endereco: {900.0}, {1000.0}, {1800.0} ("1-8kg")."""
    caminho = re.sub(r"^https?://[^/]+|[?#].*$", "", url or "")
    achados = set()
    for inteiro, dec, un in re.findall(r"(?<![\d])(\d{1,4})(?:[-_,.](\d))?[-_]?(kg|gr|g)(?![a-z])", caminho, re.I):
        if un.lower() == "kg":
            achados.add(float(f"{inteiro}.{dec or 0}") * 1000)
        elif not dec:
            achados.add(float(inteiro))
    return {p for p in achados if p >= 200}


def limpar(dados, hoje=None):
    """Altera dados no lugar e devolve a lista do que mudou (textos)."""
    hoje = hoje or (datetime.now(timezone.utc) - timedelta(hours=3)).date().isoformat()
    avisos = []
    for k, w in dados["wheys"].items():
        lojas, oferta = w.get("lojas") or [], w.get("oferta") or {}

        ruins = {l["loja"] for l in lojas if l["loja"] not in AFILIADAS and e_listagem(l.get("url"))}
        if oferta.get("loja") and oferta["loja"] not in AFILIADAS and e_listagem(oferta.get("url")):
            ruins.add(oferta["loja"])
        if ruins:
            w["lojas"] = lojas = [l for l in lojas if l["loja"] not in ruins]
            w["historico"] = [p for p in w.get("historico") or [] if p.get("loja") not in ruins]
            avisos.append(f"{k}: removida {', '.join(sorted(ruins))} (link de busca)")

        for l in lojas:
            if l["loja"] in AFILIADAS or not l.get("embalagem"):
                continue
            pesos = pesos_da_url(l.get("url"))
            if len(pesos) == 1 and abs(next(iter(pesos)) - l["embalagem"]) > TOLERANCIA_G:
                novo = int(next(iter(pesos)))
                avisos.append(f"{k}: {l['loja']} e de {novo} g, nao {l['embalagem']} g")
                l["embalagem"] = novo

        def idade(d):
            return (date.fromisoformat(hoje) - date.fromisoformat(d)).days

        validas = [l for l in lojas if l.get("valor") and l.get("data") and l.get("embalagem")
                   and not l.get("aPartir") and idade(l["data"]) <= RECENTE_DIAS]
        if validas:
            m = min(validas, key=lambda l: (l["valor"] / l["embalagem"], l["loja"] not in AFILIADAS))
            novo = {"valor": m["valor"], "loja": m["loja"], "data": m["data"], "url": m.get("url", "")}
            if any(oferta.get(c) != v for c, v in novo.items()):
                if (oferta.get("valor"), oferta.get("loja")) != (m["valor"], m["loja"]):
                    avisos.append(f"{k}: oferta {oferta.get('valor')} ({oferta.get('loja')}) -> {m['valor']} ({m['loja']})")
                w["oferta"] = oferta = {"afiliado": "", **oferta, **novo}
            hist = w.setdefault("historico", [])
            if m["data"] == hoje:
                ponto = {"data": hoje, "valor": m["valor"], "loja": m["loja"]}
                if hist and hist[-1].get("data") == hoje:
                    hist[-1] = ponto
                else:
                    hist.append(ponto)
        elif ruins and oferta.get("loja") in ruins:
            w["oferta"] = {**oferta, "valor": None, "loja": None, "data": None, "url": ""}
    return avisos


def main():
    arq = sys.argv[1] if len(sys.argv) > 1 else "precos.json"
    with open(arq, encoding="utf-8-sig") as f:
        dados = json.load(f)
    avisos = limpar(dados)
    with open(arq, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(dados, ensure_ascii=False, indent=2) + "\n")
    print("\n".join(avisos) or "nada a corrigir")


if __name__ == "__main__":
    main()
