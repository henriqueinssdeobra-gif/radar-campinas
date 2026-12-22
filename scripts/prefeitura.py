#!/usr/bin/env python3
"""Compras sem licitação da Prefeitura de Campinas, desde jan 2025.

Fonte: interface oficial de dados abertos (getDespesas, fase pagamento).
Grava prefeitura.json. Se algo vier estranho, sai com erro e não mexe no arquivo.

Regras (iguais para todos):
- só compras e serviços: modalidade 3390/4490, elementos 30, 32, 33, 35, 37, 39, 40, 51, 52;
- sem o poder Legislativo;
- só empresas e entidades com CNPJ (pessoa física nunca entra);
- fora: órgãos públicos, empresas municipais, concessionárias de água/energia/gás, correios e bancos públicos;
- microempreendedor individual conta nos totais, mas não aparece pelo nome;

O portal não aceita conexão a partir do GitHub: rodar de um computador no Brasil.
- "sem licitação" = tipo com DISPENSA, INEXIGIBILIDADE ou COMPRA DIRETA.
"""
import datetime, html, json, os, re, sys, time, urllib.request

URL = "https://portal-transparencia.campinas.sp.gov.br/index.php?action=ws&mode=getDespesas"
SAIDA = "prefeitura.json"
ELEMENTO = re.compile(r"^(3390|4490)(30|32|33|35|37|39|40|51|52)")
SEM = re.compile(r"DISPENSA|INEXIG|COMPRA DIRETA", re.I)
PUBLICO = re.compile(
    r"\bTRIBUNAL\b|\bMUNICIP(IO|IOS|AL)\b|\bPREFEITURA\b|\bSECRETARIA\b|RECEITA FEDERAL|\bMINIST[EÉ]RIO\b|"
    r"INSTITUTO NACIONAL|\bC[AÂ]MARA MUNICIPAL|ABASTECIMENTO DE [AÁ]GUA|\bSANASA\b|FOR[CÇ]A E LUZ|\bCPFL\b|"
    r"\bCORREIOS\b|IMPRENSA OFICIAL|CAIXA ECON[OÔ]MICA|BANCO DO BRASIL|\bSETEC\b|\bEMDEC\b|\bCAMPREV\b|"
    r"ESTADO DE S[AÃ]O PAULO|UNIVERSIDADE ESTADUAL|FAZENDA DO ESTADO|"
    r"\bFUNAP\b|COMPANHIA DE G[AÁ]S|INFORMACOES DA PREVIDENCIA|AG[EÊ]NCIA PAULISTA DE PROMO", re.I)
MEI = re.compile(r"^\d{2}\.?\d{3}\.?\d{3}\b|\b\d{11}\b")  # microempreendedor: nome de pessoa
CREDOR = re.compile(r"^\s*(\d{2}\.\d{3}\.\d{3})/(\d{4}-\d{2})\s*-\s*(.+?)\s*$")


def limpo(s):
    return " ".join(html.unescape(s or "").split())


def nome_secretaria(s):
    return re.sub(r"^\d+\s*-\s*", "", limpo(s))


def resumir(linhas):
    sec, emp = {}, {}
    total = sem = nao = 0.0
    for x in linhas:
        if "Legislativo" in limpo(x.get("poder")) or not ELEMENTO.match(x.get("NaturezaDESC") or ""):
            continue
        m = CREDOR.match(limpo(x.get("CredorDESCc") or x.get("CredorDESC")))
        if not m:
            continue  # sem CNPJ: pessoa física ou registro sem identificação
        raiz, _, nome = m.groups()
        if PUBLICO.search(nome):
            continue
        mei = bool(MEI.search(nome))
        nome = re.sub(r"\s*\b\d{11}\b", "", nome)  # MEI traz CPF colado no nome
        v = float(x.get("ValorTransacao") or 0)
        tipo = limpo(x.get("TipoLicitacaoDesc"))
        s = nome_secretaria(x.get("UnidadeGestoraDESC"))
        total += v
        d = sec.setdefault(s, [0.0, 0.0])
        d[0] += v
        if "SE APLICA" in tipo.upper() or not tipo:
            nao += v
        if not SEM.search(tipo):
            continue
        sem += v
        d[1] += v
        e = emp.setdefault(raiz, {"n": nome, "v": 0.0, "q": 0, "d": 0.0, "i": 0.0, "c": 0.0, "s": {}})
        e["mei"] = e.get("mei", False) or mei
        e["v"] += v
        e["q"] += 1
        e["i" if "INEXIG" in tipo.upper() else "d" if "DISPENSA" in tipo.upper() else "c"] += v
        e["s"][s] = e["s"].get(s, 0.0) + v
    secretarias = sorted(([n, round(t), round(x)] for n, (t, x) in sec.items() if t >= 1_000_000), key=lambda r: -r[1])
    # empresa: [nome, pago sem licitação, nº de pagamentos, dispensa, inexigibilidade, compra direta, principal secretaria]
    empresas = sorted(([e["n"], round(e["v"]), e["q"], round(e["d"]), round(e["i"]), round(e["c"]),
                        max(e["s"], key=e["s"].get)] for e in emp.values() if e["v"] > 0 and not e["mei"]), key=lambda r: -r[1])
    return {"total": round(total), "sem": round(sem), "nao_aplica": round(nao), "sec": secretarias,
            "n_emp": sum(1 for e in emp.values() if e["v"] > 0), "emp": empresas[:300]}


# O portal devolve vazio quando o último mês tem menos de 31 dias; por isso os pares.
PERIODOS = [(1, 1), (2, 3), (4, 5), (6, 7), (8, 8), (9, 10), (11, 12)]


def baixar(ano, mes, fim):
    u = f"{URL}&ano={ano}&mesinicio={mes}&mestermino={fim}&tipotr=pagamento"
    for i in range(5):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "RadarCampinas/1.0 (+https://radarcampinas.org)"})
            with urllib.request.urlopen(req, timeout=300) as r:
                j = json.loads(r.read().decode("utf-8", "replace"))
            if not isinstance(j, list):
                raise ValueError("resposta não é lista")
            return j
        except Exception as e:  # rede instável: espera e tenta de novo
            print(f"{mes:02d}/{ano} tentativa {i + 1}: {e}", flush=True)
            time.sleep(20 * (i + 1))
    raise SystemExit(f"não consegui baixar {mes:02d}/{ano}")


def main():
    hoje = datetime.date.today()
    linhas, ate = [], ""
    for ano in range(2025, hoje.year + 1):
        for mes, fim in PERIODOS:
            if (ano, mes) > (hoje.year, hoje.month):
                break
            j = baixar(ano, mes, fim)
            print(f"{mes:02d}-{fim:02d}/{ano}: {len(j)} pagamentos", flush=True)
            meses = {(x.get("mesAno") or "")[:7] for x in j}
            for m in range(mes, fim + 1):
                chave = f"{ano}-{m:02d}"
                if chave in meses:
                    ate = max(ate, chave)
                elif (hoje.year - ano) * 12 + hoje.month - m >= 2:
                    raise SystemExit(f"mês antigo veio vazio: {chave}")
            linhas += j
    r = resumir(linhas)
    antigo = json.load(open(SAIDA, encoding="utf-8")) if os.path.exists(SAIDA) else None
    if r["total"] < 500_000_000 or len(r["sec"]) < 8 or r["n_emp"] < 50 or not 0 < r["sem"] < r["total"] * 0.6:
        raise SystemExit(f"resultado estranho: total={r['total']} sem={r['sem']} sec={len(r['sec'])} emp={r['n_emp']}")
    if antigo and r["total"] < antigo["total"] * 0.95:
        raise SystemExit("total caiu mais de 5% em relação à última coleta")
    r.update(coleta=hoje.isoformat(), ate=ate)
    with open(SAIDA, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, separators=(",", ":"))
    print("ok: total", r["total"], "sem licitação", r["sem"], "empresas", r["n_emp"])


if __name__ == "__main__":
    main()
