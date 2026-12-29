"""
MAPA DE CALOR POR ALTITUDE (rodar dentro do Blender, na aba Scripting)
======================================================================

O que faz: pinta as peças selecionadas conforme a altura, do azul (baixo)
ao vermelho (alto).

Lógica geral:
  1. Lê a altura (Z) dos vértices das peças selecionadas.
  2. Descobre a faixa de alturas do relevo, ignorando o fundo da peça.
  3. Cria um material que converte altura -> cor.
  4. Aplica o material e muda a tela para o modo que mostra cores.

A cor é calculada pelo material, sem alterar a malha. Por isso funciona bem
mesmo com milhões de triângulos.

Várias placas: selecione todas antes de rodar. Elas usam a mesma escala de
cores, então a mesma altitude tem a mesma cor em todas.
"""

import bpy
import numpy as np

NOME_MATERIAL = "Mapa de calor"

# (posição de 0 a 1, cor em vermelho/verde/azul). Mude aqui para trocar as cores
CORES = [
    (0.00, (0.00, 0.05, 0.60)),  # azul: mais baixo
    (0.25, (0.00, 0.55, 0.80)),  # ciano
    (0.50, (0.05, 0.60, 0.05)),  # verde
    (0.75, (1.00, 0.75, 0.00)),  # amarelo
    (1.00, (0.80, 0.00, 0.00)),  # vermelho: mais alto
]


def alturas_do_topo(objeto):
    """Devolve o Z dos vértices do relevo, sem os do fundo da peça."""
    vertices = objeto.data.vertices
    coordenadas = np.empty(len(vertices) * 3, dtype=np.float32)
    vertices.foreach_get("co", coordenadas)  # leitura rápida, de uma vez só
    z = coordenadas[2::3]
    # O fundo é plano e fica no menor Z; o relevo começa acima dele
    return z[z > z.min() + (z.max() - z.min()) * 0.001]


def criar_material(z_baixo, z_alto):
    """Monta os nós: posição -> altura -> escala de 0 a 1 -> cor."""
    antigo = bpy.data.materials.get(NOME_MATERIAL)
    if antigo:  # evita acumular cópias ao rodar de novo
        bpy.data.materials.remove(antigo)
    material = bpy.data.materials.new(NOME_MATERIAL)
    material.use_nodes = True
    nos, ligar = material.node_tree.nodes, material.node_tree.links.new
    nos.clear()

    posicao = nos.new("ShaderNodeTexCoord")
    separar = nos.new("ShaderNodeSeparateXYZ")
    faixa = nos.new("ShaderNodeMapRange")
    rampa = nos.new("ShaderNodeValToRGB")
    superficie = nos.new("ShaderNodeBsdfPrincipled")
    saida = nos.new("ShaderNodeOutputMaterial")
    for i, no in enumerate((posicao, separar, faixa, rampa, superficie, saida)):
        no.location = (i * 280, 0)

    faixa.inputs["From Min"].default_value = z_baixo
    faixa.inputs["From Max"].default_value = z_alto
    superficie.inputs["Roughness"].default_value = 0.9  # fosco, sem reflexo

    # A rampa já nasce com 2 cores; as outras são acrescentadas
    elementos = rampa.color_ramp.elements
    while len(elementos) < len(CORES):
        elementos.new(0.5)
    for elemento, (posicao_cor, cor) in zip(elementos, CORES):
        elemento.position = posicao_cor
        elemento.color = (*cor, 1.0)

    ligar(posicao.outputs["Object"], separar.inputs["Vector"])
    ligar(separar.outputs["Z"], faixa.inputs["Value"])
    ligar(faixa.outputs["Result"], rampa.inputs["Fac"])
    ligar(rampa.outputs["Color"], superficie.inputs["Base Color"])
    ligar(superficie.outputs["BSDF"], saida.inputs["Surface"])
    return material


def mostrar_cores():
    """Muda as janelas 3D para 'Prévia do material', que exibe as cores."""
    for janela in bpy.context.window_manager.windows:
        for area in janela.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.shading.type = "MATERIAL"


def main():
    pecas = [o for o in bpy.context.selected_objects if o.type == "MESH"]
    if not pecas:
        raise RuntimeError("Selecione a peça do relevo antes de rodar o script.")

    alturas = np.concatenate([alturas_do_topo(o) for o in pecas])
    # Ignora os 2% extremos: um pico isolado deixaria o resto todo azul
    z_baixo, z_alto = (float(v) for v in np.percentile(alturas, (2, 98)))

    material = criar_material(z_baixo, z_alto)
    for peca in pecas:
        peca.data.materials.clear()
        peca.data.materials.append(material)
    mostrar_cores()
    print(f"Mapa de calor aplicado em {len(pecas)} peça(s)")


main()