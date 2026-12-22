"""The browser version: classify pasted package-manager output, with no access to any machine.

Runs in Pyodide, so it imports only the pure parts of the scanner (licenses,
curated, model). `handle` is the single entry point the page calls.
"""

from __future__ import annotations

import json
import re
from typing import Any

from foss_audit.curated import Curated, Ranking, apply
from foss_audit.licenses import classify_spdx, classify_text
from foss_audit.model import NO_LICENSE, Item

# One parsed package: [name, version, license, url, requiredBy, explicit, orphan, foreign].
Row = list[Any]
UNKNOWN_FORMAT = "not recognised: paste the whole output of one of the commands above"
FIT_ORDER = ("none", "partial", "good", "drop-in")
EFFORT_ORDER = ("XL", "L", "M", "S", None)
NOT_IN_METADATA = "no license in the pasted metadata"
# (source, remove command) per kind of paste.
KINDS = {
    "pacman": ("pacman", "sudo pacman -Rns"),
    "rpm": ("rpm", "sudo dnf remove"),
    "pip": ("pip-user", "pip uninstall"),
    "npm": ("npm-global", "npm uninstall -g"),
}


def _listed(value: str) -> list[str]:
    return [] if value in ("", "None") else value.split()


def parse_pacman(text: str) -> list[Row]:
    """Rows from `LC_ALL=C pacman -Qi`: `Key : value` blocks, wrapped lines indented."""
    rows: list[Row] = []
    fields: dict[str, str] = {}
    key = ""
    for line in [*text.splitlines(), ""]:
        head = re.match(r"^([A-Z][A-Za-z ]+?)\s*:(?:\s(.*))?$", line)
        if head:
            key = head[1]
            if key == "Name" and fields:
                rows.append(_pacman_row(fields))
                fields = {}
            fields[key] = (head[2] or "").strip()
        elif key and line[:1] == " " and line.strip():
            fields[key] += "  " + line.strip()
    if fields:
        rows.append(_pacman_row(fields))
    return [r for r in rows if r[0]]


def _pacman_row(fields: dict[str, str]) -> Row:
    licenses = fields.get("Licenses", "")
    url = fields.get("URL", "")
    required = _listed(fields.get("Required By", ""))
    explicit = not fields.get("Install Reason", "").startswith("Installed as a dependency")
    orphan = not explicit and not required and not _listed(fields.get("Optional For", ""))
    return [
        fields.get("Name", ""),
        fields.get("Version", ""),
        "" if licenses == "None" else " ".join(p for p in licenses.split("  ") if p),
        "" if url == "None" else url,
        required,
        explicit,
        orphan,
        fields.get("Packager") == "Unknown Packager",
    ]


def parse_rpm(text: str) -> list[Row]:
    """Rows from `rpm -qa --qf '%{NAME}\\t%{VERSION}-%{RELEASE}\\t%{LICENSE}\\t%{URL}\\n'`."""
    rows: list[Row] = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 4 or parts[0] == "gpg-pubkey":
            continue
        name, version, lic, url = (p.strip() for p in parts)
        url = "" if url == "(none)" else url
        rows.append([name, version, "" if lic == "(none)" else lic, url, [], True, False, False])
    return rows


def parse_json(text: str) -> tuple[str, list[Row]]:
    """(kind, rows) from the pip one-liner (a list) or `npm ls -g --long --json` (an object)."""
    data = json.loads(text)
    if isinstance(data, list):
        kind = "pip"
        entries = [(e.get("name"), e) for e in data if isinstance(e, dict)]
    else:
        kind = "npm"
        entries = list((data.get("dependencies") or {}).items()) if isinstance(data, dict) else []
    rows: list[Row] = []
    for name, entry in entries:
        if not name or not isinstance(entry, dict):
            continue
        lic = entry.get("license") or ""
        url = entry.get("url" if kind == "pip" else "homepage") or ""
        rows.append(
            [
                str(entry.get("name") or name),
                str(entry.get("version") or ""),
                lic if isinstance(lic, str) else json.dumps(lic),
                str(url),
                [],
                True,
                False,
                False,
            ],
        )
    return kind, rows


def parse(text: str) -> tuple[str, list[Row]]:
    """Tell the kind of paste from its shape; ValueError when it is none of them."""
    body = text.strip()
    # A shell prompt or a warning may precede the JSON.
    start = re.search(r"^[\[{]", body, re.MULTILINE)
    kind, rows = "", []
    if re.search(r"^Name\s*:", body, re.MULTILINE) and re.search(r"^Licenses\s*:", body, re.MULTILINE):
        kind, rows = "pacman", parse_pacman(body)
    elif start:
        try:
            kind, rows = parse_json(body[start.start() :])
        except json.JSONDecodeError as err:
            raise ValueError(f"incomplete JSON ({err.msg}): copy the whole output") from err
    elif "\t" in body:
        kind, rows = "rpm", parse_rpm(body)
    if not rows:
        raise ValueError(UNKNOWN_FORMAT)
    return kind, rows


def _rpm_expr(lic: str) -> str:
    """Fedora and openSUSE spellings the pacman-shaped classifier does not know."""
    lic = re.sub(r"\b(and|or|with)\b", lambda m: m[1].upper(), lic)
    return lic.replace("ASL ", "Apache-")


def to_item(kind: str, row: Row) -> Item:
    """Classify one row the way the scanner does for that source."""
    name, version, lic, url, required, explicit, orphan, foreign = row
    source, remove = KINDS[kind]
    if kind == "pacman":
        verdict, reason = classify_spdx(name, lic)
        source = "aur" if foreign else source
    elif kind == "rpm":
        verdict, reason = classify_spdx(name, _rpm_expr(lic))
    else:
        verdict, reason = classify_text(lic)
        reason = NOT_IN_METADATA if reason == NO_LICENSE else reason
    return Item(
        name=name,
        source=source,  # type: ignore[arg-type]
        verdict=verdict,
        version=version or None,
        license=lic,
        reason=reason,
        url=url or None,
        explicit=explicit,
        orphan=orphan,
        requiredBy=required,
        removeCommand=f"{remove} {name}",
    )


def _ranking(items: list[Item], curated: Curated) -> Ranking:
    """Heaviest first from the alternative's fit and effort (no hand ranking here)."""
    found = [(i.id, alt) for i in items if (alt := curated.alternative_entry(i)[1])]
    return Ranking(
        fit=[i for i, a in sorted(found, key=lambda p: FIT_ORDER.index(p[1]["fit"]))],
        effort=[i for i, a in sorted(found, key=lambda p: EFFORT_ORDER.index(p[1]["effort"]))],
    )


def build(rows: dict[str, list[Row]], catalog: dict[str, Any]) -> dict[str, Any]:
    """`{items, removes}` for every pasted row, shaped like /api/scan and /api/remove."""
    items = list(
        {i.id: i for kind, group in rows.items() for i in (to_item(kind, r) for r in group)}.values()
    )
    curated = Curated(verdicts=catalog["verdicts"], alternatives=catalog["alternatives"])
    curated.ranking = _ranking(items, curated)
    apply(items, curated)
    out, removes = [], {}
    for item in items:
        item.unranked = False
        data = item.to_json()
        removes[item.id] = {"removeCommand": data.pop("removeCommand"), "removeVia": data.pop("removeVia")}
        out.append(data)
    return {"items": out, "removes": removes}


def handle(text: str, stored: str, catalog: str) -> str:
    """Add one paste to the stored rows (same kind replaced) and classify everything.

    Returns JSON `{kind, added, rows, items, removes}` or `{error}`.
    """
    try:
        kind, parsed = parse(text)
    except ValueError as err:
        return json.dumps({"error": str(err)})
    rows = {**json.loads(stored or "{}"), kind: parsed}
    result = build(rows, json.loads(catalog))
    return json.dumps({"kind": kind, "added": len(parsed), "rows": rows, **result})
