"""Testes do conversor. Rodar da raiz do repositório:

    python -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import converter as c  # noqa: E402

KML_OK = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>doc</name>
<Folder><name>18_10_2026</name>
  <Folder><name>Serra</name>
    <Folder><name>835</name>
      <Placemark><name>835I</name><LineString><coordinates>
        -40.1234567891,-20.1234567891,12.5 -40.1234567891,-20.1234567891,0 -40.2,-20.2,0
      </coordinates></LineString></Placemark>
      <Placemark><name>835V_A</name><LineString><coordinates>-40.1,-20.1,0 -40.2,-20.2,0</coordinates></LineString></Placemark>
    </Folder>
  </Folder>
  <Folder><name>Noturno</name>
    <Folder><name>Cariacica</name>
      <Folder><name>735_TST</name>
        <Placemark><name>735I_P</name><LineString><coordinates>-40.1,-20.1,0 -40.2,-20.2,0</coordinates></LineString></Placemark>
      </Folder>
    </Folder>
  </Folder>
  <Folder><name>Volta Direto</name>
    <Placemark><name>649I_B (Pleno Voo)</name><LineString><coordinates>-40.1,-20.1,0 -40.2,-20.2,0</coordinates></LineString></Placemark>
  </Folder>
</Folder></Document></kml>"""


def kml_em_arquivo(texto):
    d = tempfile.mkdtemp()
    p = Path(d) / "a.kml"
    p.write_text(texto, encoding="utf-8")
    return p


class TestConversao(unittest.TestCase):
    def setUp(self):
        self.fc, self.versao, _ = c.converter(kml_em_arquivo(KML_OK))
        self.por_nome = {f["properties"]["nome"]: f for f in self.fc["features"]}

    def test_raiz_e_descartada_do_caminho(self):
        self.assertEqual(self.versao, "18_10_2026")
        for f in self.fc["features"]:
            self.assertNotIn("18_10_2026", f["properties"]["caminho"])

    def test_caso_comum(self):
        p = self.por_nome["835I"]["properties"]
        self.assertEqual((p["caminho"], p["grupo"], p["subgrupo"], p["pasta_linha"], p["linha"]),
                         ("Serra/835", "Serra", None, "835", "835"))
        self.assertEqual((p["codigo"], p["sentido"], p["variante"]), ("835", "I", None))

    def test_subgrupo_em_noturno(self):
        p = self.por_nome["735I_P"]["properties"]
        self.assertEqual((p["grupo"], p["subgrupo"], p["pasta_linha"], p["linha"], p["variante"]),
                         ("Noturno", "Cariacica", "735_TST", "735_TST", "P"))

    def test_sem_pasta_linha_usa_codigo(self):
        p = self.por_nome["649I_B (Pleno Voo)"]["properties"]
        self.assertEqual((p["pasta_linha"], p["linha"], p["obs"], p["caminho"]),
                         (None, "649", "Pleno Voo", "Volta Direto"))

    def test_geometria_2d_6_casas_sem_repeticao(self):
        coords = self.por_nome["835I"]["geometry"]["coordinates"]
        self.assertEqual(coords, [[-40.123457, -20.123457], [-40.2, -20.2]])

    def test_chaves_unicas_e_validacao(self):
        self.assertEqual(len({f["properties"]["chave"] for f in self.fc["features"]}), 4)
        c.validar(self.fc)

    def test_nome_repetido_gera_chave_distinta(self):
        dup = KML_OK.replace("<name>835V_A</name>", "<name>835I</name>")
        fc, _, avisos = converter_capturando_avisos(dup)
        self.assertTrue(any("nome repetido" in a for a in avisos))
        chaves = [f["properties"]["chave"] for f in fc["features"]]
        self.assertEqual(len(set(chaves)), len(chaves))

    def test_nome_fora_do_padrao_nao_quebra(self):
        fora = KML_OK.replace("<name>835V_A</name>", "<name>Teste 12</name>")
        fc, _, st = c.converter(kml_em_arquivo(fora))
        self.assertEqual(st["fora_do_padrao"], 1)
        p = next(f for f in fc["features"] if f["properties"]["nome"] == "Teste 12")["properties"]
        self.assertEqual(p["linha"], "835")  # herda a pasta-linha


def kml_com_coords(coords):
    """KML mínimo com um único itinerário; `coords` é o texto de <coordinates>."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Folder><name>r</name>
<Folder><name>Serra</name><Placemark><name>835I</name><LineString><coordinates>{coords}</coordinates></LineString></Placemark>
<Placemark><name>835V</name><LineString><coordinates>-40.1,-20.1,0 -40.2,-20.2,0</coordinates></LineString></Placemark>
</Folder></Folder></Document></kml>"""


def converter_capturando_avisos(texto):
    """Converte sem deixar os `::warning::` chegarem ao log (viram anotações no Actions).

    Devolve (fc, stats, avisos), em que avisos é a lista de linhas emitidas.
    """
    buffer = io.StringIO()
    with contextlib.redirect_stderr(buffer):
        fc, _, st = c.converter(kml_em_arquivo(texto))
    return fc, st, buffer.getvalue().splitlines()


def extensao_de(coords):
    fc, st, avisos = converter_capturando_avisos(kml_com_coords(coords))
    f = next(f for f in fc["features"] if f["properties"]["nome"] == "835I")
    return f["properties"]["extensao_km"], st, fc, avisos


class TestGeodesica(unittest.TestCase):
    """Valores de referência analíticos no WGS 84."""

    def test_grau_de_latitude_no_equador(self):
        self.assertAlmostEqual(c.distancia_geodesica_m(0, 0, 0, 1), 110574.389, delta=0.01)

    def test_grau_de_longitude_no_equador(self):
        self.assertAlmostEqual(c.distancia_geodesica_m(0, 0, 1, 0), 111319.491, delta=0.01)

    def test_pontos_iguais_e_simetria(self):
        self.assertEqual(c.distancia_geodesica_m(-40.1, -20.1, -40.1, -20.1), 0.0)
        a = c.distancia_geodesica_m(-40.1, -20.1, -40.2, -20.3)
        b = c.distancia_geodesica_m(-40.2, -20.3, -40.1, -20.1)
        self.assertAlmostEqual(a, b, places=6)

    def test_quase_antipodas_nao_converge(self):
        with self.assertRaises(c.ErroMedicao):
            c.distancia_geodesica_m(0, 0, 179.7, 0.3)


class TestExtensao(unittest.TestCase):
    def test_altitude_entra_por_trecho_em_hipotenusa(self):
        h = c.distancia_geodesica_m(0, 0, 1, 0)
        sem_z = c.extensao_m([(0, 0, 0.0), (1, 0, 0.0)])
        com_z = c.extensao_m([(0, 0, 0.0), (1, 0, 1000.0)])
        self.assertAlmostEqual(sem_z, h, places=6)
        self.assertAlmostEqual(com_z, (h ** 2 + 1000.0 ** 2) ** 0.5, places=6)

    def test_subida_e_descida_somam_nao_se_cancelam(self):
        # +50 m e depois -50 m sobre o mesmo ponto: 100 m, não 0
        v = [(-40.0, -20.0, 0.0), (-40.0, -20.0, 50.0), (-40.0, -20.0, 0.0)]
        self.assertAlmostEqual(c.extensao_m(v), 100.0, places=9)

    def test_altitude_negativa(self):
        v = [(-40.0, -20.0, -5.0), (-40.0, -20.0, 5.0)]
        self.assertAlmostEqual(c.extensao_m(v), 10.0, places=9)

    def test_vertice_repetido_com_altitude_diferente_conta(self):
        # mede-se sobre os vértices originais, antes da remoção de repetidos (DEC-009)
        ext, _, fc, _ = extensao_de("-40.1,-20.1,12.5 -40.1,-20.1,0 -40.1,-20.2,0")
        h = c.distancia_geodesica_m(-40.1, -20.1, -40.1, -20.2)
        self.assertEqual(ext, c.arredondar_significativos((h + 12.5) / 1000))
        coords = next(f for f in fc["features"] if f["properties"]["nome"] == "835I")["geometry"]["coordinates"]
        self.assertEqual(len(coords), 2)

    def test_altitude_ausente_vale_zero(self):
        com_zero, _, _, _ = extensao_de("-40.1,-20.1,0 -40.2,-20.3,0")
        sem_z, _, _, _ = extensao_de("-40.1,-20.1 -40.2,-20.3")
        self.assertEqual(com_zero, sem_z)

    def test_arredondamento_tres_algarismos_significativos(self):
        casos = [(25.032, 25.0), (3.1667, 3.17), (0.123456, 0.123), (123.4, 123.0), (0, 0.0)]
        for entrada, esperado in casos:
            self.assertEqual(c.arredondar_significativos(entrada), esperado)

    def test_extensao_gravada_em_todas_as_features(self):
        fc, _, _ = c.converter(kml_em_arquivo(KML_OK))
        for f in fc["features"]:
            self.assertIsInstance(f["properties"]["extensao_km"], float)
        c.validar(fc)


class TestFalhaDeMedicao(unittest.TestCase):
    def test_altitude_ilegivel_publica_feature_com_extensao_nula(self):
        ext, st, fc, avisos = extensao_de("-40.1,-20.1,abc -40.2,-20.3,0")
        self.assertIsNone(ext)
        self.assertEqual(st["sem_extensao"], 1)
        self.assertEqual(len(fc["features"]), 2)  # a geometria continua publicada
        self.assertEqual(len(avisos), 1)
        self.assertIn("altitude inválida", avisos[0])
        self.assertIn("Serra/835I", avisos[0])
        c.validar(fc)  # a outra feature tem extensão

    def test_altitude_nao_finita_e_tratada_como_ilegivel(self):
        ext, _, _, avisos = extensao_de("-40.1,-20.1,nan -40.2,-20.3,0")
        self.assertIsNone(ext)
        self.assertIn("altitude inválida", avisos[0])

    def test_nao_convergencia_publica_extensao_nula(self):
        ext, st, _, avisos = extensao_de("0,0,0 179.7,0.3,0")
        self.assertIsNone(ext)
        self.assertEqual(st["sem_extensao"], 1)
        self.assertIn("Vincenty não convergiu", avisos[0])

    def test_falha_sistematica_derruba_a_publicacao(self):
        so_ruins = KML_OK.replace(",0 ", ",xx ").replace(",0<", ",xx<").replace(",12.5 ", ",xx ")
        fc, st, avisos = converter_capturando_avisos(so_ruins)
        self.assertEqual(st["sem_extensao"], len(fc["features"]))
        self.assertEqual(len(avisos), len(fc["features"]))
        with self.assertRaises(c.ErroConversao):
            c.validar(fc)

    def test_validar_recusa_extensao_invalida(self):
        for ruim in (-1.0, float("nan"), float("inf"), "3,2", True):
            fc, _, _ = c.converter(kml_em_arquivo(KML_OK))
            fc["features"][0]["properties"]["extensao_km"] = ruim
            with self.assertRaises(c.ErroConversao, msg=repr(ruim)):
                c.validar(fc)

    def test_validar_exige_a_chave_extensao_km(self):
        fc, _, _ = c.converter(kml_em_arquivo(KML_OK))
        del fc["features"][0]["properties"]["extensao_km"]
        with self.assertRaises(c.ErroConversao):
            c.validar(fc)


DADOS = Path(__file__).resolve().parent / "dados"


@unittest.skipUnless((DADOS / "amostra.kml").exists() and (DADOS / "extensao_earth_pro.json").exists(),
                     "amostra do Earth Pro não está em tests/dados/")
class TestAmostraEarthPro(unittest.TestCase):
    """Compara com o Comprimento lido no Google Earth Pro 7.3.7 (29 itinerários)."""

    def test_extensao_igual_ao_earth_pro(self):
        esperado = json.loads((DADOS / "extensao_earth_pro.json").read_text(encoding="utf-8"))
        fc, _, _ = c.converter(DADOS / "amostra.kml")
        obtido = {f["properties"]["nome"]: f["properties"]["extensao_km"] for f in fc["features"]}
        self.assertEqual({k: obtido[k] for k in esperado}, esperado)


class TestFalhas(unittest.TestCase):
    def assertFalha(self, texto):
        with self.assertRaises(c.ErroConversao):
            fc, _, _ = c.converter(kml_em_arquivo(texto))
            c.validar(fc)

    def test_xml_truncado(self):
        self.assertFalha(KML_OK[:600])

    def test_duas_raizes(self):
        self.assertFalha(KML_OK.replace("</Folder></Document>", "</Folder><Folder><name>x</name></Folder></Document>"))

    def test_coordenada_invalida(self):
        trecho = "-40.1,-20.1,0 -40.2,-20.2,0"
        self.assertIn(trecho, KML_OK)
        self.assertFalha(KML_OK.replace(trecho, "abc,def", 1))

    def test_coordenada_fora_do_intervalo(self):
        trecho = "-40.1,-20.1,0 -40.2,-20.2,0"
        self.assertFalha(KML_OK.replace(trecho, "-400,-20,0 -40.2,-20.2,0", 1))

    def test_linestring_com_um_ponto(self):
        trecho = "-40.1,-20.1,0 -40.2,-20.2,0"
        self.assertFalha(KML_OK.replace(trecho, "-40.1,-20.1,0", 1))

    def test_zero_features(self):
        vazio = '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Folder><name>r</name></Folder></Document></kml>'
        self.assertFalha(vazio)


class TestManifesto(unittest.TestCase):
    def test_primeira_execucao(self):
        m, mudou = c.montar_manifesto("h1", 10, "r", None, "2026-11-04T12:00:00Z")
        self.assertTrue(mudou)
        self.assertEqual(m["dados_atualizados_em"], "2026-11-04T12:00:00Z")

    def test_hash_igual_preserva_data(self):
        ant = {"hash_origem": "h1", "dados_atualizados_em": "2026-11-01T00:00:00Z"}
        m, mudou = c.montar_manifesto("h1", 10, "r", ant, "2026-11-04T12:00:00Z")
        self.assertFalse(mudou)
        self.assertEqual(m["dados_atualizados_em"], "2026-11-01T00:00:00Z")
        self.assertEqual(m["verificado_em"], "2026-11-04T12:00:00Z")

    def test_hash_diferente_atualiza_data(self):
        ant = {"hash_origem": "h0", "dados_atualizados_em": "2026-11-01T00:00:00Z"}
        m, mudou = c.montar_manifesto("h1", 10, "r", ant, "2026-11-04T12:00:00Z")
        self.assertTrue(mudou)
        self.assertEqual(m["dados_atualizados_em"], "2026-11-04T12:00:00Z")


class TestExecucao(unittest.TestCase):
    def test_ponta_a_ponta_e_falha_nao_grava(self):
        d = Path(tempfile.mkdtemp())
        kml = kml_em_arquivo(KML_OK)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(c.main(["--kml", str(kml), "--saida", str(d / "s"), "--estado", str(d / "m.json")]), 0)
        self.assertEqual(json.loads((d / "s" / "itinerarios.geojson").read_text())["type"], "FeatureCollection")
        self.assertNotIn("verificado_em", json.loads((d / "m.json").read_text()))
        ruim = kml_em_arquivo("<kml>")
        erro = io.StringIO()
        with contextlib.redirect_stderr(erro):
            self.assertEqual(c.main(["--kml", str(ruim), "--saida", str(d / "s2")]), 1)
        self.assertIn("::error::", erro.getvalue())
        self.assertFalse((d / "s2").exists())


if __name__ == "__main__":
    unittest.main()