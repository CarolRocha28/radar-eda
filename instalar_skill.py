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

# Hermes armazena skills em AppData\Local\hermes\skills\{categoria}\
SKILL_DESTINO = Path.home() / "AppData" / "Local" / "hermes" / "skills" / "radar" / "SKILL.md"


def md5(caminho: Path) -> str:
    return hashlib.md5(caminho.read_bytes()).hexdigest()


def main():
    if not SKILL_ORIGEM.exists():
        print(f"Skill nao encontrada: {SKILL_ORIGEM}")
        sys.exit(1)

    hermes_skills = SKILL_DESTINO.parent.parent  # AppData\Local\hermes\skills\
    if not hermes_skills.exists():
        print(f"Pasta de skills do Hermes nao encontrada: {hermes_skills}")
        print("Verifique a instalacao do Hermes ou copie manualmente:")
        print(f"  Origem:  {SKILL_ORIGEM}")
        print(f"  Destino: {SKILL_DESTINO}")
        sys.exit(1)

    # Skill identica ja instalada: nao reinstalar
    if SKILL_DESTINO.exists() and md5(SKILL_DESTINO) == md5(SKILL_ORIGEM):
        print("Skill ja esta instalada e atualizada. Nada mudou.")
        return

    SKILL_DESTINO.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_ORIGEM, SKILL_DESTINO)
    print(f"Skill instalada em: {SKILL_DESTINO}")


if __name__ == "__main__":
    main()
