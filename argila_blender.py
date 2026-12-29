"""
PINTAR O MAPA COM A ARGILA (rodar dentro do Blender, na aba Scripting)
======================================================================

O que faz: aplica a imagem argila_mt.png sobre o STL do estado inteiro.

Lógica: a coordenada "Generated" do Blender vai de 0 a 1 de uma ponta à outra
da peça. Como a imagem tem os mesmos limites do estado, ela encaixa sozinha.
Por isso só funciona com o mapa completo, não com as 4 placas separadas.
"""

import bpy

IMAGEM = r"C:\gerar_sl_mt\argila_mt.png"
NOME_MATERIAL = "Mapa de argila"


def criar_material():
    """Monta os nós: posição na peça -> pixel da imagem -> cor."""
    antigo = bpy.data.materials.get(NOME_MATERIAL)
    if antigo:  # evita acumular cópias ao rodar de novo
        bpy.data.materials.remove(antigo)
    material = bpy.data.materials.new(NOME_MATERIAL)
    material.use_nodes = True
    nos, ligar = material.node_tree.nodes, material.node_tree.links.new
    nos.clear()

    posicao = nos.new("ShaderNodeTexCoord")
    textura = nos.new("ShaderNodeTexImage")
    superficie = nos.new("ShaderNodeBsdfPrincipled")
    saida = nos.new("ShaderNodeOutputMaterial")
    for i, no in enumerate((posicao, textura, superficie, saida)):
        no.location = (i * 300, 0)

    textura.image = bpy.data.images.load(IMAGEM, check_existing=True)
    textura.image.reload()  # pega a versão nova se a imagem foi refeita
    textura.extension = "EXTEND"  # não repete a imagem nas bordas
    superficie.inputs["Roughness"].default_value = 0.9  # fosco

    ligar(posicao.outputs["Generated"], textura.inputs["Vector"])
    ligar(textura.outputs["Color"], superficie.inputs["Base Color"])
    ligar(superficie.outputs["BSDF"], saida.inputs["Surface"])
    return material


def main():
    peca = bpy.context.active_object
    if peca is None or peca.type != "MESH" or not peca.select_get():
        raise RuntimeError("Clique no mapa completo antes de rodar o script.")
    material = criar_material()
    peca.data.materials.clear()
    peca.data.materials.append(material)

    # Muda as janelas 3D para "Prévia do material", que exibe as cores
    for janela in bpy.context.window_manager.windows:
        for area in janela.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.shading.type = "MATERIAL"
    print("Mapa de argila aplicado")


main()
