"""Cria o estante.db com as tabelas e a semente inicial.

Pode ser executado mais de uma vez sem duplicar nada:
- tabelas usam CREATE TABLE IF NOT EXISTS;
- leitores e usuário usam INSERT OR IGNORE (e-mail e nome são UNIQUE);
- livros e empréstimos só são semeados se a tabela de livros estiver vazia.

Este é o único arquivo, além de banco.py, que contém SQL (script de criação inicial).
"""
import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from banco import CAMINHO_BANCO, conectar

PRAZO_DIAS = 14

TABELAS = """
CREATE TABLE IF NOT EXISTS livros (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo      TEXT    NOT NULL,
    autor       TEXT    NOT NULL,
    ano         INTEGER,
    exemplares  INTEGER NOT NULL CHECK (exemplares >= 0),
    disponiveis INTEGER NOT NULL CHECK (disponiveis >= 0 AND disponiveis <= exemplares)
);

CREATE TABLE IF NOT EXISTS leitores (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    nome     TEXT NOT NULL,
    email    TEXT NOT NULL UNIQUE,
    telefone TEXT
);

CREATE TABLE IF NOT EXISTS emprestimos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    livro_id        INTEGER NOT NULL REFERENCES livros(id),
    leitor_id       INTEGER NOT NULL REFERENCES leitores(id),
    data_emprestimo TEXT    NOT NULL,
    data_prevista   TEXT    NOT NULL,
    data_devolucao  TEXT
);

CREATE TABLE IF NOT EXISTS usuarios (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    nome       TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL
);
"""

# (titulo, autor, ano, exemplares)
LIVROS = [
    ("Dom Casmurro", "Machado de Assis", 1899, 3),
    ("Memórias Póstumas de Brás Cubas", "Machado de Assis", 1881, 2),
    ("O Cortiço", "Aluísio Azevedo", 1890, 2),
    ("Grande Sertão: Veredas", "João Guimarães Rosa", 1956, 1),
    ("Vidas Secas", "Graciliano Ramos", 1938, 2),
    ("A Hora da Estrela", "Clarice Lispector", 1977, 2),
    ("Capitães da Areia", "Jorge Amado", 1937, 3),
    ("Iracema", "José de Alencar", 1865, 2),
]

# (nome, email, telefone)
LEITORES = [
    ("Ana Beatriz Souza", "ana.souza@exemplo.com.br", "(83) 99999-0001"),
    ("Carlos Eduardo Lima", "carlos.lima@exemplo.com.br", "(83) 99999-0002"),
    ("Mariana Alves", "mariana.alves@exemplo.com.br", "(83) 99999-0003"),
]

# (titulo do livro, email do leitor, dias desde o empréstimo)
# Prazo de 14 dias: 19 dias atrás => prevista há 5 dias (atrasado);
# 3 e 7 dias atrás => ainda no prazo.
EMPRESTIMOS = [
    ("Grande Sertão: Veredas", "ana.souza@exemplo.com.br", 19),
    ("Dom Casmurro", "carlos.lima@exemplo.com.br", 7),
    ("Capitães da Areia", "mariana.alves@exemplo.com.br", 3),
]


def criar_tabelas(conexao: sqlite3.Connection) -> None:
    conexao.executescript(TABELAS)


def semear_usuario(conexao: sqlite3.Connection) -> None:
    conexao.execute(
        "INSERT OR IGNORE INTO usuarios (nome, senha_hash) VALUES (?, ?)",
        ("admin", generate_password_hash(os.environ.get("ADMIN_SENHA", "trocar123"))),
    )


def semear_leitores(conexao: sqlite3.Connection) -> None:
    conexao.executemany(
        "INSERT OR IGNORE INTO leitores (nome, email, telefone) VALUES (?, ?, ?)",
        LEITORES,
    )


def semear_livros_e_emprestimos(conexao: sqlite3.Connection, hoje: date) -> None:
    """Insere livros e empréstimos juntos, para `disponiveis` nascer coerente."""
    ativos_por_livro = {}
    for titulo, _email, _dias in EMPRESTIMOS:
        ativos_por_livro[titulo] = ativos_por_livro.get(titulo, 0) + 1

    for titulo, autor, ano, exemplares in LIVROS:
        disponiveis = exemplares - ativos_por_livro.get(titulo, 0)
        conexao.execute(
            "INSERT INTO livros (titulo, autor, ano, exemplares, disponiveis) "
            "VALUES (?, ?, ?, ?, ?)",
            (titulo, autor, ano, exemplares, disponiveis),
        )

    for titulo, email, dias_atras in EMPRESTIMOS:
        livro_id = conexao.execute(
            "SELECT id FROM livros WHERE titulo = ?", (titulo,)
        ).fetchone()["id"]
        leitor_id = conexao.execute(
            "SELECT id FROM leitores WHERE email = ?", (email,)
        ).fetchone()["id"]
        emprestado_em = hoje - timedelta(days=dias_atras)
        prevista = emprestado_em + timedelta(days=PRAZO_DIAS)
        conexao.execute(
            "INSERT INTO emprestimos (livro_id, leitor_id, data_emprestimo, data_prevista) "
            "VALUES (?, ?, ?, ?)",
            (livro_id, leitor_id, emprestado_em.isoformat(), prevista.isoformat()),
        )


def main() -> None:
    hoje = date.today()
    with closing(conectar()) as conexao, conexao:
        criar_tabelas(conexao)
        semear_usuario(conexao)
        semear_leitores(conexao)

        total_livros = conexao.execute("SELECT COUNT(*) FROM livros").fetchone()[0]
        if total_livros == 0:
            semear_livros_e_emprestimos(conexao, hoje)
            print("Semente de livros e empréstimos criada.")
        else:
            print("Livros já existem: semente de livros e empréstimos ignorada.")

    print(f"Banco pronto em {CAMINHO_BANCO}")


if __name__ == "__main__":
    main()
