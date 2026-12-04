"""Mapeamentos de categorias (slugs) para a seção de hardware da Pichau.

A ideia aqui é manter os termos que o usuário digita (ou que vêm do env)
separados do template em si, deixando os arquivos mais organizados.

Observação:
- Os slugs exatos podem variar no site. Ajuste aqui se necessário.
"""

MAPEAMENTO_SLUG_PICHAU_HARDWARE: dict[str, str] = {
    # CPUs
    "processador": "processadores",
    "processadores": "processadores",
    "cpu": "processadores",

    # Placas-mãe
    "placa-mae": "placas-mae",
    "placa-mãe": "placas-mae",
    "placas-mae": "placas-mae",
    "placas-mãe": "placas-mae",
    "motherboard": "placas-mae",

    # Memórias
    "memoria": "memorias",
    "memória": "memorias",
    "memorias": "memorias",
    "memórias": "memorias",
    "ram": "memorias",

    # Placas de vídeo
    "placa-de-video": "placas-de-video",
    "placa-de-vídeo": "placas-de-video",
    "placas-de-video": "placas-de-video",
    "placas-de-vídeo": "placas-de-video",
    "gpu": "placas-de-video",

    # Armazenamento
    "hd": "hd",
    "hdd": "hd",
    "ssd": "ssd",

    # Fonte / gabinete
    # Observação: no momento o site usa o slug no singular.
    "fonte": "fonte",
    "fontes": "fonte",
    "psu": "fonte",

    "gabinete": "gabinete",
    "gabinetes": "gabinete",
    "case": "gabinete",
}
