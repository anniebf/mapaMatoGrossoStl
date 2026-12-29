"""
BAIXA O MAPA DE ARGILA DE MATO GROSSO (Embrapa, 0-5 cm, pixel de 90 m)
======================================================================

O que faz: cria o arquivo "argila.tif" sem precisar clicar em nenhum site.

Lógica geral:
  1. Lê a divisa do estado para saber os limites da área.
  2. Divide essa área em 4 x 4 = 16 pedaços. Pedidos menores não estouram o
     limite de tempo do servidor.
  3. Baixa cada pedaço. Se a internet cair, rode de novo: ele continua de onde
     parou, porque os pedaços prontos ficam na pasta "cache_argila".
  4. Junta os pedaços em um único GeoTIFF.

Fonte: Embrapa Solos / GeoInfo, "Mapa de teor de argila do solo a 0-5 cm do
Brasil na resolução espacial de 90 m - Versão 2021". Valores em g/kg.

Como usar (na mesma pasta do gerar_stl_placas.py):
  python baixar_argila.py
  python argila_mt.py argila.tif
"""

import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from rasterio.merge import merge

from gerar_stl_placas import baixar_divisa

SERVIDOR = "https://geoinfo.dados.embrapa.br/geoserver/ows"
CAMADA = "geonode__br_90m_clay_content_0_5cm_pred"
PASTA = Path("cache_argila")
SAIDA = "argila.tif"
PEDACOS = 4       # 4 x 4 = 16 downloads
FOLGA = 0.01      # sobra em volta do estado, em graus (cerca de 1 km)
SEM_DADO = -9999  # valor que a Embrapa usa onde não há informação
TENTATIVAS = 3


def montar_url(oeste, sul, leste, norte):
    """Monta o pedido WCS, o padrão usado para baixar mapas com valores."""
    parametros = [
        ("service", "WCS"), ("version", "2.0.1"), ("request", "GetCoverage"),
        ("coverageId", CAMADA), ("format", "image/tiff"),
        ("geotiff:compression", "DEFLATE"),
        ("subset", f"Lat({sul:.6f},{norte:.6f})"),
        ("subset", f"Long({oeste:.6f},{leste:.6f})"),
    ]
    return f"{SERVIDOR}?{urllib.parse.urlencode(parametros)}"


def baixar_pedaco(url, destino):
    """Baixa um pedaço, tentando de novo se o servidor falhar."""
    if destino.exists():
        return
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            with urllib.request.urlopen(url, timeout=300) as resposta:
                dados = resposta.read()
            # Quando dá erro, o servidor pode responder um texto em vez do mapa.
            # Todo TIFF começa com "II" ou "MM"
            if dados[:2] not in (b"II", b"MM"):
                raise OSError(f"resposta inesperada: {dados[:200]!r}")
            # Grava com outro nome e renomeia, para nunca sobrar arquivo parcial
            parcial = destino.with_suffix(".parcial")
            parcial.write_bytes(dados)
            parcial.replace(destino)
            return
        except OSError as erro:  # inclui falha de rede e tempo esgotado
            print(f"\n  tentativa {tentativa} de {TENTATIVAS} falhou: {erro}")
            time.sleep(5 * tentativa)
    raise SystemExit("Não consegui baixar. Rode de novo para continuar de onde parou.")


def baixar_tudo(limites):
    """Baixa os pedaços e devolve a lista de arquivos."""
    oeste, sul, leste, norte = limites
    lons = np.linspace(oeste - FOLGA, leste + FOLGA, PEDACOS + 1)
    lats = np.linspace(sul - FOLGA, norte + FOLGA, PEDACOS + 1)
    PASTA.mkdir(exist_ok=True)
    arquivos = []
    for l in range(PEDACOS):
        for c in range(PEDACOS):
            destino = PASTA / f"pedaco_{l + 1}_{c + 1}.tif"
            print(f"  pedaço {len(arquivos) + 1} de {PEDACOS ** 2}", flush=True)
            baixar_pedaco(montar_url(lons[c], lats[l], lons[c + 1], lats[l + 1]), destino)
            arquivos.append(destino)
    return arquivos


def juntar(arquivos):
    """Une os pedaços em um GeoTIFF compactado."""
    dados, posicao = merge([str(a) for a in arquivos], nodata=SEM_DADO)
    with rasterio.open(arquivos[0]) as exemplo:
        projecao = exemplo.crs
    with rasterio.open(SAIDA, "w", driver="GTiff", count=1, dtype=dados.dtype,
                       height=dados.shape[1], width=dados.shape[2], crs=projecao,
                       transform=posicao, nodata=SEM_DADO,
                       compress="deflate", tiled=True) as mapa:
        mapa.write(dados)


def main():
    divisa = baixar_divisa(Path("cache_relevo"))
    print("Baixando o mapa de argila (cerca de 200 MB, uns 6 minutos)...")
    arquivos = baixar_tudo((*divisa.min(axis=0), *divisa.max(axis=0)))
    print("Juntando os pedaços...")
    juntar(arquivos)
    print(f"Pronto: {Path(SAIDA).resolve()}")
    print("Agora rode: python argila_mt.py argila.tif")


if __name__ == "__main__":
    main()