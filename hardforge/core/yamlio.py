"""YAML loading without YAML 1.1 surprises: only true/false are booleans.
(Otherwise relay pins `NO`/`NC`, or `ON`/`OFF` nets, silently become bools.)"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml


class _Loader(yaml.SafeLoader):
    pass


_Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
                              list("tTfF"))


def loads(text: str) -> Any:
    return yaml.load(text, Loader=_Loader)


def load(path: Path | str) -> Any:
    return loads(Path(path).read_text(encoding="utf-8"))
