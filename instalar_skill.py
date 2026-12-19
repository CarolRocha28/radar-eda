"""Copia a skill do Radar para a pasta de skills do Hermes neste Windows.
Execute este script manualmente quando quiser instalar ou atualizar a skill.
"""

import hashlib
import shutil
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
SKILL_ORIGEM = PASTA / "hermes" / "radar" / "SKILL.md"

# Pasta de skills do Hermes no Windows
SKILLS_BASE = Path.home() / "AppData" / "Roaming" / "orca" / "bot-linked-skills"


def md5(caminho):
    return hashlib.md5(caminho.read_bytes()).hexdigest()


def encontrar_pasta_skills():
    """Busca o diretório skills dentro de bot-linked-skills."""
    if not SKILLS_BASE.exists():
        return None
    candidatos = []
    for uuid_dir in SKILLS_BASE.iterdir():
        if uuid_dir.is_dir():
            pasta_skills = uuid_dir / "skills"
            candidatos.append(pasta_skills)
    if not candidatos:
        return None
    if len(candidatos) == 1:
        return candidatos[0]
    # Mais de um bot: listar e pedir escolha
    print("Encontrei mais de um bot. Escolha a pasta de destino:")
    for i, p in enumerate(candidatos):
        print(f"  [{i}] {p}")
    try:
        escolha = int(input("Número: ").strip())
        return candidatos[escolha]
    except (ValueError, IndexError):
        print("Escolha inválida.")
        return None


def main():
    if not SKILL_ORIGEM.exists():
        print(f"Skill não encontrada em: {SKILL_ORIGEM}")
        sys.exit(1)

    pasta_skills = encontrar_pasta_skills()
    if pasta_skills is None:
        print(f"Pasta de skills do Hermes não encontrada em: {SKILLS_BASE}")
        print("Verifique a instalação do Orca ou copie manualmente:")
        print(f"  Origem:  {SKILL_ORIGEM}")
        sys.exit(1)

    destino_dir = pasta_skills / "radar"
    destino = destino_dir / "SKILL.md"

    # Verificar se já está instalado e igual
    if destino.exists() and md5(destino) == md5(SKILL_ORIGEM):
        print("Skill já está instalada e atualizada. Nada mudou.")
        return

    destino_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_ORIGEM, destino)
    print(f"Skill instalada em: {destino}")


if __name__ == "__main__":
    main()
