# Radar de Licitações

O Radar ajuda equipes comerciais a encontrar oportunidades de venda ao setor público. Ele coleta contratações divulgadas no [Portal Nacional de Contratações Públicas (PNCP)](https://pncp.gov.br/), classifica os editais por área e permite consultar prazos, órgãos, municípios e valores estimados. Cada resultado pode levar ao edital original.

A coleta diária cobre **Minas Gerais**. Para outros estados, é possível solicitar uma busca sob demanda. Os dados ficam no PostgreSQL do Supabase e podem ser consultados pelo Telegram, pelo terminal ou em um relatório do Power BI.

## Sobre este projeto

Desenvolvido por **Carolina Rocha** durante a Imersão Engenharia de Dados Agêntica da [Xperiun](https://xperiun.com) (dezembro de 2026).

O projeto foi construído com agentes de IA trabalhando como um time, seguindo as regras do [AGENTS.md](AGENTS.md):

- **Claude Code** construiu a coleta, as consultas, a skill do Hermes e o painel.
- **Codex** construiu o pipeline e a classificação por área e, na última etapa, revisou o projeto inteiro sem editar.
- Cada agente só edita os próprios arquivos. Toda mudança parte do [PRD](PRD.md) e da [SPEC](SPEC.md).
- O agente que conversa pelo Telegram acessa o banco com um usuário **somente leitura**, restrito à camada ouro e ao histórico de coletas.
- Nenhuma credencial fica no código: só no `.env` local (fora do Git) e nos secrets do GitHub.

[Como consultar](#como-consultar) · [Arquitetura](#arquitetura) · [Instalação no Windows](#instalação-no-windows) · [Coleta](#coleta) · [Power BI](#power-bi) · [Diagnóstico](#diagnóstico)

## Como consultar

No Telegram, abra a conversa com o bot autorizado do Hermes. Experimente estas perguntas.

- Quais editais de TI foram publicados ontem em MG?
- Quais editais ainda abertos em Belo Horizonte encerram esta semana?
- Qual é o maior edital de Obras em MG neste mês? Inclua o link.
- Quando foi a última coleta e quantos editais estão disponíveis?

Para uma nova busca, por exemplo “Busque editais de São Paulo dos últimos três dias”, o Hermes deve mostrar o período, a UF e a estimativa de duração e aguardar confirmação antes de iniciar a coleta.

**Como interpretar a resposta**

- **Divulgado** é a situação registrada pelo PNCP. Para saber se ainda é possível apresentar uma proposta, confira a abertura e o encerramento, inclusive o horário.
- **Valor não informado** significa que não há estimativa positiva disponível. Somar os valores conhecidos pode subestimar o total das contratações.
- **Sem resultados** pode indicar falta de cobertura. Confira a última coleta, a UF e o período antes de comparar meses. Compare intervalos equivalentes.
- Para decidir se vai participar, confira o edital e suas atualizações no PNCP. O Radar usa os campos da API e não lê os anexos em PDF.

## Arquitetura

```mermaid
flowchart TD
    A[GitHub Actions] --> B[coletar.py]
    M[Busca manual confirmada] --> B
    P[API do PNCP] -->|Publicações| B
    B --> H[(radar.coletas)]
    B --> C[(radar.bronze)]
    C --> D[pipeline.py]
    R[areas.csv] --> F[areas.py]
    F --> D
    D --> E[(radar.prata)]
    E --> V[View radar.ouro]
    H -->|Histórico| Q[consultar.py]
    V --> Q
    Q --> T[Hermes e Telegram]
    V --> X[exportar_ouro.py]
    X --> Y[dados/ouro.csv]
    Y --> Z[Power BI Desktop]
```

| Objeto no PostgreSQL | O que contém | Como é usado |
|---|---|---|
| `radar.bronze` | JSON original, identificador do PNCP, UF da busca e instante da coleta | Preserva o registro mais recente por edital. Uma nova busca pode atualizar o mesmo identificador. |
| `radar.prata` | Uma linha por edital, com órgão, município, UF, modalidade, situação, objeto, valor, datas, link e área | O pipeline reconstrói a tabela a partir da bronze em uma transação. |
| `radar.ouro` | Editais com situação “Divulgada no PNCP” e dias até o encerramento | É a fonte das consultas e do painel. A contagem de dias usa o calendário de Brasília. |
| `radar.coletas` | Início, fim, UF, dias, páginas, novos, atualizados e situação de cada execução | Permite acompanhar falhas e impede duas coletas simultâneas. |

A ouro pode ter menos registros que a prata. Um edital com zero dias para encerrar pode já ter encerrado hoje. Verifique `encerra_em` para saber a hora exata.

### Classificação por área

O [areas.csv](areas.csv) guarda as regras de negócio. O [classificador](areas.py) compara palavras e expressões sem diferenciar maiúsculas ou acentos e reconhece variações de plural. A primeira linha que combinar define a área.

| Coluna | Função |
|---|---|
| `area` | Nome da categoria |
| `incluir` | Termos que indicam a categoria |
| `excluir` | Termos que impedem essa classificação |
| `ignorar` | Expressões removidas antes da comparação daquela área |
| `destaque` | Indica se a área recebe destaque no resumo |

Por exemplo, “mão de obra” é ignorada na regra de Obras. Um objeto que não corresponda a nenhuma regra recebe **Outros**. As colunas são separadas por ponto e vírgula e os termos de cada lista, por vírgula. A classificação é feita por regras, sem IA. Alterações no CSV exigem aprovação da responsável pelo projeto e passam a valer no próximo processamento.

## Instalação no Windows

Os exemplos usam PowerShell, Python 3.11 e a pasta raiz do repositório. Para rodar o projeto, você precisa do seu próprio projeto no Supabase, com o schema `radar` provisionado, e das conexões configuradas no `.env`.

```powershell
git clone https://github.com/CarolRocha28/radar-eda.git
Set-Location radar-eda
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Conexões com o Supabase

Use [`.env.example`](.env.example) como referência para configurar um arquivo local `.env` na raiz. Preencha apenas as variáveis necessárias à sua função.

| Variável | Uso |
|---|---|
| `DATABASE_URL_LEITURA` | Consultas, Hermes e exportação. O papel `radar_leitor` tem SELECT em `radar.ouro` e `radar.coletas`. |
| `DATABASE_URL` | Coleta e transformação. Necessária para gravar na bronze, atualizar o histórico e reconstruir as camadas. |

Não envie credenciais pelo chat, não as grave no código e não versione o arquivo `.env`. Para o GitHub Actions, cadastre a conexão de escrita como secret do repositório.

> **Banco novo ou migração histórica**
> Os comandos deste guia pressupõem o schema `radar` já provisionado. As [migrações SQL](supabase/migrations) registram a evolução do projeto. A migração 003 remove tabelas e dados. Não reaplique a sequência em uma base populada. O [migrador histórico](migrar_duckdb.py) usa DuckDB apenas para importar dados antigos.

### Conferir a conexão de leitura

```powershell
.\.venv\Scripts\python.exe consultar.py --status
.\.venv\Scripts\python.exe consultar.py --esquema
.\.venv\Scripts\python.exe consultar.py --resumo
```

O primeiro comando mostra a situação da coleta. O segundo lista os campos da ouro. O terceiro resume as publicações de ontem por área e destaca o maior valor informado nas áreas selecionadas.

Para contar os editais de MG por área, execute:

```powershell
.\.venv\Scripts\python.exe consultar.py "SELECT area, COUNT(*) AS editais FROM radar.ouro WHERE uf = 'MG' GROUP BY area ORDER BY editais DESC"
```

O programa mostra até 30 linhas por consulta. Use filtros ou agrupamentos para explorar conjuntos maiores.

## Coleta

O [coletor](coletar.py) consulta as publicações do PNCP por UF, período e modalidade. Por padrão, busca pregão eletrônico (6), dispensa (8) e concorrência eletrônica (4).

### Busca manual

Comece pela estimativa. Ela consulta a primeira página de cada modalidade e não grava registros no banco.

```powershell
.\.venv\Scripts\python.exe coletar.py --uf MG --dias 7 --estimar
```

Após conferir o período e a estimativa, execute a coleta desejada com a conexão de escrita:

```powershell
.\.venv\Scripts\python.exe coletar.py --uf MG --dias 7
```

O coletor grava os lotes na bronze e chama o [pipeline](pipeline.py) automaticamente. Para restringir uma busca, acrescente, por exemplo, `--modalidades 6` tanto à estimativa quanto à coleta.

- Cada busca manual cobre até sete dias, incluindo o dia atual.
- São permitidas até três buscas manuais por hora. Falhas contam no limite. Estimativas e tentativas barradas pela trava ficam de fora.
- Cada execução permite até 300 tentativas HTTP. O coletor aguarda em caso de limitação pelo PNCP.
- A opção `--diaria` fica reservada à automação. O Hermes não deve utilizá-la.

Para reclassificar a base depois de uma mudança aprovada nas regras, confirme que não há coleta ativa e execute `.\.venv\Scripts\python.exe pipeline.py`. Essa operação reconstrói a prata e a ouro sem fazer nova chamada ao PNCP.

### Automação no GitHub

O [workflow de coleta diária](.github/workflows/coletar_diaria.yml) está programado para **05h UTC, às 2h de Brasília**, com MG e sete dias por padrão. Também permite execução manual em [Actions → Coleta Diaria](https://github.com/CarolRocha28/radar-eda/actions/workflows/coletar_diaria.yml).

A execução na nuvem independe do computador local. Verifique a conclusão no GitHub e confirme o resultado com `consultar.py --status`. A coleta atualiza o Supabase. A exportação para o Power BI e o envio de mensagens pelo Telegram são etapas separadas.

## Hermes e Telegram

A [skill Radar](hermes/radar/SKILL.md) orienta o Hermes a chamar `consultar.py` e a informar os filtros e links dos editais. O gateway do Hermes precisa estar ativo e configurado para atender somente o usuário autorizado.

Em outra máquina, revise os caminhos absolutos da skill antes de instalar. Com autorização para atualizar a instalação local do Hermes no Windows, execute:

```powershell
.\.venv\Scripts\python.exe instalar_skill.py
```

Confirme que `radar-licitacoes` aparece habilitada em `hermes skills list`. Para validar, pergunte ao bot quantos editais estão disponíveis e compare a resposta com `--status`.

O Hermes envia diariamente pelo Telegram o resumo dos editais publicados no dia anterior, gerado pela skill Radar com `consultar.py --resumo` a partir da camada ouro do Supabase.

## Power BI

O relatório usa uma cópia dos dados da ouro. Para atualizar essa cópia, execute:

```powershell
.\.venv\Scripts\python.exe exportar_ouro.py
```

1. Confira a quantidade de registros informada pelo exportador.
2. Abra [Radar.pbip](pbi/Radar.pbip) no Power BI Desktop, mantendo juntas as pastas do relatório e do modelo semântico.
3. Se a pasta do projeto mudou, ajuste a variável `Pasta` no [modelo da tabela ouro](pbi/Radar.SemanticModel/definition/tables/ouro.tmdl) para localizar `dados/ouro.csv`.
4. Clique em **Atualizar**. Confira o total de editais sem filtros e navegue entre **Visão geral** e **Editais**.

> A correção de abertura do painel foi testada localmente na branch `nuvem` e ainda não integra esta versão da `main`. Se o Desktop recusar o projeto, use a versão corrigida quando ela for publicada. O CSV continua disponível para análise.

## Diagnóstico

| Sintoma | O que verificar |
|---|---|
| A consulta falha ao conectar | Confira se a configuração de leitura está disponível e se o papel tem acesso à ouro e ao histórico. |
| Não há editais de ontem | Confira a última coleta bem-sucedida, a UF, o período e a área antes de concluir que não houve publicações. |
| O GitHub Actions falhou | Consulte a etapa de coleta e o histórico. Se houve falha de conexão com o PNCP, confirme se a execução terminou antes de tentar novamente. |
| O bot não responde | Verifique o gateway, a conexão do Telegram, a autorização do usuário e os caminhos da skill. |
| Os dias para encerrar estão defasados | Exporte novamente o CSV e atualize o relatório. A coluna é dinâmica na ouro e fica fixa no arquivo exportado. |

## Documentação do projeto

- [PRD](PRD.md) descreve o público, o problema e as perguntas de negócio.
- [SPEC](SPEC.md) reúne a arquitetura e os critérios de aceite. A seção 7 define a versão em nuvem e prevalece sobre as instruções anteriores.
- [AGENTS.md](AGENTS.md) registra as responsabilidades, os limites de edição e as regras de trabalho.
