import os
import re
from datetime import date

from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue

from banco import (
    atualizar_leitor,
    atualizar_livro,
    buscar_leitor,
    buscar_livro,
    contar_emprestimos_do_leitor,
    contar_emprestimos_do_livro,
    criar_leitor,
    criar_livro,
    excluir_leitor,
    excluir_livro,
    MAX_EMPRESTIMOS_ATIVOS,
    PRAZO_DIAS,
    STATUS_POR_FILTRO,
    ResultadoDevolucao,
    ResultadoEmprestimo,
    buscar_emprestimo,
    calcular_data_prevista,
    listar_emprestimos,
    listar_emprestimos_recentes,
    listar_leitores,
    listar_livros,
    listar_livros_disponiveis,
    registrar_devolucao,
    registrar_emprestimo,
    resumo_painel,
)

app = Flask(__name__)

# O flash() guarda mensagens na sessão, e a sessão precisa de uma chave para ser assinada.
# Em desenvolvimento serve a chave abaixo; fora da sua máquina, defina SECRET_KEY.
app.secret_key = os.environ.get("SECRET_KEY", "chave-de-desenvolvimento-nao-usar-em-producao")

CAMPOS_LIVRO = ("titulo", "autor", "ano", "exemplares")
TEXTO_MAXIMO = 200
EXEMPLARES_MAXIMO = 9999
DIGITOS_MAXIMOS = 9  # evita números gigantes que o SQLite não guarda

CAMPOS_LEITOR = ("nome", "email", "telefone")
EMAIL_VALIDO = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
TELEFONE_VALIDO = re.compile(r"[0-9 ()+\-]{8,20}")
TELEFONE_DIGITOS_MINIMOS = 8
MENSAGEM_EMAIL_REPETIDO = "Já existe um leitor cadastrado com este e-mail."

# Quando o banco recusa o empréstimo: (campo que recebe a mensagem, mensagem, status HTTP).
RECUSAS_EMPRESTIMO = {
    ResultadoEmprestimo.LIVRO_INEXISTENTE: ("livro_id", "Livro não encontrado.", 422),
    ResultadoEmprestimo.LEITOR_INEXISTENTE: ("leitor_id", "Leitor não encontrado.", 422),
    ResultadoEmprestimo.SEM_EXEMPLAR: (
        "livro_id",
        "Este livro não tem exemplar disponível no momento.",
        409,
    ),
    ResultadoEmprestimo.LIMITE_ATINGIDO: (
        "leitor_id",
        f"Este leitor já tem {MAX_EMPRESTIMOS_ATIVOS} empréstimos ativos. "
        "É preciso devolver um livro antes de emprestar outro.",
        409,
    ),
}


def _para_inteiro(texto: str) -> int | None:
    """Converte "12" em 12. Devolve None para qualquer coisa que não seja só dígitos."""
    texto = texto.strip()
    if texto.isascii() and texto.isdigit() and len(texto) <= DIGITOS_MAXIMOS:
        return int(texto)
    return None


def _plural(quantidade: int, singular: str, plural: str) -> str:
    return singular if quantidade == 1 else plural


def _validar_livro(
    valores: dict[str, str], emprestados: int = 0
) -> tuple[dict[str, str | int | None], dict[str, str]]:
    """Valida o formulário no servidor. Devolve (dados limpos, erros por campo)."""
    erros: dict[str, str] = {}
    dados: dict[str, str | int | None] = {}

    for campo, rotulo in (("titulo", "título"), ("autor", "autor")):
        texto = valores[campo].strip()
        if not texto:
            erros[campo] = f"Informe o {rotulo}."
        elif len(texto) > TEXTO_MAXIMO:
            erros[campo] = f"O {rotulo} pode ter no máximo {TEXTO_MAXIMO} caracteres."
        dados[campo] = texto

    texto_ano = valores["ano"].strip()
    ano = _para_inteiro(texto_ano) if texto_ano else None
    ano_atual = date.today().year
    if texto_ano and (ano is None or not 1 <= ano <= ano_atual):
        erros["ano"] = f"Informe um ano entre 1 e {ano_atual}, ou deixe em branco."
    dados["ano"] = ano

    exemplares = _para_inteiro(valores["exemplares"])
    if exemplares is None or not 1 <= exemplares <= EXEMPLARES_MAXIMO:
        erros["exemplares"] = f"Informe um número inteiro de 1 a {EXEMPLARES_MAXIMO}."
    elif exemplares < emprestados:
        erros["exemplares"] = (
            f"Há {emprestados} {_plural(emprestados, 'exemplar emprestado', 'exemplares emprestados')} "
            f"agora; o total não pode ser menor que {emprestados}."
        )
    dados["exemplares"] = exemplares

    return dados, erros


def _ler_formulario() -> dict[str, str]:
    return {campo: request.form.get(campo, "") for campo in CAMPOS_LIVRO}


@app.template_filter("data_br")
def data_br(valor: str | None) -> str:
    """Único lugar que formata data para a tela: AAAA-MM-DD (banco) -> dd/mm/aaaa."""
    if not valor:
        return "—"
    try:
        return date.fromisoformat(valor).strftime("%d/%m/%Y")
    except ValueError:
        return valor


def _ler_formulario_leitor() -> dict[str, str]:
    return {campo: request.form.get(campo, "") for campo in CAMPOS_LEITOR}


def _telefone_valido(telefone: str) -> bool:
    quantidade_digitos = sum(caractere.isdigit() for caractere in telefone)
    return bool(TELEFONE_VALIDO.fullmatch(telefone)) and quantidade_digitos >= TELEFONE_DIGITOS_MINIMOS


def _validar_leitor(valores: dict[str, str]) -> tuple[dict[str, str | None], dict[str, str]]:
    """Valida o formulário de leitor no servidor. Devolve (dados limpos, erros por campo)."""
    erros: dict[str, str] = {}

    nome = valores["nome"].strip()
    if not nome:
        erros["nome"] = "Informe o nome."
    elif len(nome) > TEXTO_MAXIMO:
        erros["nome"] = f"O nome pode ter no máximo {TEXTO_MAXIMO} caracteres."

    email = valores["email"].strip().lower()  # minúsculas: o UNIQUE do SQLite diferencia A de a
    if not email:
        erros["email"] = "Informe o e-mail."
    elif len(email) > TEXTO_MAXIMO or not EMAIL_VALIDO.fullmatch(email):
        erros["email"] = "Informe um e-mail válido, como nome@exemplo.com."

    telefone = valores["telefone"].strip()
    if telefone and not _telefone_valido(telefone):
        erros["telefone"] = "Informe um telefone com DDD, como (83) 99999-0000, ou deixe em branco."

    return {"nome": nome, "email": email, "telefone": telefone or None}, erros


def _dias_de_atraso(data_prevista: str, hoje: date) -> int:
    return (hoje - date.fromisoformat(data_prevista)).days


@app.route("/")
def painel() -> str:
    hoje = date.today()
    hoje_iso = hoje.isoformat()
    atrasados = [
        {
            "leitor": emprestimo["leitor"],
            "livro": emprestimo["livro"],
            "dias": _dias_de_atraso(emprestimo["data_prevista"], hoje),
        }
        for emprestimo in listar_emprestimos("atrasados", hoje_iso)  # mais atrasados primeiro
    ]
    return render_template(
        "painel.html",
        resumo=resumo_painel(hoje_iso),
        atrasados=atrasados,
        recentes=listar_emprestimos_recentes(hoje_iso),
    )


@app.route("/livros")
def livros() -> str:
    busca = request.args.get("q", "").strip()
    return render_template("livros.html", livros=listar_livros(busca), busca=busca)


@app.route("/livros/novo", methods=["GET", "POST"])
def livro_novo() -> ResponseReturnValue:
    if request.method == "GET":
        valores = {campo: "" for campo in CAMPOS_LIVRO}
        return render_template("livro_form.html", modo="novo", valores=valores, erros={})

    valores = _ler_formulario()
    dados, erros = _validar_livro(valores)
    if erros:
        return render_template("livro_form.html", modo="novo", valores=valores, erros=erros), 422

    criar_livro(dados["titulo"], dados["autor"], dados["ano"], dados["exemplares"])
    flash(f"Livro “{dados['titulo']}” cadastrado.", "sucesso")
    return redirect(url_for("livros"))


@app.route("/livros/<int:livro_id>/editar", methods=["GET", "POST"])
def livro_editar(livro_id: int) -> ResponseReturnValue:
    livro = buscar_livro(livro_id)
    if livro is None:
        abort(404)
    emprestados = livro["exemplares"] - livro["disponiveis"]

    if request.method == "GET":
        valores = {
            "titulo": livro["titulo"],
            "autor": livro["autor"],
            "ano": "" if livro["ano"] is None else str(livro["ano"]),
            "exemplares": str(livro["exemplares"]),
        }
        return render_template(
            "livro_form.html", modo="editar", valores=valores, erros={}, emprestados=emprestados
        )

    valores = _ler_formulario()
    dados, erros = _validar_livro(valores, emprestados)
    if not erros and not atualizar_livro(
        livro_id, dados["titulo"], dados["autor"], dados["ano"], dados["exemplares"]
    ):
        # A checagem de cima passou, mas o banco barrou: os empréstimos mudaram nesse meio-tempo.
        erros["exemplares"] = "Os empréstimos deste livro mudaram. Recarregue a página e tente de novo."
    if erros:
        return (
            render_template(
                "livro_form.html", modo="editar", valores=valores, erros=erros, emprestados=emprestados
            ),
            422,
        )

    flash(f"Livro “{dados['titulo']}” atualizado.", "sucesso")
    return redirect(url_for("livros"))


@app.route("/livros/<int:livro_id>/excluir", methods=["GET", "POST"])
def livro_excluir(livro_id: int) -> ResponseReturnValue:
    """GET só mostra a confirmação. Quem apaga é o POST, e a trava vale nos dois."""
    livro = buscar_livro(livro_id)
    if livro is None:
        abort(404)

    if request.method == "POST" and excluir_livro(livro_id):
        flash(f"Livro “{livro['titulo']}” excluído.", "erro")
        return redirect(url_for("livros"))

    total_emprestimos = contar_emprestimos_do_livro(livro_id)
    if request.method == "POST" and total_emprestimos == 0:
        abort(404)  # o DELETE não apagou e não há empréstimo: o livro já tinha sumido

    # Com empréstimos, o POST barrado mostra a mesma página de trava, com status 409.
    status = 409 if request.method == "POST" else 200
    return (
        render_template("livro_excluir.html", livro=livro, total_emprestimos=total_emprestimos),
        status,
    )


@app.route("/emprestimos")
def emprestimos() -> str:
    filtro = request.args.get("status", "todos")
    if filtro not in STATUS_POR_FILTRO:
        filtro = "todos"
    lista = listar_emprestimos(filtro, date.today().isoformat())
    return render_template("emprestimos.html", emprestimos=lista, filtro=filtro)


@app.route("/emprestimos/novo", methods=["GET", "POST"])
def emprestimo_novo() -> ResponseReturnValue:
    """O formulário só envia livro e leitor. Datas e disponibilidade são do servidor."""
    hoje = date.today()
    valores = {"livro_id": "", "leitor_id": ""}
    erros: dict[str, str] = {}
    status = 200

    if request.method == "POST":
        valores = {campo: request.form.get(campo, "") for campo in valores}
        livro_id = _para_inteiro(valores["livro_id"])
        leitor_id = _para_inteiro(valores["leitor_id"])
        if livro_id is None:
            erros["livro_id"] = "Escolha um livro."
        if leitor_id is None:
            erros["leitor_id"] = "Escolha um leitor."
        status = 422

        if not erros:
            resultado = registrar_emprestimo(livro_id, leitor_id, hoje)
            if resultado is ResultadoEmprestimo.OK:
                livro = buscar_livro(livro_id)
                leitor = buscar_leitor(leitor_id)
                flash(
                    f"Empréstimo registrado: “{livro['titulo']}” para {leitor['nome']}. "
                    f"Devolução até {data_br(calcular_data_prevista(hoje).isoformat())}.",
                    "sucesso",
                )
                return redirect(url_for("emprestimos"))
            campo, mensagem, status = RECUSAS_EMPRESTIMO[resultado]
            erros[campo] = mensagem

    return (
        render_template(
            "emprestimo_form.html",
            livros=listar_livros_disponiveis(),
            leitores=listar_leitores(),
            valores=valores,
            erros=erros,
            data_prevista=calcular_data_prevista(hoje).isoformat(),
            prazo_dias=PRAZO_DIAS,
        ),
        status,
    )


@app.route("/emprestimos/<int:emprestimo_id>/devolver", methods=["POST"])
def emprestimo_devolver(emprestimo_id: int) -> ResponseReturnValue:
    """Só POST: abrir este endereço pelo navegador (GET) devolve 405 e não devolve nada."""
    emprestimo = buscar_emprestimo(emprestimo_id)
    if emprestimo is None:
        abort(404)

    resultado = registrar_devolucao(emprestimo_id, date.today())
    if resultado is ResultadoDevolucao.INEXISTENTE:
        abort(404)
    if resultado is ResultadoDevolucao.JA_DEVOLVIDO:
        quando = emprestimo["data_devolucao"]
        detalhe = f" em {data_br(quando)}" if quando else ""
        flash(
            f"O empréstimo de “{emprestimo['livro']}” já foi devolvido{detalhe}. Nada foi alterado.",
            "erro",
        )
    else:
        flash(
            f"Devolução registrada: “{emprestimo['livro']}”, de {emprestimo['leitor']}. "
            "O exemplar voltou ao acervo.",
            "sucesso",
        )

    # Volta para o mesmo filtro em que a pessoa estava (só aceita filtros conhecidos).
    filtro = request.form.get("status", "todos")
    if filtro in STATUS_POR_FILTRO and filtro != "todos":
        return redirect(url_for("emprestimos", status=filtro))
    return redirect(url_for("emprestimos"))


@app.route("/leitores")
def leitores() -> str:
    busca = request.args.get("q", "").strip()
    return render_template("leitores.html", leitores=listar_leitores(busca), busca=busca)


@app.route("/leitores/novo", methods=["GET", "POST"])
def leitor_novo() -> ResponseReturnValue:
    if request.method == "GET":
        valores = {campo: "" for campo in CAMPOS_LEITOR}
        return render_template("leitor_form.html", modo="novo", valores=valores, erros={})

    valores = _ler_formulario_leitor()
    dados, erros = _validar_leitor(valores)
    if not erros and not criar_leitor(dados["nome"], dados["email"], dados["telefone"]):
        erros["email"] = MENSAGEM_EMAIL_REPETIDO
    if erros:
        return render_template("leitor_form.html", modo="novo", valores=valores, erros=erros), 422

    flash(f"Leitor “{dados['nome']}” cadastrado.", "sucesso")
    return redirect(url_for("leitores"))


@app.route("/leitores/<int:leitor_id>/editar", methods=["GET", "POST"])
def leitor_editar(leitor_id: int) -> ResponseReturnValue:
    leitor = buscar_leitor(leitor_id)
    if leitor is None:
        abort(404)

    if request.method == "GET":
        valores = {
            "nome": leitor["nome"],
            "email": leitor["email"],
            "telefone": leitor["telefone"] or "",
        }
        return render_template("leitor_form.html", modo="editar", valores=valores, erros={})

    valores = _ler_formulario_leitor()
    dados, erros = _validar_leitor(valores)
    if not erros and not atualizar_leitor(leitor_id, dados["nome"], dados["email"], dados["telefone"]):
        if buscar_leitor(leitor_id) is None:
            abort(404)  # o leitor foi excluído enquanto a tela estava aberta
        erros["email"] = MENSAGEM_EMAIL_REPETIDO
    if erros:
        return render_template("leitor_form.html", modo="editar", valores=valores, erros=erros), 422

    flash(f"Leitor “{dados['nome']}” atualizado.", "sucesso")
    return redirect(url_for("leitores"))


@app.route("/leitores/<int:leitor_id>/excluir", methods=["GET", "POST"])
def leitor_excluir(leitor_id: int) -> ResponseReturnValue:
    """GET só mostra a confirmação. Quem apaga é o POST, e a trava vale nos dois."""
    leitor = buscar_leitor(leitor_id)
    if leitor is None:
        abort(404)

    if request.method == "POST" and excluir_leitor(leitor_id):
        flash(f"Leitor “{leitor['nome']}” excluído.", "erro")
        return redirect(url_for("leitores"))

    total_emprestimos = contar_emprestimos_do_leitor(leitor_id)
    if request.method == "POST" and total_emprestimos == 0:
        abort(404)  # o DELETE não apagou e não há empréstimo: o leitor já tinha sumido

    status = 409 if request.method == "POST" else 200
    return (
        render_template("leitor_excluir.html", leitor=leitor, total_emprestimos=total_emprestimos),
        status,
    )


if __name__ == "__main__":
    # Porta 5001: no macOS a 5000 costuma estar ocupada pelo AirPlay Receiver.
    app.run(debug=True, port=5001)
