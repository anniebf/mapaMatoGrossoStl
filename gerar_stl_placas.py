"""
GERADOR DE STL DO RELEVO DE MATO GROSSO
=======================================

O que faz: cria um arquivo .stl do estado com as elevações reais, recortado na
divisa e fechado (com base e paredes), pronto para impressão 3D ou Blender.

Lógica geral, em 5 etapas:
  1. baixar_divisa   -> baixa o contorno do estado (GeoJSON).
  2. baixar_relevo   -> baixa imagens "terrarium", em que a cor de cada pixel
                        guarda a altitude em metros, e junta tudo numa matriz.
  3. montar_grade    -> cria uma grade regular, lê a altitude de cada ponto e
                        marca quais quadradinhos ficam dentro do estado.
  4. dividir         -> corta a grade em partes iguais (padrão 2 x 2 = 4 placas).
     montar_malha    -> transforma cada parte em triângulos (topo, fundo, paredes).
  5. salvar_stl      -> confere se a malha é fechada e grava o STL binário,
                        um arquivo por placa.

Encaixe das placas: todas usam a mesma altura de referência e são cortadas
exatamente na mesma linha, então o relevo continua de uma placa para a outra.

Por que exagerar a altura: o estado tem mais de 1.000 km de largura e o relevo
menos de 1 km de altura. Em escala real, num modelo de 20 cm, o relevo teria
frações de milímetro e pareceria uma placa lisa.

Como usar:
  pip install numpy pillow
  python gerar_stl_mt.py
  python gerar_stl_mt.py --exagero 60 --tamanho 400
  python gerar_stl_mt.py --divisoes 1 --tamanho 240   (peça única)
"""

import argparse
import io
import json
import math
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

URL_DIVISA = ("https://raw.githubusercontent.com/codeforgermany/click_that_hood/"
              "main/public/data/brazil-states.geojson")
URL_RELEVO = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
ESTADO = "Mato Grosso"
ZOOM = 9              # nível de detalhe do relevo: cerca de 300 m por pixel
LADO_TILE = 256       # cada imagem de relevo tem 256 x 256 pixels
KM_POR_GRAU = 111.32  # tamanho aproximado de 1 grau de latitude


# ---------------------------------------------------------------- downloads
def baixar(url, destino):
    """Baixa um arquivo, ou reaproveita o que já foi baixado antes."""
    if not destino.exists():
        destino.parent.mkdir(parents=True, exist_ok=True)
        pedido = urllib.request.Request(url, headers={"User-Agent": "gerar-stl-mt"})
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            dados = resposta.read()
        # Só grava depois de baixar tudo, para não deixar arquivo pela metade
        destino.write_bytes(dados)
    return destino.read_bytes()


def baixar_divisa(cache):
    """Devolve o contorno do estado como matriz de pontos (longitude, latitude)."""
    dados = json.loads(baixar(URL_DIVISA, cache / "estados.geojson"))
    for item in dados["features"]:
        if item["properties"].get("name") == ESTADO:
            geometria = item["geometry"]
            poligonos = geometria["coordinates"]
            if geometria["type"] == "Polygon":
                poligonos = [poligonos]
            # O contorno externo com mais pontos é o corpo principal do estado
            externo = max((p[0] for p in poligonos), key=len)
            return np.array(externo, dtype=float)[:, :2]
    raise SystemExit(f"Estado não encontrado no arquivo: {ESTADO}")


# ------------------------------------------------------------------- relevo
def para_pixel(lon, lat):
    """Converte longitude/latitude em pixel do mapa mundial (Web Mercator)."""
    total = LADO_TILE * 2 ** ZOOM
    x = (np.asarray(lon) + 180) / 360 * total
    rad = np.radians(lat)
    y = (1 - np.arcsinh(np.tan(rad)) / math.pi) / 2 * total
    return x, y


def baixar_relevo(divisa, cache):
    """Baixa as imagens que cobrem o estado e devolve (altitudes, x0, y0)."""
    x, y = para_pixel(divisa[:, 0], divisa[:, 1])
    # 2 pixels de folga evitam ler fora da matriz na hora de interpolar
    tx0, tx1 = int((x.min() - 2) // LADO_TILE), int((x.max() + 2) // LADO_TILE)
    ty0, ty1 = int((y.min() - 2) // LADO_TILE), int((y.max() + 2) // LADO_TILE)
    altitudes = np.zeros(((ty1 - ty0 + 1) * LADO_TILE, (tx1 - tx0 + 1) * LADO_TILE))
    total, feitos = (tx1 - tx0 + 1) * (ty1 - ty0 + 1), 0

    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            url = URL_RELEVO.format(z=ZOOM, x=tx, y=ty)
            bruto = baixar(url, cache / f"{ZOOM}_{tx}_{ty}.png")
            cor = np.asarray(Image.open(io.BytesIO(bruto)).convert("RGB"), dtype=float)
            # Fórmula do formato terrarium: cor -> altitude em metros
            metros = cor[..., 0] * 256 + cor[..., 1] + cor[..., 2] / 256 - 32768
            linha, coluna = (ty - ty0) * LADO_TILE, (tx - tx0) * LADO_TILE
            altitudes[linha:linha + LADO_TILE, coluna:coluna + LADO_TILE] = metros
            feitos += 1
            print(f"\r  relevo: {feitos}/{total}", end="", flush=True)
    print()
    return altitudes, tx0 * LADO_TILE, ty0 * LADO_TILE


def interpolar(matriz, x, y):
    """Lê a matriz em posições quebradas, misturando os 4 pixels vizinhos."""
    x, y = x - 0.5, y - 0.5  # o valor do pixel vale para o centro dele
    c, l = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - c, y - l
    cima = matriz[l, c] * (1 - fx) + matriz[l, c + 1] * fx
    baixo = matriz[l + 1, c] * (1 - fx) + matriz[l + 1, c + 1] * fx
    return cima * (1 - fy) + baixo * fy


# -------------------------------------------------------------------- grade
def remover_toques_diagonais(dentro):
    """
    Dois quadradinhos que se tocam só pela quina geram uma aresta inválida
    no STL. Aqui preenchemos um vizinho até não sobrar nenhum caso.
    """
    while True:
        a, b = dentro[:-1, :-1], dentro[:-1, 1:]
        c, d = dentro[1:, :-1], dentro[1:, 1:]
        caso1, caso2 = a & d & ~b & ~c, b & c & ~a & ~d
        if not (caso1.any() or caso2.any()):
            return dentro
        dentro[:-1, 1:] |= caso1
        dentro[:-1, :-1] |= caso2


def montar_grade(divisa, relevo, resolucao, tamanho_mm):
    """Devolve X e Y em mm, altitude em metros, máscara do estado e a escala."""
    altitudes, x0, y0 = relevo
    lon0, lat0 = divisa.min(axis=0)
    lon1, lat1 = divisa.max(axis=0)
    # 1 grau de longitude encolhe longe do equador; o cosseno corrige isso
    km_lon = KM_POR_GRAU * math.cos(math.radians((lat0 + lat1) / 2))
    largura, altura = (lon1 - lon0) * km_lon, (lat1 - lat0) * KM_POR_GRAU
    passo = max(largura, altura) / resolucao
    nx, ny = math.ceil(largura / passo), math.ceil(altura / passo)

    # Vértices da grade: a linha 0 é o sul, a coluna 0 é o oeste
    lon = np.minimum(lon0 + np.arange(nx + 1) * passo / km_lon, lon1)
    lat = np.minimum(lat0 + np.arange(ny + 1) * passo / KM_POR_GRAU, lat1)
    malha_lon, malha_lat = np.meshgrid(lon, lat)
    px, py = para_pixel(malha_lon, malha_lat)
    metros = interpolar(altitudes, px - x0, py - y0)

    # Desenha o contorno numa imagem: pixel aceso = quadradinho dentro
    imagem = Image.new("1", (nx, ny))
    pontos = np.column_stack([(divisa[:, 0] - lon0) * km_lon / passo - 0.5,
                              (divisa[:, 1] - lat0) * KM_POR_GRAU / passo - 0.5])
    ImageDraw.Draw(imagem).polygon([tuple(p) for p in pontos], fill=1)
    dentro = remover_toques_diagonais(np.array(imagem, dtype=bool))

    mm_por_km = tamanho_mm / max(largura, altura)
    x_mm = (malha_lon - lon0) * km_lon * mm_por_km
    y_mm = (malha_lat - lat0) * KM_POR_GRAU * mm_por_km
    return x_mm, y_mm, metros, dentro, mm_por_km


def dividir(dentro, divisoes):
    """
    Corta o estado em divisoes x divisoes partes, de norte para sul e de oeste
    para leste. Cada parte é uma máscara do mesmo tamanho da original, só com
    os quadradinhos daquela placa acesos.
    """
    cortes_l = np.linspace(0, dentro.shape[0], divisoes + 1).round().astype(int)
    cortes_c = np.linspace(0, dentro.shape[1], divisoes + 1).round().astype(int)
    partes = []
    for l in reversed(range(divisoes)):  # a linha 0 é o sul, então inverte
        for c in range(divisoes):
            parte = np.zeros_like(dentro)
            area = (slice(cortes_l[l], cortes_l[l + 1]), slice(cortes_c[c], cortes_c[c + 1]))
            parte[area] = dentro[area]
            if parte.any():
                partes.append((f"L{divisoes - l}C{c + 1}", parte))
    return partes


# -------------------------------------------------------------------- malha
def quinas_usadas(dentro):
    """Marca os vértices que são quina de algum quadradinho aceso."""
    usados = np.zeros((dentro.shape[0] + 1, dentro.shape[1] + 1), dtype=bool)
    for dl, dc in ((0, 0), (0, 1), (1, 0), (1, 1)):
        usados[dl:dl + dentro.shape[0], dc:dc + dentro.shape[1]] |= dentro
    return usados


def montar_malha(x, y, metros, dentro, mm_por_km, exagero, base_mm, menor_metro):
    """Cria vértices e triângulos do sólido: topo, fundo e paredes."""
    # O ponto mais baixo do ESTADO (não da placa) fica na altura da base;
    # é isso que faz as placas terem a mesma altura na emenda
    z = base_mm + (metros - menor_metro) / 1000 * mm_por_km * exagero
    n = x.size
    topo = np.column_stack([x.ravel(), y.ravel(), z.ravel()])
    fundo = np.column_stack([x.ravel(), y.ravel(), np.zeros(n)])
    vertices = np.vstack([topo, fundo])  # vértice i do topo -> i + n no fundo

    # Quinas de cada quadradinho: a=sudoeste, b=sudeste, c=nordeste, d=noroeste
    indice = np.arange(n).reshape(x.shape)
    a, b = indice[:-1, :-1], indice[:-1, 1:]
    d, c = indice[1:, :-1], indice[1:, 1:]

    def quadrado(p, q, r, s):
        """Divide um quadrado em 2 triângulos (anti-horário visto de fora)."""
        return [np.column_stack([p, q, r]), np.column_stack([p, r, s])]

    A, B, C, D = a[dentro], b[dentro], c[dentro], d[dentro]
    faces = quadrado(A, B, C, D) + quadrado(A + n, D + n, C + n, B + n)

    # Paredes: só onde o vizinho daquele lado está fora do estado
    m = np.pad(dentro, 1)
    lados = ((m[:-2, 1:-1], a, b), (m[1:-1, 2:], b, c),
             (m[2:, 1:-1], c, d), (m[1:-1, :-2], d, a))
    for vizinho, p, q in lados:
        borda = dentro & ~vizinho
        P, Q = p[borda], q[borda]
        faces += quadrado(P + n, Q + n, Q, P)
    return vertices, np.vstack(faces)


def malha_fechada(faces):
    """Num sólido fechado, cada aresta aparece uma vez em cada sentido."""
    ida = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]).astype(np.int64)
    base = int(faces.max()) + 1
    codigo_ida = np.sort(ida[:, 0] * base + ida[:, 1])
    codigo_volta = np.sort(ida[:, 1] * base + ida[:, 0])
    return bool((np.diff(codigo_ida) > 0).all() and (codigo_ida == codigo_volta).all())


def salvar_stl(caminho, vertices, faces):
    """Grava em STL binário, bem menor que o STL em texto."""
    if not malha_fechada(faces):
        raise SystemExit("A malha ficou aberta; o STL não foi salvo.")
    triangulos = vertices[faces].astype("<f4")
    normais = np.cross(triangulos[:, 1] - triangulos[:, 0],
                       triangulos[:, 2] - triangulos[:, 0])
    normais /= np.maximum(np.linalg.norm(normais, axis=1, keepdims=True), 1e-12)
    registro = np.zeros(len(faces), dtype=[("normal", "<f4", 3),
                                           ("vertices", "<f4", (3, 3)),
                                           ("extra", "<u2")])
    registro["normal"], registro["vertices"] = normais, triangulos
    with open(caminho, "wb") as arquivo:
        arquivo.write(b"Relevo de Mato Grosso".ljust(80, b" "))
        arquivo.write(np.uint32(len(faces)).tobytes())
        arquivo.write(registro.tobytes())


# ---------------------------------------------------------------- principal
def main():
    p = argparse.ArgumentParser(description="Gera o STL do relevo de Mato Grosso")
    p.add_argument("--tamanho", type=float, default=480, help="maior lado do mapa montado, em mm")
    p.add_argument("--exagero", type=float, default=40, help="vezes que a altura é aumentada")
    p.add_argument("--base", type=float, default=3, help="espessura da base, em mm")
    p.add_argument("--resolucao", type=int, default=2000, help="pontos no maior lado")
    p.add_argument("--divisoes", type=int, default=3, help="2 = 2x2 = 4 placas; 1 = peça única")
    p.add_argument("--mesa", type=float, default=255, help="lado da mesa da impressora, em mm")
    p.add_argument("--saida", default="mato_grosso", help="começo do nome dos arquivos")
    op = p.parse_args()

    cache = Path("cache_relevo")  # evita baixar tudo de novo na próxima vez
    print("1/4 Baixando a divisa do estado...")
    divisa = baixar_divisa(cache)
    print("2/4 Baixando o relevo...")
    relevo = baixar_relevo(divisa, cache)
    print("3/4 Montando o modelo...")
    x, y, metros, dentro, escala = montar_grade(divisa, relevo, op.resolucao, op.tamanho)
    menor_metro = metros[quinas_usadas(dentro)].min()

    print("4/4 Salvando as placas...")
    for nome, parte in dividir(dentro, op.divisoes):
        vertices, faces = montar_malha(x, y, metros, parte, escala,
                                       op.exagero, op.base, menor_metro)
        # Descarta vértices sem uso e encosta a placa na origem da mesa
        indices, faces = np.unique(faces, return_inverse=True)
        vertices, faces = vertices[indices], faces.reshape(-1, 3)
        vertices[:, :2] -= vertices[:, :2].min(axis=0)
        lx, ly, lz = vertices.max(axis=0)
        if max(lx, ly) > op.mesa:
            raise SystemExit(f"A placa {nome} ({lx:.0f} x {ly:.0f} mm) não cabe na mesa. "
                             "Diminua --tamanho ou aumente --divisoes.")
        arquivo = Path(f"{op.saida}_{nome}.stl")
        salvar_stl(arquivo, vertices, faces)
        print(f"  {arquivo.name}: {lx:.0f} x {ly:.0f} x {lz:.1f} mm")
    print(f"Pronto! Arquivos em: {Path.cwd()}")


if __name__ == "__main__":
    main()