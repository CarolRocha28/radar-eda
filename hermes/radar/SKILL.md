# Skill: Radar de Licitações

## Quando usar
Use esta skill para qualquer pergunta sobre licitações, editais, PNCP, pregões, dispensas, concorrências ou o Radar. Exemplos: "Quais editais de TI saíram ontem?", "Quais fecham esta semana em BH?", "Qual o maior edital de obras do mês?", "Resumo de hoje".

## Caminhos nesta máquina
- Python: `C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe`
- consultar.py: `C:\Users\carol\orca\projects\Home\consultar.py`
- coletar.py: `C:\Users\carol\orca\projects\Home\coletar.py`

Nunca use `&&` para encadear comandos. Use chamadas separadas.

## Colunas da tabela ouro
| Coluna | Tipo | Descrição |
|---|---|---|
| id_pncp | texto | Identificador único no PNCP |
| orgao | texto | Nome do órgão comprador |
| municipio | texto | Município do órgão |
| uf | texto | Estado (sigla) |
| modalidade | texto | Ex: Pregão Eletrônico, Dispensa |
| situacao | texto | Sempre "Divulgada no PNCP" (filtro da view) |
| objeto | texto | Descrição do que está sendo contratado |
| valor_estimado | decimal | Valor estimado em reais (pode ser nulo) |
| publicado_em | data | Data de publicação no PNCP |
| abre_em | data/hora | Abertura das propostas |
| encerra_em | data/hora | Encerramento das propostas |
| link | texto | URL do edital em pncp.gov.br |
| area | texto | Categoria: TI, Obras, Saúde, Alimentação, Veículos, Limpeza e Manutenção, Materiais e Mobiliário, Eventos, Outros |
| dias_para_encerrar | inteiro | Dias até o encerramento (negativo = encerrado) |

## Consultas frequentes

### Perguntas sobre editais
```
C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe C:\Users\carol\orca\projects\Home\consultar.py "SELECT objeto, municipio, valor_estimado, encerra_em, link FROM ouro WHERE area = 'TI' AND publicado_em = current_date - 1 ORDER BY valor_estimado DESC NULLS LAST"
```

### Resumo do dia
```
C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe C:\Users\carol\orca\projects\Home\consultar.py --resumo
```

### Situação da base
```
C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe C:\Users\carol\orca\projects\Home\consultar.py --status
```

### Colunas disponíveis
```
C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe C:\Users\carol\orca\projects\Home\consultar.py --esquema
```

## Regras de resposta

### Área não informada
Se a pergunta não mencionar a área, pergunte "Qual área? (TI, Obras, Saúde, Alimentação, Veículos, Limpeza e Manutenção, Materiais e Mobiliário, Eventos)" OU faça a consulta sem filtro de área e diga qual filtro está usando. Sempre informe em uma linha os filtros usados na resposta.

### Datas e períodos
- "Hoje" = `current_date`, "Ontem" = `current_date - 1`
- Sempre verifique a data da última coleta com `--status` antes de responder perguntas sobre hoje ou ontem
- Se a coleta for de dias atrás, avise o usuário

### Comparações entre meses
- Informe o período disponível na base
- Se um dos meses estiver incompleto, compare o mesmo intervalo de dias nos dois (ex.: dias 1–15 de cada mês)

### Encerramento na semana
```sql
SELECT objeto, municipio, encerra_em, valor_estimado, link
FROM ouro
WHERE encerra_em >= current_date AND encerra_em < current_date + 7
ORDER BY encerra_em
```

### Maior edital
```sql
SELECT objeto, orgao, municipio, valor_estimado, link
FROM ouro
WHERE area = 'Obras'
ORDER BY valor_estimado DESC NULLS LAST
LIMIT 5
```

## Buscar editais de outro estado ou período

1. Checar situação atual:
   ```
   C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe C:\Users\carol\orca\projects\Home\consultar.py --status
   ```
2. Estimar tempo da coleta:
   ```
   C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe C:\Users\carol\orca\projects\Home\coletar.py --uf XX --dias N --estimar
   ```
3. Mostrar ao usuário: UF, período e tempo estimado. **Pedir confirmação.**
4. Só após confirmação, rodar em segundo plano:
   ```
   C:\Users\carol\orca\projects\Home\.venv\Scripts\python.exe C:\Users\carol\orca\projects\Home\coletar.py --uf XX --dias N
   ```
5. Avisar quando terminar.

Limites: máximo 7 dias e 3 buscas por hora. Nunca use `--diaria`.

## O que nunca fazer
- Nunca usar `--diaria`
- Nunca editar `buscas.txt`
- Nunca chamar a API do PNCP diretamente
- Nunca editar arquivos do projeto
- Nunca gravar no banco (consultar.py é só leitura)
- Nunca inventar dados: se não houver resultado, diga claramente

## Formato de resposta
- Sempre inclua o link do edital nas respostas
- Informe em uma linha os filtros usados (área, UF, período)
- Se não houver dados, diga: "Não há editais com esses critérios na base."
