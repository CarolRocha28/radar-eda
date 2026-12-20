# PRD: Radar de Licitações

## Problema
Empresas que vendem para o governo perdem oportunidades porque os editais saem todo dia, espalhados, e ninguém tem tempo de olhar o PNCP.

## Quem usa
O dono ou gestor comercial de uma empresa que vende para órgãos públicos de Minas Gerais.

## O que o produto faz
1. Coleta todo dia os editais novos de MG no PNCP.
2. Organiza em camadas: bronze (como veio), prata (limpo) e ouro (pronto para perguntas).
3. Classifica cada edital por área, com palavras-chave, sem IA. As áreas são definidas pelo usuário no `areas.csv`; os agentes podem sugerir, mas não alteram sozinhos.
4. Responde perguntas pelo Telegram, por meio do Hermes.
5. Gera um resumo do dia quando o usuário pede.
6. Busca editais de outros estados quando o usuário pede, com confirmação.
7. Mostra um painel no Power BI a partir da camada ouro.

## Perguntas que precisa responder
- Quais editais de TI saíram ontem em MG?
- Quais fecham esta semana em Belo Horizonte?
- Qual é o maior edital de obras do mês?
- Como está este mês comparado ao anterior?

## Deu certo quando
- A coleta roda duas vezes sem duplicar editais.
- Os testes do SPEC passam.
- Uma pessoa manda as perguntas acima no Telegram e recebe respostas certas, com o link do edital.

## Regras
- O Hermes só lê o banco. Quem grava é o programa de coleta.
- Toda busca nova passa pelo coletor do projeto e pelas camadas. O Hermes não improvisa chamadas à API.
- Só o usuário autorizado conversa com o bot.

## Fora do escopo agora
OpenRouter, medição de custo, leitura do PDF do edital e outros portais além do PNCP.
Próxima etapa: banco na nuvem (Supabase), coleta diária automática (GitHub Actions) e resumo enviado sozinho às 8h.

Fonte: API de consulta do PNCP, https://pncp.gov.br/api/consulta
