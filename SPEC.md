# SPEC: Radar de Licitações

API -> bronze -> prata -> ouro -> consultas -> Hermes no Telegram e painel no Power BI

Banco: um arquivo DuckDB, `radar.duckdb`, na raiz do projeto.
Todos os programas acham `radar.duckdb`, `areas.csv` e os outros arquivos a partir da pasta do próprio script.
O Python do projeto fica em `.venv` na raiz do projeto.

## Ondas
- Onda 1: Claude faz `coletar.py`.
- Onda 2, ao mesmo tempo: Codex faz `areas.py` e `pipeline.py`; Claude faz `consultar.py`.
- Onda 3: Claude faz a skill do Hermes e o `instalar_skill.py`; Codex revisa todos os arquivos sem editar.
- Onda 4: Claude faz o `exportar_ouro.py` e o painel do Power BI.

## O que sabemos do PNCP
- 7 dias de MG nas modalidades 6, 8 e 4 dão cerca de 2.400 editais, 50 páginas e 7 a 9 minutos.
- O PNCP bloqueia com erro 429 por cerca de 50 segundos a cada 7 páginas.
- Editais novos aparecem a qualquer hora do dia.

## 1. coletar.py (Claude)
Uso: `python coletar.py --uf MG --dias 7`
- Endpoint: GET https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao
- Parâmetros: `dataInicial` e `dataFinal` no formato AAAAMMDD, `codigoModalidadeContratacao`, `uf`, `pagina` e `tamanhoPagina=50`.
- A modalidade é obrigatória, então faça uma busca para cada uma: 6 (pregão eletrônico), 8 (dispensa) e 4 (concorrência eletrônica). Aceite `--modalidades 6,8,4` para mudar.
- Percorra as páginas até acabar, usando `totalPaginas` da resposta.
- Resposta 204 ou lista vazia não é erro.

Limites
- User-Agent `RadarLicitacoes/1.0` e timeout de 60 segundos. Espere 1 segundo entre páginas.
- Erro 429: espere o `Retry-After` (em segundos ou em formato de data HTTP) ou, sem ele, 55 segundos.
- Outras falhas: até 3 tentativas, esperando 5, 10 e 20 segundos.
- No máximo 300 páginas por execução, contando as páginas tentadas, não só as lidas.

Seguro por padrão
- Toda coleta é limitada: no máximo 7 dias e 3 buscas por hora, registradas em `buscas.txt` (fora do Git).
- Uma busca que falha conta no limite. O `--estimar` e a busca barrada pela trava não contam.
- Só a coleta diária usa `--diaria`, que libera esses limites. O Hermes nunca usa `--diaria`.

Trava
- `coleta.lock` garante uma coleta por vez. Guarda a hora de início e é apagada ao terminar, mesmo com erro.
- Com mais de 90 minutos, a trava é considerada abandonada: avise, apague e siga.

Estimativa
- `python coletar.py --uf XX --dias N --estimar` lê só a primeira página de cada modalidade e mostra UF, período, páginas e tempo (1 minuto a cada 7 páginas), sem gravar nada.

Gravação
- Tabela bronze: `id_pncp` (campo `numeroControlePNCP`), `json` (o registro inteiro, como veio), `uf_busca`, `coletado_em`.
- Se o `id_pncp` já existe, atualize o json. Nunca duplique. Registro sem `id_pncp` não é gravado.
- Falha no meio mantém o que foi gravado e sai com código de erro.
- Ao final, rode `pipeline.py` com `RADAR_COLETA=1`, ainda com a trava.
- Imprima: quantos registros vieram, quantos são novos e quantos foram atualizados.

Aceite
- Nenhum `id_pncp` repetido.
- Uma segunda coleta só cria linhas para editais que a primeira não trouxe.
- Com `coleta.lock` presente, a segunda execução sai sem coletar.
- `--estimar` não grava nada.
- Sem `--diaria`, `--dias 8` é recusado e a 4ª busca na mesma hora é barrada.

## 2. areas.py e areas.csv (Codex)
As áreas são decisão de negócio e ficam no `areas.csv`, que é do usuário. Os agentes podem sugerir mudanças, mas só alteram o arquivo com a aprovação dele.
- `areas.csv`: colunas `area`, `incluir`, `excluir`, `ignorar` e `destaque` (sim ou não), separadas por ponto e vírgula. Dentro de cada coluna, as palavras são separadas por vírgula.
- A prioridade é a ordem das linhas: vale a primeira área que combina.
- O texto do objeto é comparado sem acento e em minúsculas, com palavras inteiras e aceitando plural.
- Antes de procurar as palavras, o programa apaga do objeto as expressões de `ignorar` (ex.: "mão de obra" em Obras).
- Se o objeto tiver uma palavra de `excluir`, aquela área não vale.
- Nada combina: Outros.
- `areas.py` expõe `classificar(objeto)` e a lista das áreas com destaque.

Aceite
- Outros abaixo de 60%.
- 20 editais de TI sorteados, com pelo menos 16 corretos; 10 de cada outra área, com pelo menos 8.
- A conferência usa um sorteio novo a cada rodada.

## 3. pipeline.py (Codex)
Recria prata e ouro a partir da bronze.
- Se rodar sozinho com `coleta.lock` presente, avise e saia. Com `RADAR_COLETA=1`, siga. Trava com mais de 90 minutos: só avise (quem apaga é o coletor).

Prata, uma linha por edital, extraída do json:
- `id_pncp`
- `orgao` (`orgaoEntidade.razaoSocial`)
- `municipio` (`unidadeOrgao.municipioNome`)
- `uf` (`unidadeOrgao.ufSigla`)
- `modalidade` (`modalidadeNome`)
- `situacao` (`situacaoCompraNome`)
- `objeto` (`objetoCompra`)
- `valor_estimado` (`valorTotalEstimado`; todo valor zero é tratado como não informado e fica vazio)
- `publicado_em` (`dataPublicacaoPncp`)
- `abre_em` (`dataAberturaProposta`)
- `encerra_em` (`dataEncerramentoProposta`)
- `link`: https://pncp.gov.br/app/editais/{orgaoEntidade.cnpj}/{anoCompra}/{sequencialCompra}
- `area` (de `areas.classificar`)

Ouro: uma VIEW sobre a prata, só com editais em situação "Divulgada no PNCP", mais a coluna `dias_para_encerrar` (de hoje até `encerra_em`).

Aceite
- Prata tem o mesmo número de editais distintos da bronze.
- Toda linha da prata tem área.
- Nenhum valor estimado negativo.
- Imprime quantos editais há por área.

## 4. consultar.py (Claude)
É a única porta do Hermes para o banco. Abre com `read_only=True`.
- `python consultar.py "SELECT ..."`: aceita só SELECT ou WITH, só sobre ouro. Recusa qualquer outra coisa. Limita a 30 linhas. Imprime em texto simples, com valores em reais no formato brasileiro.
- `python consultar.py --resumo`: editais publicados ontem, total por área e, para cada área com destaque, o total e o maior edital, com link. Usa os destaques do `areas.py`.
- `python consultar.py --esquema`: lista as colunas da ouro.
- `python consultar.py --status`: data da última coleta, total de editais e se há coleta rodando (trava abandonada: só avisa).
- Se o banco estiver ocupado, espere 2 segundos e tente de novo, até 5 vezes.

Aceite
- `python consultar.py "DELETE FROM ouro"` é recusado.
- `--resumo` e `--status` rodam sem erro.

## 5. Skill do Hermes (Claude)
Crie `hermes/radar/SKILL.md`, no formato de skill do Hermes, com:
- Quando usar: perguntas sobre licitações, editais, PNCP ou o Radar.
- Os caminhos completos, nesta máquina, do Python da `.venv` e de cada script, sem `&&`.
- As colunas da ouro escritas no próprio texto, para não rodar `--esquema` a cada pergunta.
- Para perguntas: `python consultar.py "SELECT ..."`.
- Para o resumo: `python consultar.py --resumo`.
- Em perguntas sobre hoje ou ontem: informar a data da última coleta (`--status`).
- Quando a pergunta não disser a área, perguntar ou dizer qual filtro está usando. Toda resposta diz, em uma linha, os filtros usados.
- Em comparações: informar o período disponível; se um dos meses estiver incompleto, comparar o mesmo intervalo de dias nos dois.
- Para buscar outro estado ou período: rodar `--status`, depois `--estimar`, mostrar UF, período e tempo estimado, pedir confirmação e só então rodar `python coletar.py --uf XX --dias N` em segundo plano, avisando ao terminar. No máximo 7 dias e 3 buscas por hora.
- Nunca usar `--diaria`, nunca mexer no `buscas.txt`, nunca chamar a API do PNCP de outro jeito, nunca editar arquivos do projeto e nunca gravar no banco.
- Sempre responder com o link do edital e dizer quando não houver dados.

`instalar_skill.py` copia a skill para a pasta de skills do Hermes neste Windows e avisa se nada mudou. Pergunte antes de rodar.

## 6. Painel no Power BI (Claude)
- `exportar_ouro.py` salva a camada ouro em `dados/ouro.csv` (UTF-8, vírgula como separador, ponto como decimal).
- Projeto do Power BI em `pbi/`, chamado Radar, no formato .pbip, com modelo em TMDL e relatório em PBIR, seguindo o formato oficial atual da Microsoft. Todos os JSON precisam ser válidos.
- O modelo lê `dados/ouro.csv` com os tipos certos (datas, valor como número).
- Para atualizar: rodar `exportar_ouro.py` e clicar em Atualizar no Power BI.

## 7. Nuvem (versão 2)

Em caso de conflito com as seções 1 a 6, vale esta seção.

- O banco sai do DuckDB e vai para um Postgres no Supabase, no schema radar, com as tabelas bronze, prata, coletas e a view ouro. O DuckDB fica só para a migração.
- A conexão vem de duas variáveis do .env: DATABASE_URL (escrita, usada pela coleta) e DATABASE_URL_LEITURA (só leitura, usada pelo consultar e pelo Hermes).
- A coleta roda todo dia pelo GitHub Actions, com os secrets do GitHub.
- Uma trava impede duas coletas ao mesmo tempo.

## Por que estas regras
- Classificação com palavras inteiras, expressões e exclusões: palavras soltas como "rede" classificam errado ("rede de ensino" não é TI).
- Os limites valem sempre e só `--diaria` libera: esquecer uma opção não pode liberar a coleta.
- As áreas ficam no `areas.csv`: categoria é decisão de negócio, do usuário.
