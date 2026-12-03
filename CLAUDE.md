# Estante

Sistema de uma biblioteca comunitária, feito aos poucos por uma pessoa iniciante: uma entrega por vez.
Fale em português, explique o que fez em linguagem simples.

## Como rodar

- Ambiente: `.venv` do projeto (`pip install -r requirements.txt`).
- App: ▶ no `app.py` (ou `python app.py`), abre em http://127.0.0.1:5001
- Banco: `python criar_banco.py` (já foi executado uma vez; ver regras).

## REGRAS

- Stack fixa: Flask + Jinja + sqlite3. Sem ORM, JavaScript, framework de CSS ou biblioteca nova.
- Todo SQL fica em `banco.py`, sempre com placeholder `?`.
  - Única exceção: `criar_banco.py` (script de criação inicial) tem o seu próprio SQL.
- Toda função que acessa o banco abre a conexão por `banco.conectar()`.
- Tela nova usa só as classes do `static/style.css`: nada de style inline nem cor fora do `:root`.
- Uma entrega por prompt; não refatore o que já funciona.
- Depois da fundação, não execute scripts que alterem o `estante.db`. Os testes no navegador são do usuário.
- Ao terminar cada entrega: confira a sintaxe, explique o diff por arquivo e pare.

## Estrutura

- `app.py`: rotas. Lê o formulário, chama `banco.py`, renderiza o template.
- `banco.py`: conexão e todo o SQL do app.
- `criar_banco.py`: cria as 4 tabelas e a semente (idempotente).
- `templates/base.html`: menu lateral, mensagens flash e bloco `conteudo`. Telas novas estendem esse arquivo.
- `static/style.css`: design system (card, card de número, tabela, formulário, botões, badges, busca, estado vazio, flash).

## Convenções

- Flash: `flash("texto", "sucesso")` ou `flash("texto", "erro")`.
- Datas no banco em texto ISO (`AAAA-MM-DD`). Atrasado = sem `data_devolucao` e `data_prevista` anterior a hoje.
- Regras de negócio: prazo de 14 dias; só empresta com exemplar disponível; no máximo 3 empréstimos ativos por leitor; devolver devolve o exemplar.
- Datas: no banco `AAAA-MM-DD`; na tela só pelo filtro Jinja `data_br` (definido em `app.py`), nunca formatar em outro lugar.
- "Hoje" vem de `date.today()` no Python e entra no SQL por placeholder; o status do empréstimo (devolvido, atrasado, no prazo) é calculado em `banco.listar_emprestimos`.

## Pendências conhecidas

- `app.secret_key` usa uma chave de desenvolvimento quando `ESTANTE_SECRET_KEY` não está definida. Na entrega de login, exigir a variável.
- Os formulários POST (livros e os próximos) ainda não têm proteção CSRF. Entra junto com o login.
- A página 404 é a padrão do Flask, sem o visual da Estante.
- O usuário `admin` da semente tem a senha `trocar123`. Trocar na entrega de login.
