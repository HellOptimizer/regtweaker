# -*- coding: utf-8 -*-
"""Écriture « tout ou rien » dans le registre.

Un réglage écrit parfois plusieurs valeurs. Si l'une est refusée (protection du système, antivirus, disque), celles
déjà écrites sont remises aussitôt : aucun réglage ne reste à moitié appliqué. Chaque écriture est relue ensuite, car
Windows accepte parfois une valeur qu'il ne garde pas. Les changements réellement faits sont rendus à l'appelant, avec
l'état d'avant et d'après : c'est ce qui permet de les annuler un par un."""
from __future__ import annotations

from dataclasses import dataclass

from .registry import (
    data_from_json,
    data_to_json,
    delete_value,
    describe_os_error,
    nearest_existing_ancestor,
    normalize_key,
    prune_empty_keys,
    read_value,
    short_key,
    values_equal,
    write_value,
)


@dataclass(frozen=True)
class Op:
    """Une valeur à écrire (`exists`) ou à supprimer. `ancestor` : clé au-delà de laquelle une clé vide est gardée."""

    key: str
    name: str
    exists: bool
    type: str = ""
    data: object = None
    ancestor: str | None = None


def snapshot(key: str, name: str) -> dict:
    """État d'une valeur, prêt pour le JSON. Lève OSError si l'accès est refusé."""
    current = read_value(key, name)
    if current["exists"]:
        return {"exists": True, "type": current["type"], "data": data_to_json(current["type"], current["data"])}
    return {"exists": False, "ancestor": nearest_existing_ancestor(key)}


def same_state(a: dict, b: dict) -> bool:
    if bool(a.get("exists")) != bool(b.get("exists")):
        return False
    return not a.get("exists") or (a.get("type"), a.get("data")) == (b.get("type"), b.get("data"))


def op_from_snapshot(key: str, name: str, state: dict) -> Op:
    if state.get("exists"):
        return Op(key, name, True, state["type"], data_from_json(state["type"], state.get("data")))
    return Op(key, name, False, ancestor=state.get("ancestor"))


def _write(op: Op) -> None:
    if op.exists:
        write_value(op.key, op.name, op.type, op.data)
        read = read_value(op.key, op.name)
        if not read["exists"] or not values_equal(op.type, read["data"], op.data):
            raise OSError("Windows n'a pas gardé la valeur écrite")
    else:
        delete_value(op.key, op.name)
        if read_value(op.key, op.name)["exists"]:
            raise OSError("Windows n'a pas supprimé la valeur")
        if op.ancestor:
            prune_empty_keys(op.key, op.ancestor)


def _already(op: Op, before: dict) -> bool:
    if not op.exists:
        return not before["exists"]
    return before["exists"] and before["type"] == op.type and before["data"] == data_to_json(op.type, op.data)


def apply(ops) -> tuple[list, str]:
    """Applique les opérations. Retourne (changements faits, message d'erreur vide si tout a réussi).
    En cas d'erreur, tout est remis comme avant et la liste des changements est vide."""
    done = []
    for op in ops:
        label = op.name or "(par défaut)"
        try:
            before = snapshot(op.key, op.name)
        except (OSError, ValueError) as error:
            return _rollback(done, f"{label} : valeur d'origine illisible, {describe_os_error(error)}")
        if _already(op, before):
            continue  # Windows refuse parfois même de réécrire la valeur présente
        change = {"key": normalize_key(op.key), "name": op.name, "before": before}
        try:
            _write(op)
            change["after"] = snapshot(op.key, op.name)
        except (OSError, ValueError, TypeError) as error:
            done.append(change)  # une écriture refusée à la relecture a pu laisser une trace
            return _rollback(done, f"{label} : {describe_os_error(error)}")
        if not same_state(before, change["after"]):
            done.append(change)
    return done, ""


def _rollback(done: list, message: str) -> tuple[list, str]:
    lost = []
    for change in reversed(done):
        try:
            if same_state(snapshot(change["key"], change["name"]), change["before"]):
                continue  # l'écriture refusée n'a rien changé
            _write(op_from_snapshot(change["key"], change["name"], change["before"]))
        except (OSError, ValueError, TypeError):
            lost.append(change["name"] or "(par défaut)")
    if lost:
        message += f" ; valeur(s) non remise(s) : {', '.join(lost)}"
    return [], message


def undo(changes: list) -> dict:
    """Annule des changements déjà faits. Une valeur modifiée depuis par l'utilisateur ou par Windows n'est pas
    écrasée : elle est comptée dans `kept`."""
    ops, kept = [], []
    for change in reversed(changes):
        try:
            now = snapshot(change["key"], change["name"])
        except OSError as error:
            return {"done": [], "kept": [], "error": f"{change['name']} : {describe_os_error(error)}"}
        if same_state(now, change["before"]):
            continue
        if not same_state(now, change["after"]):
            kept.append(f"{short_key(change['key'])}\\{change['name'] or '(par défaut)'}")
            continue
        ops.append(op_from_snapshot(change["key"], change["name"], change["before"]))
    done, error = apply(ops)
    return {"done": done, "kept": kept, "error": error}
