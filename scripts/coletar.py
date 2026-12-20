#!/usr/bin/env python3
"""Coleta os dados da Câmara Municipal de Campinas (SAPL) e gera dados.json.

Só usa a biblioteca padrão do Python. Se qualquer verificação falhar, sai com
erro e NÃO escreve dados.json: o site continua com a última versão boa.
"""
import json, os, re, sys, time, unicodedata, datetime, threading
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen

BASE = "https://sapl.campinas.sp.leg.br/api"
UA = "RadarCampinas/1.0 (projeto civico independente; github.com/henriqueinssdeobra-gif/radar-campinas)"
SAIDA = os.environ.get("SAIDA", "dados.json")
WORKERS = 4
PARTIDOS = {"REPUB": "REPUBLICANOS", "CIDAD": "CIDADANIA"}


def get(url, tentativas=6):
    if url.startswith("/"):
        url = BASE + url
    for i in range(tentativas):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:  # noqa
            if i == tentativas - 1:
                raise RuntimeError(f"falhou: {url}: {e}")
            time.sleep(1.5 * (i + 1))


def paginas(url):
    """Itera todas as linhas de uma lista paginada."""
    url += ("&" if "?" in url else "?") + "page_size=100"
    while url:
        r = get(url)
        for x in r["results"]:
            yield x
        url = r["pagination"]["links"]["next"]


def tipo(s):
    return re.sub(r" n[º°].*$", "", s)


def classificar(s, e):
    t, e = tipo(s), e or ""
    if t == "Indicação":
        return "hom" if re.search(r"denomina|t[ií]tulo de cidad|medalha", e, re.I) else "mel"
    if t == "Requerimento":
        return "hom" if re.search(r"aplauso|parabeniz|congratul|pesar|homenage|voto de", e, re.I) else "cob"
    if t == "Moção":
        return "hom"
    if re.match(r"Projeto de Lei|Proposta de Emenda", t):
        return "hom" if re.search(r"t[ií]tulo de cidad|medalha|denomina|institui o dia|dia municipal|semana|comemorativ", e, re.I) else "lei"
    if t == "Projeto de Decreto Legislativo":
        return "hom" if re.search(r"t[ií]tulo|medalha|comenda|honor|diploma|cidad", e, re.I) else "out"
    if t == "Projeto de Resolução":
        return "out"
    return None


CATS = [
    ("Trânsito", r"tr[âa]nsito|sinaliza|lombada|faixa de|ponto de [ôo]nibus|transporte|linha de|sem[áa]foro|estacionamento|ciclovia|mobilidade|redutor"),
    ("Limpeza e poda", r"limpeza|poda|capina|entulho|mato|lixo|ro[cç]agem|ro[cç]ada|[áa]rvore"),
    ("Asfalto e buracos", r"asfalt|buraco|pavimenta|recapeamento|cascalh|cal[cç]ada"),
    ("Praças e lazer", r"pra[cç]a|parque|lazer|academia|quadra|playground|campo de futebol"),
    ("Água e esgoto", r"[áa]gua|esgoto|bueiro|boca de lobo|galeria|drenagem|alagamento|c[óo]rrego"),
    ("Iluminação", r"ilumina|l[âa]mpada|poste|lumin[áa]ria"),
    ("Saúde", r"sa[úu]de|ubs|posto de sa|hospital|m[ée]dic|upa|consulta|vacina"),
    ("Segurança", r"seguran[cç]a|guarda municipal|policiamento|c[âa]mera"),
]
CATS = [(n, re.compile(p, re.I)) for n, p in CATS]


def assunto(e):
    for n, rx in CATS:
        if rx.search(e or ""):
            return n
    return "Outros pedidos"


def sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


ROMANOS = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "dic"}
MINUSC = {"da", "de", "do", "das", "dos", "e"}


def titulo(s):
    s = re.sub(r"\s+", " ", s.strip().lower())
    out = []
    for i, w in enumerate(s.split(" ")):
        if w in ROMANOS:
            out.append(w.upper())
        elif w in MINUSC and i > 0:
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


RX_BAIRRO = re.compile(r"(?:NO |DO |NA |DA )?(?:BAIRRO|JARDIM|JD\.?|VILA|PARQUE|CONJUNTO HABITACIONAL|RESIDENCIAL|CIDADE|CHÁCARA|SÍTIO|DISTRITO|LOTEAMENTO)\s+[^,;\.\-–\(\)]{2,40}$", re.I)
RX_BAIRRO2 = re.compile(r"\s[-–]\s*([^-–,;]{3,40})$")
RX_RUA = re.compile(r"\b(RUA|AVENIDA|AV\.|ALAMEDA|ESTRADA|TRAVESSA|PRAÇA|RODOVIA)\s+([A-ZÀ-Ú][^,;\-–\d]{3,45}?)(?=\s*(?:,|;|\s[-–]\s|\sN[º°O]|\sNÚMERO|\sNUMERO|\sALTURA|\sEM FRENTE|\s\d|\.|$))", re.I)


def extrair_bairro(e):
    e = re.sub(r"[\.\s]+$", "", e or "")
    m2 = RX_BAIRRO2.search(e)
    b = None
    if m2:
        b = m2.group(1).strip()
    else:
        m = RX_BAIRRO.search(e)
        if m:
            b = re.sub(r"^(NO |DO |NA |DA )", "", m.group(0), flags=re.I)
            b = re.sub(r"^BAIRRO\s+", "", b, flags=re.I).strip()
    if not b or re.search(r"\d{3,}|^N[ºO°]", b, re.I) or len(b) < 4:
        return None
    return titulo(re.sub(r"^(no |do |na |da )", "", b, flags=re.I))


def main():
    hoje = datetime.date.today().isoformat()
    print("Coleta de", hoje, flush=True)

    # --- legislatura atual
    legs = get("/parlamentares/legislatura/?page_size=100")["results"]
    atual = [l for l in legs if l["data_inicio"] <= hoje <= l["data_fim"]]
    if len(atual) != 1:
        raise RuntimeError("não achei uma legislatura atual única")
    LEG = atual[0]
    leg_id, leg_ini = LEG["id"], LEG["data_inicio"]
    print("Legislatura", LEG["numero"], leg_ini, flush=True)

    mand = list(paginas(f"/parlamentares/mandato/?legislatura={leg_id}"))
    pids = sorted({m["parlamentar"] for m in mand})
    print("mandatos", len(mand), "parlamentares", len(pids), flush=True)

    with ThreadPoolExecutor(WORKERS) as ex:
        det = dict(zip(pids, ex.map(lambda p: get(f"/parlamentares/parlamentar/{p}/"), pids)))
    partidos = {x["id"]: x["sigla"] for x in paginas("/parlamentares/partido/?")}

    def partido(p):
        fs = [f for f in paginas(f"/parlamentares/filiacao/?parlamentar={p}") if not f.get("data_desfiliacao")]
        fs.sort(key=lambda f: f.get("data") or "", reverse=True)
        sig = partidos.get(fs[0]["partido"]) if fs else None
        return PARTIDOS.get(sig, sig)

    def autor_id(p):
        a = get(f"/base/autor/?object_id={p}&page_size=100")
        a = a.get("results", a)
        for x in a:
            if x.get("content_type") == 1:
                return x["id"]
        return None

    with ThreadPoolExecutor(WORKERS) as ex:
        part = dict(zip(pids, ex.map(partido, pids)))
        aut_id = dict(zip(pids, ex.map(autor_id, pids)))
    print("partidos e autores ok", flush=True)

    # --- sessões da legislatura (para achar a primeira votação)
    sess = [s for s in get("/sessao/sessaoplenaria/?page_size=5000") if s["legislatura_numero"] == LEG["numero"]]
    min_s = min(s["id"] for s in sess)
    od = get(f"/sessao/ordemdia/?sessao_plenaria={min_s}&page_size=100")["results"]
    o1 = min(x["id"] for x in od)
    tp = get("/sessao/registrovotacao/?page_size=100")["pagination"]["total_pages"]
    thr, pg = None, tp
    while pg > 0 and thr is None:
        r = get(f"/sessao/registrovotacao/?page_size=100&page={pg}")
        abaixo = [x["id"] for x in r["results"] if x.get("ordem") is not None and x["ordem"] < o1]
        if abaixo:
            thr = max(abaixo)
        pg -= 1
    if thr is None:
        raise RuntimeError("não achei a primeira votação da legislatura")
    print("votações a partir do id", thr, flush=True)

    # --- votos (do fim para o começo)
    tpv = get("/sessao/votoparlamentar/?page_size=100")["pagination"]["total_pages"]
    votos, vistos, votacoes = {}, set(), set()
    pagina, sem_novos = tpv, 0
    while pagina > 0 and sem_novos < 6:
        lote = list(range(pagina, max(pagina - 4, 0), -1))
        pagina -= len(lote)
        with ThreadPoolExecutor(WORKERS) as ex:
            rs = list(ex.map(lambda n: get(f"/sessao/votoparlamentar/?page_size=100&page={n}"), lote))
        novos = 0
        for r in rs:
            for x in r["results"]:
                if x["votacao"] > thr and x["id"] not in vistos:
                    vistos.add(x["id"]); votacoes.add(x["votacao"]); novos += 1
                    c = votos.setdefault(x["parlamentar"], {})
                    c[x["voto"]] = c.get(x["voto"], 0) + 1
        sem_novos = 0 if novos else sem_novos + len(lote)
    print("votações com voto individual", len(votacoes), flush=True)

    # --- matérias da legislatura
    mat = {}
    for ano in range(int(leg_ini[:4]), int(hoje[:4]) + 1):
        n0 = len(mat)
        for x in paginas(f"/materia/materialegislativa/?ano={ano}"):
            mat[x["id"]] = (x["__str__"], x["ementa"] or "", x["data_apresentacao"] or "")
        print("matérias", ano, len(mat) - n0, flush=True)

    def autorias(p):
        if not aut_id.get(p):
            return p, set()
        return p, {a["materia"] for a in paginas(f"/materia/autoria/?autor={aut_id[p]}") if a["materia"] in mat}

    with ThreadPoolExecutor(WORKERS) as ex:
        aut = dict(ex.map(autorias, pids))
    print("autorias ok", flush=True)

    # --- agregação
    cidade = {"mel": 0, "cob": 0, "hom": 0, "lei": 0, "out": 0}
    cat = {}
    classe = {}
    for i, (s, e, d) in mat.items():
        c = classificar(s, e)
        classe[i] = c
        if c:
            cidade[c] += 1
            if c == "mel":
                a = assunto(e); cat[a] = cat.get(a, 0) + 1
    inv = {}
    for p, ids in aut.items():
        for i in ids:
            inv.setdefault(i, set()).add(p)

    bairros, ruas = {}, {}
    for i, (s, e, d) in mat.items():
        if classe[i] != "mel":
            continue
        b = extrair_bairro(e)
        if not b:
            continue
        k = sem_acento(b)
        bairros.setdefault(k, {}).setdefault(b, 0)
        bairros[k][b] += 1
        m = RX_RUA.search(re.sub(r"[\.\s]+$", "", e))
        if m:
            via = titulo(m.group(1).replace("AV.", "AVENIDA") + " " + m.group(2))
            ch = (via, b, assunto(e))
            o = ruas.setdefault(ch, {"n": 0, "v": set(), "a": "9999", "z": "0000"})
            o["n"] += 1
            o["v"] |= inv.get(i, set())
            o["a"], o["z"] = min(o["a"], d), max(o["z"], d)
    B = sorted(((max(v, key=v.get), sum(v.values())) for v in bairros.values()), key=lambda x: -x[1])
    B = [[n, c] for n, c in B if c >= 12][:150]
    R = sorted(((k, o) for k, o in ruas.items() if o["n"] >= 6 and len(o["v"]) >= 2), key=lambda x: -x[1]["n"])[:24]
    R = [[k[0], k[1], k[2], o["n"], len(o["v"]), o["a"], o["z"]] for k, o in R]

    nomes = {p: det[p]["nome_parlamentar"] for p in pids}
    rotulo = {"mel": "Pedido de melhoria", "cob": "Pergunta ou cobrança", "hom": "Homenagem", "lei": "Proposta de lei", "out": "Outros"}
    recentes = sorted((i for i, c in classe.items() if c in ("mel", "cob", "hom", "lei")), key=lambda i: (mat[i][2], i), reverse=True)[:8]
    L = [[i, mat[i][0], mat[i][1].capitalize(), mat[i][2], rotulo[classe[i]], sorted(nomes[p] for p in inv.get(i, []))] for i in recentes]

    V = []
    for p in pids:
        ms = [m for m in mand if m["parlamentar"] == p]
        g = {"mel": 0, "cob": 0, "hom": 0, "lei": 0, "out": 0}
        for i in aut[p]:
            if classe.get(i):
                g[classe[i]] += 1
        v = votos.get(p, {})
        V.append([p, nomes[p], part[p], 1 if any(m["titular"] for m in ms) else 0,
                  min(m["data_inicio_mandato"] for m in ms), max(m["data_fim_mandato"] for m in ms),
                  [g["mel"], g["cob"], g["hom"], g["lei"], g["out"]],
                  [v.get("Sim", 0), v.get("Não", 0), v.get("Abstenção", 0), v.get("Ausente", 0),
                   v.get("Presidente não vota", 0) + v.get("Não Votou", 0)]])
    V.sort(key=lambda r: -sum(r[6]))

    dados = {"coleta": hoje, "votac": len(votacoes), "city": cidade,
             "cat": sorted(cat.items(), key=lambda x: -x[1]), "v": V, "B": B, "R": R, "L": L}

    # --- verificações: se algo estiver estranho, não publica
    problemas = []
    total = sum(cidade.values())
    if len(V) < 30: problemas.append(f"poucos vereadores: {len(V)}")
    if total < 1000: problemas.append(f"poucas matérias: {total}")
    if len(votacoes) < 50: problemas.append(f"poucas votações: {len(votacoes)}")
    if sum(sum(r[6]) for r in V) < total * 0.5: problemas.append("autorias não batem com as matérias")
    if len(B) < 20: problemas.append("poucos bairros")
    if os.path.exists(SAIDA):
        antigo = json.load(open(SAIDA, encoding="utf-8"))
        ta = sum(antigo["city"].values())
        if total < ta * 0.95: problemas.append(f"matérias caíram de {ta} para {total}")
        if len(votacoes) < antigo["votac"] * 0.95: problemas.append("votações caíram")
    if problemas:
        print("COLETA REJEITADA:", "; ".join(problemas), file=sys.stderr)
        sys.exit(1)
    with open(SAIDA, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, separators=(",", ":"))
    print("ok:", total, "matérias,", len(V), "vereadores,", len(votacoes), "votações", flush=True)


if __name__ == "__main__":
    main()
