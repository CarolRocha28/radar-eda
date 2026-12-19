"""Copia a skill do Radar para a pasta de skills do Hermes neste Windows.
Execute este script manualmente quando quiser instalar ou atualizar a skill.
Nunca execute sem autorização do usuário (conforme SPEC).
"""

import hashlib
import shutil
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
SKILL_ORIGEM = PASTA / "hermes" / "radar" / "SKILL.md"

# O Hermes (Orca) armazena skills em bot-linked-skills/{uuid}/skills/
SKILLS_BASE = Path.home() / "AppData" / "Roaming" / "orca" / "bot-linked-skills"


def md5(caminho: Path) -> str:
    return hashlib.md5(caminho.read_bytes()).hexdigest()


def listar_bots() -> list[Path]:
    """Retorna lista de pastas 'skills' encontradas em bot-linked-skills."""
    if not SKILLS_BASE.exists():
        return []
    candidatos = []
    for uuid_dir in sorted(SKILLS_BASE.iterdir()):
        if uuid_dir.is_dir():
            candidatos.append(uuid_dir / "skills")
    return candidatos


def escolher_destino(candidatos: list[Path]) -> Path | None:
    if not candidatos:
        return None
    if len(candidatos) == 1:
        return candidatos[0]
    print("Encontrei mais de uma instancia do Hermes. Escolha o destino:")
    for i, p in enumerate(candidatos):
        print(f"  [{i}] {p}")
    try:
        idx = int(input("Numero: ").strip())
        return candidatos[idx]
    except (ValueError, IndexError):
        print("Escolha invalida.")
        return None


def main():
    if not SKILL_ORIGEM.exists():
        print(f"Skill nao encontrada: {SKILL_ORIGEM}")
        sys.exit(1)

    candidatos = listar_bots()
    if not candidatos:
        print(f"Pasta de skills do Hermes nao encontrada em: {SKILLS_BASE}")
        print("Verifique a instalacao do Orca ou copie manualmente:")
        print(f"  Origem:  {SKILL_ORIGEM}")
        sys.exit(1)

    pasta_skills = escolher_destino(candidatos)
    if pasta_skills is None:
        sys.exit(1)

    destino_dir = pasta_skills / "radar"
    destino = destino_dir / "SKILL.md"

    # Skill identica ja instalada: nao reinstalar
    if destino.exists() and md5(destino) == md5(SKILL_ORIGEM):
        print("Skill ja esta instalada e atualizada. Nada mudou.")
        return

    destino_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_ORIGEM, destino)
    print(f"Skill instalada em: {destino}")
    print(f"Destino: {pasta_skills.parent.name}/skills/radar/SKILL.md")


if __name__ == "__main__":
    main()
