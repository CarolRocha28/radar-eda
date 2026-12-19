import csv
import re
import unicodedata
from pathlib import Path


def normalizar(texto):
    letras = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in letras if not unicodedata.combining(c))


def palavra(item):
    # Flexões das palavras usadas no CSV, inclusive nas expressões.
    if item in {"de", "em", "para", "uso", "ensino", "tapa"}:
        return item
    if item.endswith("ao"):
        return item[:-2] + ("aos?" if item == "mao" else "(?:ao|oes)")
    if item.endswith(("al", "el")):
        return item[:-1] + "(?:l|is)"
    if item.endswith(("r", "z")):
        return item + "(?:es)?"
    return item if item.endswith("s") else item + "s?"


def compilar(campo):
    termos = []
    for termo in normalizar(campo).split(","):
        partes = re.findall(r"\w+", termo)
        if partes:
            termos.append(r"[\s-]+".join(map(palavra, partes)))
    if termos:
        return re.compile(r"\b(?:" + "|".join(termos) + r")\b")


DESTAQUES = []
regras = []
with Path(__file__).with_name("areas.csv").open(encoding="utf-8-sig", newline="") as arquivo:
    for linha in csv.DictReader(arquivo, delimiter=";"):
        area = linha["area"].strip()
        if linha["destaque"].strip().lower() == "sim":
            DESTAQUES.append(area)
        regras.append((area, compilar(linha["incluir"]), compilar(linha["excluir"]),
                       compilar(linha["ignorar"])))


def classificar(objeto):
    texto = normalizar(objeto or "")
    for area, incluir, excluir, ignorar in regras:
        trecho = ignorar.sub(" ", texto) if ignorar else texto
        if excluir and excluir.search(trecho):
            continue
        if incluir and incluir.search(trecho):
            return area
    return "Outros"
