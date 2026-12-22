# Radar Campinas

O que cada vereador de Campinas-SP fez desde a posse, só com dados oficiais do
sistema legislativo da Câmara (https://sapl.campinas.sp.leg.br).

- `scripts/coletar.py` baixa os dados e gera `dados.json`. Se a coleta vier incompleta
  ou estranha, o script falha e o arquivo não muda.
- `index.html` é o site; lê `dados.json`.
- `.github/workflows/atualizar.yml` roda todo dia de madrugada e republica o site.

Projeto independente, sem vínculo com a Câmara, a Prefeitura ou partido.
Contagens: cada proposta é contada uma vez por autor (a API repete linhas).
Presença não é calculada: o registro da Câmara é incompleto.
Gastos de gabinete vêm do Portal da Transparência da Câmara (https://transparencia.campinas.sp.leg.br).

`scripts/prefeitura.py` coleta os pagamentos da Prefeitura (dados abertos) e grava `prefeitura.json`, com as compras sem licitação. O portal não aceita conexão a partir do GitHub, então essa parte é atualizada de um computador no Brasil, não pelo robô diário.
