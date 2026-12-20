import unittest
from decimal import Decimal

from app.scrapers.base.produto_utils import ProdutoColetado
from app.scrapers.validacao import validar_produtos


def prod(nome="Mouse Gamer X", preco="99.90", **kw):
    return ProdutoColetado(nome_produto=nome, marca="X", preco=Decimal(preco), **kw)


class ValidacaoTests(unittest.TestCase):
    def motivos(self, *produtos, dominio="kabum.com.br"):
        return validar_produtos(list(produtos), dominio_loja=dominio).motivos

    def test_produto_valido_passa(self):
        r = validar_produtos([prod(url="https://www.kabum.com.br/produto/1/x", preco_original=Decimal("120"))],
                             dominio_loja="www.kabum.com.br")
        self.assertEqual(len(r.validos), 1)
        self.assertEqual(r.motivos, {})

    def test_preco_invalido(self):
        self.assertEqual(self.motivos(prod(preco="0")), {"preco_nao_positivo": 1})
        self.assertEqual(self.motivos(prod(preco="-5")), {"preco_nao_positivo": 1})
        self.assertEqual(self.motivos(prod(preco="100000")), {"preco_muito_alto": 1})
        self.assertEqual(self.motivos(prod(preco="10.999")), {"preco_casas_decimais": 1})
        self.assertEqual(self.motivos(prod(preco="NaN")), {"preco_invalido": 1})
        self.assertEqual(self.motivos(prod(preco="Infinity")), {"preco_invalido": 1})

    def test_nome(self):
        self.assertEqual(self.motivos(prod(nome="   ")), {"nome_vazio": 1})
        self.assertEqual(self.motivos(prod(nome="A" * 256)), {"nome_longo": 1})
        self.assertEqual(len(validar_produtos([prod(nome="A" * 255)]).validos), 1)

    def test_url_deve_ser_absoluta_e_do_dominio(self):
        self.assertEqual(self.motivos(prod(url="/produto/1")), {"url_invalida": 1})
        self.assertEqual(self.motivos(prod(url="https://outraloja.com/p/1")), {"url_invalida": 1})
        self.assertEqual(self.motivos(prod(url="https://evil-kabum.com.br/p")), {"url_invalida": 1})
        self.assertEqual(self.motivos(prod(url=None)), {})

    def test_preco_original_nao_pode_ser_menor(self):
        self.assertEqual(self.motivos(prod(preco_original=Decimal("50.00"))), {"preco_original_menor": 1})

    def test_duplicados_mantem_menor_preco(self):
        r = validar_produtos([prod(preco="120.00"), prod(nome="mouse gamer x", preco="99.90"), prod(preco="130.00")])
        self.assertEqual([p.preco for p in r.validos], [Decimal("99.90")])
        self.assertEqual(r.motivos, {"duplicado": 2})


if __name__ == "__main__":
    unittest.main()
