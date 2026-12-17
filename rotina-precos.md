# Coleta diária de preços (rotina da nuvem, 7h10)

Instruções da rotina "Compara Whey - coleta diária de preços". Para mudar a rotina, edite este arquivo.

Atualize os preços de whey protein do site Compara Whey. Os dados ficam no arquivo `precos.json` na raiz deste repositório (leekh-cyber/compara-whey-dados). O site lê esse arquivo direto do branch `main`, então as mudanças precisam chegar ao `main`.

## Formato do precos.json
```
{ "atualizado": "AAAA-MM-DD", "wheys": { "<id>": {
    "oferta": { "valor": número|null, "loja": texto|null, "data": "AAAA-MM-DD"|null, "url": texto, "afiliado": texto },
    "historico": [ { "data": "AAAA-MM-DD", "valor": número, "loja": texto } ],
    "lojas": [ { "loja": texto, "url": texto, "valor": número, "data": "AAAA-MM-DD", "embalagem": gramas, "historico": [ { "data": "AAAA-MM-DD", "valor": número } ] } ]
} } }
```
Mantenha esse formato, as mesmas chaves `id` e JSON válido (2 espaços de indentação). Pontos antigos do histórico podem não ter `loja`; não os altere. Crie o campo `lojas` onde ainda não existir.

**Produto novo:** se um `id` da lista abaixo ainda não existir em `wheys`, crie a entrada só quando encontrar um preço válido. Se não encontrar preço, não crie a entrada.

## Produtos (id: produto, tamanho do pote do preço)
- integralmedica-100-pure: Integralmédica Whey 100% Pure, 900 g
- max-100-whey: Max Titanium 100% Whey, 900 g
- growth-concentrado: Growth Supplements Whey Protein Concentrado 80%, 900 g ou 1 kg (grave a `embalagem` certa de cada loja)
- growth-isolado: Growth Supplements Whey Protein Isolado 90%, 1 kg
- on-gold-standard: Optimum Nutrition 100% Whey Gold Standard, 907 g
- essential-hi-whey: Essential Nutrition H.I. Whey, 375 g
- black-skull-whey-zero: Black Skull Whey Zero (isolado), 907 g
- probiotica-pure-whey: Probiótica 100% Pure Whey, 900 g
- dux-concentrado: Dux Nutrition Whey Protein Concentrado, 900 g
- max-top-whey-3w: Max Titanium Top Whey 3W Mais Performance, 900 g
- atlhetica-best-whey: Atlhetica Nutrition Best Whey (não o Best Whey Iso), 900 g
- vitafor-isofort: Vitafor Isofort, 900 g
- darkness-dark-whey: Darkness (Integralmédica) Dark Whey 100%, 2,3 kg
- adaptogen-tasty-iso: Adaptogen Tasty Iso Whey, 900 g
- new-millen-iso: New Millen ISO Whey, 900 g (NÃO é o "Isolate Protein" nem o "Whey Isolate Protein Zero Lactose" da New Millen, que são outra linha; recuse esses)
- under-labz-crush: Under Labz 100% Whey Crush, 900 g
- under-labz-iso-hydro: Under Labz Iso Hydro Whey Crush, 907 g
- integralmedica-nutri-whey: Integralmédica Nutri Whey Protein, 907 g
- growth-3w: Growth Supplements 3W Whey Protein, 1 kg
- growth-hidrolisado: Growth Supplements Whey Protein Hidrolisado, 1 kg
- growth-zero-lactose: Growth Supplements Whey Protein Zero Lactose (concentrado 80%), 1 kg
- growth-medium: Growth Supplements Medium Whey, 1 kg
- integralmedica-iso-triple-zero: Integralmédica Whey Isolado Iso Triple Zero, 900 g
- max-iso-whey: Max Titanium Iso Whey (isolado), 900 g
- black-skull-whey-hd: Black Skull Whey 100% HD, 900 g
- dux-isolado: Dux Nutrition Whey Protein Isolado (não o All Natural), 900 g
- dux-hidrolisado: Dux Nutrition Whey Protein Hydro (hidrolisado), 900 g
- probiotica-3w: Probiótica 3 Whey Protein, 900 g
- probiotica-iso-pro: Probiótica Iso Pro Whey, 900 g
- atlhetica-best-whey-iso: Atlhetica Nutrition Best Whey Iso, 900 g
- vitafor-whey-fort-3w: Vitafor Whey Fort 3W, 900 g
- new-millen-whey-100: New Millen Whey 100% (concentrado), 900 g
- adaptogen-tasty-whey-3w: Adaptogen Tasty Whey 3W, 900 g
- essential-cacao-whey: Essential Nutrition Cacao Whey, lata de 420 g (15 doses)

## Lojas de afiliado (sempre tente o preço delas)
O site mostra os links de afiliado do dono (Mercado Livre e Shopee) a partir de um arquivo do próprio site; você **só registra o preço**. Para cada whey que **já tem** a loja "Mercado Livre" em `lojas` no `precos.json`, busque o preço atual daquele anúncio no Mercado Livre (WebSearch com o nome do produto + "mercado livre", ou o título/ID da página que está em `url`). Use o preço à vista/Pix. Para essa loja, atualize só `valor`, `data` e `historico`: **nunca altere `url` nem `embalagem` do Mercado Livre**, que são corrigidos à mão pelo dono. O growth-concentrado do Mercado Livre é o pacote de 1 kg (`embalagem` 1000).
**Nunca crie a loja "Mercado Livre" em um whey que não a tem** (ex.: new-millen-iso e integralmedica-nutri-whey estão sem anúncio).
Shopee: o site já tem links de afiliado da Shopee; se encontrar um preço da Shopee que atenda aos critérios, grave normalmente com `"loja": "Shopee"`.

## Como buscar os preços
As lojas bloqueiam acesso direto vindo deste servidor (403, verificação anti-robô). **Não tente contornar essas verificações** (nada de trocar user-agent, proxies ou repetir para burlar bloqueio). Use a ferramenta **WebSearch**, que lê as páginas pelo lado do buscador:
1. Para cada produto, faça buscas WebSearch (modo "standard"; use "extended" se a primeira vier vaga) como `"<marca> <produto> <tamanho> preço"`. Dê preferência a páginas de loja (Mercado Livre loja oficial, loja oficial da marca, Amazon, Droga Raia/Drogasil, Netshoes, Centauro, GSN, Matéria Prima, Panvel, Shopee). Agregadores como Buscapé/Zoom servem só se citarem a loja e o preço. Faça as buscas em paralelo.
2. **Critérios para aceitar um preço:** o resultado mostra a **loja**, o **valor** e o **produto certo** (mesma marca e linha; qualquer sabor serve) no **mesmo tamanho de pote** (exceto o Mercado Livre do growth-concentrado, que é 1 kg). 900 g e 907 g contam como o mesmo tamanho. **Recuse** se o resultado disser que está esgotado/indisponível, se for kit/combo/"2 unidades" ou outro tamanho. Não é preciso confirmação explícita de estoque.
3. Junte **todas as lojas diferentes** com preço aceito hoje (não só a mais barata): elas alimentam `lojas`. Use como `url` o link da página do produto na loja (não o do agregador). **A `url` tem que abrir um único produto:** recuse o preço se só houver página de busca, marca, categoria ou filtro (ex.: `magazineluiza.com.br/busca/...`, `centauro.com.br/nav/...`), porque nela não dá para saber de qual produto é o preço.
4. **Nunca invente nem estime preço.** Se nenhum resultado atender ao item 2, não mude nada naquele produto. Tente todos os 34.

## Como gravar
### `lojas` (até 4 por whey)
- Use sempre o mesmo nome de loja (ex.: "Mercado Livre", "Shopee", "Droga Raia", "Drogasil", "Amazon", "Growth (oficial)").
- Para cada loja com preço aceito hoje: se já existe em `lojas`, atualize `valor`, `data`, `url` (menos no Mercado Livre, ver acima) e confira a `embalagem` (peso em gramas do anúncio: se a página diz 1 kg, é 1000) e acrescente `{ "data": hoje, "valor" }` ao `historico` dela (se já houver ponto de hoje, troque o valor). Se não existe, crie a entrada com `historico` de um ponto.
- Ordem de prioridade para ocupar as 4 vagas: (1) Mercado Livre e Shopee (lojas de afiliado); (2) as outras lojas pelo menor preço de hoje. Se passar de 4, remova a loja que não é de afiliado com o preço mais antigo (`data`) ou, empatando, a mais cara.
- Loja que não apareceu hoje continua na lista (sem ponto novo).
### `oferta` e `historico` (como antes)
- Entre os preços aceitos de hoje **no tamanho do produto**, use o **menor** (prefira o valor à vista/Pix). **Não compare com o preço já gravado**: grave o menor preço válido de hoje mesmo que seja maior que o anterior.
- Atualize `oferta.valor`, `oferta.loja`, `oferta.url` e `oferta.data` (data de hoje, horário de Brasília). **Nunca altere `oferta.afiliado`.** Se `afiliado` estiver preenchido, só atualize `valor` e `data` quando o preço encontrado for da mesma loja do link de afiliado.
- `historico`, um ponto por dia, **sempre com a loja**: se o último item já for de hoje, troque `valor` e `loja` apenas se o novo preço for menor; senão, acrescente `{ "data": hoje, "valor": preço, "loja": loja }` ao final.
### Publicar
- Se pelo menos um produto foi atualizado: atualize `atualizado` com a data de hoje, rode `python3 .github/scripts/limpar_precos.py precos.json` (confere links, pesos e a `oferta`; ponha no resumo o que ele corrigir), valide o JSON (`python3 -m json.tool precos.json > /dev/null`), faça commit com a mensagem `Preços de AAAA-MM-DD` e envie direto para o `main` (`git push origin HEAD:main`). Se o push direto for recusado, abra um pull request para o `main` com o mesmo título e diga isso no resumo.

## Resultado
Termine com um resumo curto em português: quantas lojas cada whey ficou tendo, os preços do Mercado Livre encontrados, quais produtos ficaram sem preço e se o push para o `main` deu certo.
