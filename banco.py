"""Acesso ao banco de dados da Estante.

Toda função que fala com o SQLite abre a conexão por `conectar()`.
Todo SQL do app fica neste arquivo, sempre com placeholder `?`.
"""
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from enum import Enum
from pathlib import Path

CAMINHO_BANCO = Path(__file__).resolve().parent / "estante.db"


def conectar() -> sqlite3.Connection:
    """Abre uma conexão com o estante.db.

    - `row_factory`: as linhas se comportam como dicionários (linha["titulo"]).
    - `foreign_keys`: o SQLite só respeita chaves estrangeiras se isso for ligado
      a cada conexão; sem isso, um empréstimo poderia apontar para um livro que não existe.

    Quem chama é responsável por fechar a conexão.
    """
    conexao = sqlite3.connect(CAMINHO_BANCO)
    conexao.row_factory = sqlite3.Row
    conexao.execute("PRAGMA foreign_keys = ON")
    return conexao


def _escapar_like(termo: str) -> str:
    """Faz % e _ digitados pela pessoa valerem como letras comuns na busca com LIKE."""
    return termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def buscar_livro(livro_id: int) -> sqlite3.Row | None:
    """Devolve o livro pelo id, ou None se não existir."""
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT id, titulo, autor, ano, exemplares, disponiveis FROM livros WHERE id = ?",
            (livro_id,),
        ).fetchone()


def criar_livro(titulo: str, autor: str, ano: int | None, exemplares: int) -> None:
    """Cadastra um livro. Todos os exemplares nascem disponíveis."""
    with closing(conectar()) as conexao, conexao:
        conexao.execute(
            "INSERT INTO livros (titulo, autor, ano, exemplares, disponiveis) VALUES (?, ?, ?, ?, ?)",
            (titulo, autor, ano, exemplares, exemplares),
        )


def atualizar_livro(livro_id: int, titulo: str, autor: str, ano: int | None, exemplares: int) -> bool:
    """Atualiza o livro; `disponiveis` muda a mesma diferença que `exemplares`.

    O WHERE só deixa passar se `disponiveis` continuar >= 0, ou seja, se o novo total
    ainda cobre os exemplares emprestados agora. A checagem acontece dentro do próprio
    UPDATE, então um empréstimo que entre no meio da edição não escapa dela.
    Devolve True se atualizou, False se o livro não existe ou a regra barrou.
    """
    with closing(conectar()) as conexao, conexao:
        cursor = conexao.execute(
            "UPDATE livros SET titulo = ?, autor = ?, ano = ?, "
            "disponiveis = disponiveis + (? - exemplares), exemplares = ? "
            "WHERE id = ? AND disponiveis + (? - exemplares) >= 0",
            (titulo, autor, ano, exemplares, exemplares, livro_id, exemplares),
        )
        return cursor.rowcount == 1


def contar_emprestimos_do_livro(livro_id: int) -> int:
    """Quantos empréstimos (ativos ou já devolvidos) apontam para o livro."""
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT COUNT(*) FROM emprestimos WHERE livro_id = ?", (livro_id,)
        ).fetchone()[0]


def excluir_livro(livro_id: int) -> bool:
    """Exclui o livro, a menos que ele apareça em algum empréstimo.

    A trava está no próprio DELETE (NOT EXISTS), então vale mesmo que um empréstimo
    seja criado entre a tela de confirmação e o clique. Devolve True se excluiu.
    """
    with closing(conectar()) as conexao, conexao:
        cursor = conexao.execute(
            "DELETE FROM livros WHERE id = ? "
            "AND NOT EXISTS (SELECT 1 FROM emprestimos WHERE livro_id = ?)",
            (livro_id, livro_id),
        )
        return cursor.rowcount == 1


def listar_livros(busca: str = "") -> list[sqlite3.Row]:
    """Devolve os livros em ordem de título; com `busca`, só os que a contêm no título ou no autor.

    O termo vai por placeholder `?`: nunca é montado dentro do texto do SQL.
    """
    padrao = f"%{_escapar_like(busca.strip())}%"
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT id, titulo, autor, ano, exemplares, disponiveis FROM livros "
            "WHERE titulo LIKE ? ESCAPE '\\' OR autor LIKE ? ESCAPE '\\' "
            "ORDER BY titulo",
            (padrao, padrao),
        ).fetchall()


# --- Empréstimos --------------------------------------------------------------

# Filtro da URL (?status=...) -> quais status calculados ele mostra.
# "ativos" = ainda não devolvidos (no prazo ou atrasados).
STATUS_POR_FILTRO: dict[str, tuple[str, ...]] = {
    "todos": ("no_prazo", "atrasado", "devolvido"),
    "ativos": ("no_prazo", "atrasado"),
    "atrasados": ("atrasado",),
    "devolvidos": ("devolvido",),
}


def listar_emprestimos(filtro: str, hoje: str) -> list[sqlite3.Row]:
    """Junta empréstimos, livros e leitores e calcula o status de cada um.

    - devolvido: tem data_devolucao;
    - atrasado: não tem e data_prevista é anterior a `hoje`;
    - no_prazo: o resto.
    `hoje` chega como texto AAAA-MM-DD (vem de date.today() no Python) e entra por placeholder.
    `filtro` precisa ser uma chave de STATUS_POR_FILTRO. Atrasados primeiro, devolvidos por último.
    """
    status_aceitos = STATUS_POR_FILTRO[filtro]
    marcadores = ", ".join(["?"] * len(status_aceitos))  # só "?", nunca texto da pessoa
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT * FROM ("
            "  SELECT e.id, l.titulo AS livro, r.nome AS leitor,"
            "         e.data_emprestimo, e.data_prevista, e.data_devolucao,"
            "         CASE WHEN e.data_devolucao IS NOT NULL THEN 'devolvido'"
            "              WHEN e.data_prevista < ? THEN 'atrasado'"
            "              ELSE 'no_prazo' END AS status"
            "  FROM emprestimos e"
            "  JOIN livros l ON l.id = e.livro_id"
            "  JOIN leitores r ON r.id = e.leitor_id"
            ") "
            f"WHERE status IN ({marcadores}) "
            "ORDER BY status = 'devolvido', data_prevista, id",
            (hoje, *status_aceitos),
        ).fetchall()


PRAZO_DIAS = 14
MAX_EMPRESTIMOS_ATIVOS = 3


class ResultadoEmprestimo(Enum):
    OK = "ok"
    LIVRO_INEXISTENTE = "livro_inexistente"
    LEITOR_INEXISTENTE = "leitor_inexistente"
    SEM_EXEMPLAR = "sem_exemplar"
    LIMITE_ATINGIDO = "limite_atingido"


def calcular_data_prevista(hoje: date) -> date:
    """Data de devolução de um empréstimo feito em `hoje` (prazo de 14 dias)."""
    return hoje + timedelta(days=PRAZO_DIAS)


def listar_livros_disponiveis() -> list[sqlite3.Row]:
    """Livros com pelo menos um exemplar disponível, em ordem de título."""
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT id, titulo, autor, disponiveis FROM livros WHERE disponiveis > 0 ORDER BY titulo"
        ).fetchall()


def registrar_emprestimo(livro_id: int, leitor_id: int, hoje: date) -> ResultadoEmprestimo:
    """Registra o empréstimo: confere as regras, baixa 1 exemplar e grava, tudo numa transação.

    Uma conexão, um commit (no fim do `with`). Se alguma regra barrar, nada é gravado.
    O BEGIN IMMEDIATE reserva a escrita antes das conferências, então dois pedidos
    simultâneos não conseguem passar pela mesma checagem (o último exemplar, o 3º ativo).
    As datas são calculadas aqui a partir de `hoje`; nunca vêm do formulário.
    """
    with closing(conectar()) as conexao, conexao:
        conexao.execute("BEGIN IMMEDIATE")

        livro = conexao.execute(
            "SELECT disponiveis FROM livros WHERE id = ?", (livro_id,)
        ).fetchone()
        if livro is None:
            return ResultadoEmprestimo.LIVRO_INEXISTENTE
        leitor = conexao.execute("SELECT 1 FROM leitores WHERE id = ?", (leitor_id,)).fetchone()
        if leitor is None:
            return ResultadoEmprestimo.LEITOR_INEXISTENTE
        if livro["disponiveis"] < 1:
            return ResultadoEmprestimo.SEM_EXEMPLAR

        ativos = conexao.execute(
            "SELECT COUNT(*) FROM emprestimos WHERE leitor_id = ? AND data_devolucao IS NULL",
            (leitor_id,),
        ).fetchone()[0]
        if ativos >= MAX_EMPRESTIMOS_ATIVOS:
            return ResultadoEmprestimo.LIMITE_ATINGIDO

        conexao.execute("UPDATE livros SET disponiveis = disponiveis - 1 WHERE id = ?", (livro_id,))
        conexao.execute(
            "INSERT INTO emprestimos (livro_id, leitor_id, data_emprestimo, data_prevista) "
            "VALUES (?, ?, ?, ?)",
            (livro_id, leitor_id, hoje.isoformat(), calcular_data_prevista(hoje).isoformat()),
        )
        return ResultadoEmprestimo.OK


class ResultadoDevolucao(Enum):
    OK = "ok"
    INEXISTENTE = "inexistente"
    JA_DEVOLVIDO = "ja_devolvido"


def buscar_emprestimo(emprestimo_id: int) -> sqlite3.Row | None:
    """Devolve o empréstimo com o título do livro e o nome do leitor, ou None se não existir."""
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT e.id, l.titulo AS livro, r.nome AS leitor, e.data_devolucao "
            "FROM emprestimos e "
            "JOIN livros l ON l.id = e.livro_id "
            "JOIN leitores r ON r.id = e.leitor_id "
            "WHERE e.id = ?",
            (emprestimo_id,),
        ).fetchone()


def registrar_devolucao(emprestimo_id: int, hoje: date) -> ResultadoDevolucao:
    """Grava a data de devolução e devolve 1 exemplar ao livro, tudo numa transação.

    Uma conexão, um commit. Empréstimo que já tem data de devolução é recusado
    sem mexer em nada, então a mesma devolução nunca soma o exemplar duas vezes.
    A data vem de `hoje` (calculada no servidor), nunca do formulário.
    """
    with closing(conectar()) as conexao, conexao:
        conexao.execute("BEGIN IMMEDIATE")

        emprestimo = conexao.execute(
            "SELECT livro_id, data_devolucao FROM emprestimos WHERE id = ?", (emprestimo_id,)
        ).fetchone()
        if emprestimo is None:
            return ResultadoDevolucao.INEXISTENTE
        if emprestimo["data_devolucao"] is not None:
            return ResultadoDevolucao.JA_DEVOLVIDO

        conexao.execute(
            "UPDATE emprestimos SET data_devolucao = ? WHERE id = ?",
            (hoje.isoformat(), emprestimo_id),
        )
        conexao.execute(
            "UPDATE livros SET disponiveis = disponiveis + 1 WHERE id = ?",
            (emprestimo["livro_id"],),
        )
        return ResultadoDevolucao.OK


# --- Painel -------------------------------------------------------------------

# Mesma regra de status de `listar_emprestimos` (devolvido / atrasado / no prazo),
# para as consultas do painel. Recebe `hoje` em UM placeholder `?`.
_STATUS_SQL = (
    "CASE WHEN e.data_devolucao IS NOT NULL THEN 'devolvido' "
    "WHEN e.data_prevista < ? THEN 'atrasado' "
    "ELSE 'no_prazo' END"
)


def resumo_painel(hoje: str) -> sqlite3.Row:
    """Os quatro números do painel, lidos numa única consulta (um retrato só do banco).

    - titulos: COUNT de livros;
    - disponiveis: SUM dos exemplares disponíveis (0 se não houver livros);
    - ativos: empréstimos sem devolução (no prazo ou atrasados);
    - atrasados: ativos com data prevista anterior a `hoje`.
    """
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT (SELECT COUNT(*) FROM livros) AS titulos, "
            "       (SELECT COALESCE(SUM(disponiveis), 0) FROM livros) AS disponiveis, "
            "       COUNT(CASE WHEN status != 'devolvido' THEN 1 END) AS ativos, "
            "       COUNT(CASE WHEN status = 'atrasado' THEN 1 END) AS atrasados "
            f"FROM (SELECT {_STATUS_SQL} AS status FROM emprestimos e)",
            (hoje,),
        ).fetchone()


def listar_emprestimos_recentes(hoje: str, limite: int = 5) -> list[sqlite3.Row]:
    """Os `limite` últimos empréstimos (mais novos primeiro), com o status calculado."""
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT e.id, l.titulo AS livro, r.nome AS leitor, "
            "       e.data_emprestimo, e.data_prevista, e.data_devolucao, "
            f"       {_STATUS_SQL} AS status "
            "FROM emprestimos e "
            "JOIN livros l ON l.id = e.livro_id "
            "JOIN leitores r ON r.id = e.leitor_id "
            "ORDER BY e.data_emprestimo DESC, e.id DESC "
            "LIMIT ?",
            (hoje, limite),
        ).fetchall()


# --- Leitores -----------------------------------------------------------------


def listar_leitores(busca: str = "") -> list[sqlite3.Row]:
    """Devolve os leitores em ordem de nome; com `busca`, só os que a contêm no nome."""
    padrao = f"%{_escapar_like(busca.strip())}%"
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT id, nome, email, telefone FROM leitores "
            "WHERE nome LIKE ? ESCAPE '\\' ORDER BY nome",
            (padrao,),
        ).fetchall()


def buscar_leitor(leitor_id: int) -> sqlite3.Row | None:
    """Devolve o leitor pelo id, ou None se não existir."""
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT id, nome, email, telefone FROM leitores WHERE id = ?", (leitor_id,)
        ).fetchone()


def _e_email_repetido(erro: sqlite3.IntegrityError) -> bool:
    return "leitores.email" in str(erro)


def criar_leitor(nome: str, email: str, telefone: str | None) -> bool:
    """Cadastra um leitor. Devolve False se o e-mail já pertence a outro leitor."""
    try:
        with closing(conectar()) as conexao, conexao:
            conexao.execute(
                "INSERT INTO leitores (nome, email, telefone) VALUES (?, ?, ?)",
                (nome, email, telefone),
            )
    except sqlite3.IntegrityError as erro:
        if not _e_email_repetido(erro):
            raise
        return False
    return True


def atualizar_leitor(leitor_id: int, nome: str, email: str, telefone: str | None) -> bool:
    """Atualiza o leitor. Devolve False se o e-mail já é de outro leitor ou se o leitor sumiu."""
    try:
        with closing(conectar()) as conexao, conexao:
            cursor = conexao.execute(
                "UPDATE leitores SET nome = ?, email = ?, telefone = ? WHERE id = ?",
                (nome, email, telefone, leitor_id),
            )
            return cursor.rowcount == 1
    except sqlite3.IntegrityError as erro:
        if not _e_email_repetido(erro):
            raise
        return False


def contar_emprestimos_do_leitor(leitor_id: int) -> int:
    """Quantos empréstimos (ativos ou já devolvidos) apontam para o leitor."""
    with closing(conectar()) as conexao:
        return conexao.execute(
            "SELECT COUNT(*) FROM emprestimos WHERE leitor_id = ?", (leitor_id,)
        ).fetchone()[0]


def excluir_leitor(leitor_id: int) -> bool:
    """Exclui o leitor, a menos que ele apareça em algum empréstimo (trava dentro do DELETE)."""
    with closing(conectar()) as conexao, conexao:
        cursor = conexao.execute(
            "DELETE FROM leitores WHERE id = ? "
            "AND NOT EXISTS (SELECT 1 FROM emprestimos WHERE leitor_id = ?)",
            (leitor_id, leitor_id),
        )
        return cursor.rowcount == 1
