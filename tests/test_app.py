"""Testes automatizados do EstoqueFácil (pytest).

Cada teste recebe um banco SQLite novo, criado em uma pasta temporária,
para que um teste não interfira no resultado do outro.

Executar:  python -m pytest -v
"""
import sys
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from db import get_db, init_db  # noqa: E402
from services import (EstoqueError, calcular_ponto_pedido, calcular_sugestao,  # noqa: E402
                      registrar_movimentacao, relatorio_reposicao)

TOKEN = "token-de-teste"


# ----------------------------------------------------------------------
# Preparação (fixtures)
# ----------------------------------------------------------------------
@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "teste.db")})
    with app.app_context():
        init_db()
        db = get_db()
        db.executemany(
            "INSERT INTO usuarios (nome, email, senha_hash, perfil) VALUES (?,?,?,?)",
            [("Admin", "admin@teste.com", generate_password_hash("admin123"), "admin"),
             ("Operador", "op@teste.com", generate_password_hash("op12345"), "operador")],
        )
        db.execute("INSERT INTO categorias (nome) VALUES ('Mercearia')")
        db.execute(
            """INSERT INTO produtos (sku, nome, categoria_id, unidade, preco_custo,
                   preco_venda, estoque_minimo, quantidade)
               VALUES ('CAF-01', 'Café 500 g', 1, 'pct', 14.20, 21.90, 10, 0)"""
        )
        db.commit()
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def entrar(client, email="admin@teste.com", senha="admin123"):
    """Faz login guardando um token CSRF conhecido na sessão."""
    with client.session_transaction() as sessao:
        sessao["csrf_token"] = TOKEN
    return client.post("/login", data={"email": email, "senha": senha, "csrf_token": TOKEN})


def postar(client, url, **dados):
    """Envia um formulário com o token CSRF válido."""
    return client.post(url, data={**dados, "csrf_token": TOKEN}, follow_redirects=True)


def saldo(app, produto_id=1):
    with app.app_context():
        return get_db().execute(
            "SELECT quantidade FROM produtos WHERE id = ?", (produto_id,)
        ).fetchone()[0]


# ----------------------------------------------------------------------
# Regras de negócio (services.py)
# ----------------------------------------------------------------------
def test_entrada_aumenta_saldo(app):
    with app.app_context():
        novo = registrar_movimentacao(1, "entrada", 50, "NF 123", 1)
    assert novo == 50
    assert saldo(app) == 50


def test_saida_maior_que_saldo_e_recusada_sem_gravar(app):
    with app.app_context():
        registrar_movimentacao(1, "entrada", 4, "Compra", 1)
        with pytest.raises(EstoqueError, match="Saldo insuficiente"):
            registrar_movimentacao(1, "saida", 999, "Venda", 1)
        movs = get_db().execute("SELECT COUNT(*) FROM movimentacoes").fetchone()[0]
    assert saldo(app) == 4   # o saldo não mudou
    assert movs == 1         # só a entrada foi gravada


def test_quantidade_zero_ou_negativa_e_recusada(app):
    with app.app_context():
        for quantidade in (0, -5):
            with pytest.raises(EstoqueError):
                registrar_movimentacao(1, "entrada", quantidade, "", 1)


def test_calculo_ponto_de_pedido_e_sugestao():
    # Exemplo do artigo (café): consumo 3,40/dia, mínimo 10, saldo 4
    assert calcular_ponto_pedido(10, 3.40) == 34          # 3,40 x 7 + 10 = 33,8 -> 34
    assert calcular_sugestao(4, 10, 3.40) == 108           # 3,40 x 30 + 10 - 4 = 108
    # Acima do ponto de pedido não há sugestão de compra
    assert calcular_sugestao(50, 10, 3.40) == 0


def test_relatorio_lista_produto_critico(app):
    with app.app_context():
        registrar_movimentacao(1, "entrada", 100, "Compra", 1)
        registrar_movimentacao(1, "saida", 96, "Vendas do mês", 1)   # 96 / 30 = 3,2 por dia
        itens = relatorio_reposicao(somente_criticos=True)
    assert len(itens) == 1
    cafe = itens[0]
    assert cafe.quantidade == 4 and cafe.critico
    assert cafe.consumo_diario == 3.2
    assert cafe.ponto_pedido == 33                         # 3,2 x 7 + 10 = 32,4 -> 33
    assert cafe.sugerido == 102                            # 3,2 x 30 + 10 - 4 = 102


# ----------------------------------------------------------------------
# Segurança: login, CSRF e perfis
# ----------------------------------------------------------------------
def test_acesso_sem_login_redireciona(client):
    resposta = client.get("/produtos")
    assert resposta.status_code == 302
    assert "/login" in resposta.headers["Location"]


def test_login_com_senha_errada(client):
    resposta = entrar(client, senha="errada")
    assert resposta.status_code == 200
    assert "E-mail ou senha incorretos".encode() in resposta.data
    assert client.get("/").status_code == 302   # continua sem acesso


def test_formulario_sem_token_csrf_e_recusado(client):
    entrar(client)
    resposta = client.post("/categorias", data={"nome": "Bebidas"})   # sem csrf_token
    assert resposta.status_code == 400


def test_operador_nao_exclui_nem_gerencia_usuarios(client):
    entrar(client, "op@teste.com", "op12345")
    assert client.post("/produtos/1/excluir", data={"csrf_token": TOKEN}).status_code == 403
    assert client.get("/usuarios").status_code == 403


# ----------------------------------------------------------------------
# Fluxos pelas páginas (controladores + visões)
# ----------------------------------------------------------------------
def test_fluxo_completo_cadastro_venda_api_csv(client, app):
    entrar(client)
    r = postar(client, "/produtos/novo", sku="arr-05", nome="Arroz 5 kg", categoria_id="1",
               unidade="pct", preco_custo="19,50", preco_venda="27,90",
               estoque_minimo="15", quantidade_inicial="40")
    assert "Arroz 5 kg".encode() in r.data
    r = postar(client, "/movimentacoes/nova", produto_id="2", tipo="saida",
               quantidade="12", motivo="Venda balcão")
    assert "Novo saldo: 28".encode() in r.data
    assert saldo(app, 2) == 28

    api = client.get("/api/produtos").get_json()
    arroz = next(p for p in api if p["sku"] == "ARR-05")
    assert arroz["quantidade"] == 28

    csv = client.get("/relatorios/reposicao?formato=csv&todos=1")
    assert csv.mimetype == "text/csv"
    assert "ARR-05;Arroz 5 kg;;28;15" in csv.get_data(as_text=True)


def test_sku_duplicado_e_recusado(client):
    entrar(client)
    r = postar(client, "/produtos/novo", sku="CAF-01", nome="Outro café")
    assert "Já existe um produto com esse código".encode() in r.data


def test_exclusao_logica_mantem_historico(client, app):
    entrar(client)
    postar(client, "/movimentacoes/nova", produto_id="1", tipo="entrada", quantidade="5")
    postar(client, "/produtos/1/excluir")
    assert "Café 500 g".encode() not in client.get("/produtos").data
    with app.app_context():
        ativo = get_db().execute("SELECT ativo FROM produtos WHERE id = 1").fetchone()[0]
        movs = get_db().execute("SELECT COUNT(*) FROM movimentacoes").fetchone()[0]
    assert ativo == 0 and movs == 1
    assert client.get("/produtos/1").status_code == 200   # histórico continua acessível


def test_todas_as_paginas_abrem(client):
    entrar(client)
    paginas = ["/", "/produtos", "/produtos/novo", "/produtos/1", "/produtos/1/editar",
               "/movimentacoes", "/movimentacoes/nova", "/relatorios/reposicao",
               "/relatorios/reposicao?todos=1", "/categorias", "/fornecedores",
               "/usuarios", "/api/produtos", "/api/alertas"]
    for url in paginas:
        assert client.get(url).status_code == 200, url
