"""
MAPA DE ARGILA DE MATO GROSSO (gera a imagem de cores)
======================================================

O que faz: lê o GeoTIFF de teor de argila (MapBiomas ou Embrapa), recorta a área de Mato
Grosso e cria "argila_mt.png", uma imagem que encaixa exatamente no STL.

Lógica geral:
  1. Lê a divisa que o gerar_stl_placas.py já baixou, para saber os limites.
  2. Lê do GeoTIFF só essa área, já reduzida. O arquivo pode ser do Brasil
     inteiro e muito grande; assim ele nunca é carregado por completo na memória.
  3. Descobre a faixa de valores e troca cada valor por uma cor.
  4. Salva a imagem e mostra a legenda (qual valor corresponde a cada cor).

Encaixe: o STL e a imagem usam os mesmos limites de longitude e latitude.

Como usar (na mesma pasta do gerar_stl_placas.py):
  pip install rasterio
  python argila_mt.py nome_do_arquivo.tif
"""

import sys
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.warp import reproject

from gerar_stl_placas import baixar_divisa

LARGURA = 4000  # pixels da imagem final
SAIDA = "argila_mt.png"
SEM_DADO = -9999  # marca interna para pontos sem informação
CINZA = (150, 150, 150)  # locais sem dado, como rios e lagos

# Cores do menor para o maior teor de argila (posição de 0 a 1, cor RGB)
CORES = [
    (0.00, (255, 245, 200)),  # creme: pouca argila (solo arenoso)
    (0.25, (250, 200, 110)),
    (0.50, (230, 130, 50)),
    (0.75, (180, 60, 25)),
    (1.00, (90, 15, 15)),     # vinho: muita argila
]


def ler_argila(caminho, limites):
    """
    Lê a área do estado, convertida para longitude/latitude.

    A imagem final sempre tem os limites exatos do estado. Se o arquivo cobrir
    uma área menor, o que faltar fica sem dado, em vez de esticar o mapa.
    """
    oeste, sul, leste, norte = limites
    altura = round(LARGURA * (norte - sul) / (leste - oeste))
    grade = from_bounds(oeste, sul, leste, norte, LARGURA, altura)
    dados = np.full((altura, LARGURA), SEM_DADO, dtype="float32")
    with rasterio.open(caminho) as origem:
        if origem.crs is None:
            raise SystemExit("O arquivo não informa a projeção do mapa.")
        reproject(rasterio.band(origem, 1), dados,
                  src_nodata=origem.nodata, dst_nodata=SEM_DADO,
                  dst_transform=grade, dst_crs="EPSG:4326",
                  resampling=Resampling.average, init_dest_nodata=True)
    # Descarta também valores negativos, que não existem em teor de argila
    return np.ma.masked_less(np.ma.masked_invalid(dados), 0)


def colorir(dados):
    """Troca valores por cores e devolve (imagem, menor, maior)."""
    validos = dados.compressed()
    if validos.size == 0:
        raise SystemExit("Não há dados de Mato Grosso neste arquivo.")
    # Ignora os 2% extremos para as cores ficarem bem distribuídas
    menor, maior = np.percentile(validos, (2, 98))
    escala = np.clip((dados.filled(menor) - menor) / max(maior - menor, 1e-6), 0, 1)
    posicoes = [p for p, _ in CORES]
    canais = [np.interp(escala, posicoes, [c[i] for _, c in CORES]) for i in range(3)]
    imagem = np.dstack(canais).round().astype("uint8")
    imagem[np.ma.getmaskarray(dados)] = CINZA
    return imagem, menor, maior


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python argila_mt.py nome_do_arquivo.tif")
    divisa = baixar_divisa(Path("cache_relevo"))
    limites = (*divisa.min(axis=0), *divisa.max(axis=0))

    print("Lendo o mapa de argila (pode demorar)...")
    imagem, menor, maior = colorir(ler_argila(sys.argv[1], limites))
    Image.fromarray(imagem).save(SAIDA)

    print("Legenda, na unidade do arquivo original:")
    for posicao, cor in CORES:
        print(f"  {menor + posicao * (maior - menor):7.1f}  ->  RGB {cor}")
    print(f"Pronto: {Path(SAIDA).resolve()}")


if __name__ == "__main__":
    main()